"""Judge trajectories with LangChain's Raven 1 via the Vercel AI Gateway Decisions API.

Raven 1 is not a chat model: it is called with `POST {ai_gateway_base_url}/decisions`
and a body of `{"model", "input": <trajectory>, "questions": [...]}`. For each question
it returns a score (probability-weighted average of the level indexes), a confidence
and per-level probabilities; evidence may appear under
`provider_metadata.langchain.evidence`, keyed by question name.

The exact field names of questions and of the response are NOT confirmed yet, so:
- questions live in `judge_questions.json` and are sent as-is (edit the file, not code);
- `parse_decisions_response` is a pure, deliberately tolerant parser that looks for
  per-question results under several plausible keys. Adapt it after the first real
  call (`scripts/spike_raven.py`). `Evaluation.raw` always keeps the untouched response.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import httpx

from trajectory_eval.config import Settings, get_settings
from trajectory_eval.judge import Judge
from trajectory_eval.schemas import CriterionResult, Evaluation, Trajectory, Verdict

__all__ = [
    "PASS_THRESHOLD",
    "ParsedDecision",
    "QuestionResult",
    "RavenAPIError",
    "RavenError",
    "RavenJudge",
    "build_judge",
    "build_request_body",
    "load_questions",
    "parse_decisions_response",
]

PASS_THRESHOLD = 0.5
Question = dict[str, Any]


class RavenError(RuntimeError):
    """Configuration or transport problem talking to Raven."""


class RavenAPIError(RavenError):
    """Non-2xx (or non-JSON) response from the Decisions API."""

    def __init__(self, message: str, *, status_code: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


# --------------------------------------------------------------------------- questions


def load_questions(path: str | Path | None = None) -> list[Question]:
    """Load judge questions (default: the packaged `judge_questions.json`)."""
    if path is None:
        text = resources.files("trajectory_eval").joinpath("judge_questions.json").read_text()
    else:
        text = Path(path).read_text()
    questions = json.loads(text)
    if not isinstance(questions, list) or not 1 <= len(questions) <= 10:
        raise ValueError("judge questions must be a JSON list of 1 to 10 question objects")
    return questions


def build_request_body(
    trajectory: Trajectory, questions: Sequence[Question], model: str
) -> dict[str, Any]:
    """Decisions API request: the trajectory as OpenAI chat messages plus the questions."""
    return {
        "model": model,
        "input": trajectory.to_openai_messages(),
        "questions": list(questions),
    }


# --------------------------------------------------------------------------- parsing

_SCORE_KEYS = ("score", "expected_score", "mean_score", "weighted_score", "expected_value")
_CONFIDENCE_KEYS = ("confidence", "certainty")
_PROB_KEYS = ("probabilities", "level_probabilities", "probs", "distribution", "levels")
_NAME_KEYS = ("name", "question_name", "question_id", "key", "id")
_TEXT_KEYS = ("reasoning", "explanation", "rationale", "evidence")
_PROB_VALUE_KEYS = ("probability", "prob", "p", "weight")
_LABEL_KEYS = ("label", "level", "name", "value")


@dataclass
class QuestionResult:
    """One question's outcome. `score` is normalised to [0, 1] when possible."""

    name: str
    raw_score: float | None
    score: float | None
    confidence: float | None = None
    probabilities: list[float] | None = None
    evidence: str | None = None


@dataclass
class ParsedDecision:
    results: list[QuestionResult] = field(default_factory=list)
    score: float | None = None
    verdict: Verdict = "unknown"
    reasoning: str | None = None


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def _first(d: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return None


def _labels(q: Question | None) -> list[str]:
    levels = (q or {}).get("levels")
    if not isinstance(levels, list):
        return []
    out = []
    for lv in levels:
        if isinstance(lv, Mapping):
            out.append(str(_first(lv, ("label", "name", "level", "value")) or ""))
        else:
            out.append(str(lv))
    return out


def _parse_probabilities(v: Any, labels: list[str]) -> list[float] | None:
    """Per-level probabilities ordered by level index, from a list or a label->p mapping."""
    if isinstance(v, list) and v:
        if all(_num(x) is not None for x in v):
            return [float(x) for x in v]
        if all(isinstance(x, Mapping) for x in v):
            probs: dict[int, float] = {}
            for i, item in enumerate(v):
                p = _num(_first(item, _PROB_VALUE_KEYS))
                if p is None:
                    return None
                idx = _num(item.get("index"))
                label = _first(item, _LABEL_KEYS)
                if idx is not None:
                    probs[int(idx)] = p
                elif isinstance(label, str) and label in labels:
                    probs[labels.index(label)] = p
                else:
                    probs[i] = p
            return [probs.get(i, 0.0) for i in range(max(probs) + 1)]
    if isinstance(v, Mapping) and v and all(_num(x) is not None for x in v.values()):
        if labels and all(k in labels for k in v):
            return [float(v.get(lbl, 0.0)) for lbl in labels]
        return [float(x) for x in v.values()]
    return None


def _as_text(v: Any, limit: int = 600) -> str | None:
    if v is None:
        return None
    text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _candidates(
    obj: Any, key_hint: str | None, names: set[str]
) -> Iterator[tuple[dict[str, Any], str | None]]:
    """Yield dicts that look like a per-question result, with the mapping key they sat under.

    Bare numbers keyed by a known question name (e.g. `{"scores": {"tool_use": 1.5}}`)
    are yielded as `{"score": n}`. A dict that looks like a result is yielded itself only
    if none of its children do (so an aggregate `{"score", "results": [...]}` wrapper
    yields the per-question results, while a lone top-level result still matches).
    """
    if isinstance(obj, Mapping):
        children: list[tuple[dict[str, Any], str | None]] = []
        for k, v in obj.items():
            if k == "provider_metadata":
                continue
            if k in names and _num(v) is not None:
                children.append(({"score": v}, k))
            elif isinstance(v, Mapping | list):
                children.extend(_candidates(v, k, names))
        has_score = _num(_first(obj, _SCORE_KEYS)) is not None
        is_result = has_score or _parse_probabilities(_first(obj, _PROB_KEYS), []) is not None
        if is_result and not children:
            yield dict(obj), key_hint
        else:
            yield from children
    elif isinstance(obj, list):
        for item in obj:
            yield from _candidates(item, None, names)


def _evidence_map(raw: Mapping[str, Any]) -> dict[str, Any]:
    pm = raw.get("provider_metadata")
    lc = pm.get("langchain") if isinstance(pm, Mapping) else None
    ev = lc.get("evidence") if isinstance(lc, Mapping) else None
    return dict(ev) if isinstance(ev, Mapping) else {}


def parse_decisions_response(
    raw: Mapping[str, Any], questions: Sequence[Question], threshold: float = PASS_THRESHOLD
) -> ParsedDecision:
    """Turn a Decisions API response into normalised per-question and aggregate scores.

    Pure and tolerant: unknown shapes yield `verdict="unknown"` rather than raising.
    """
    by_name = {str(q.get("name")): q for q in questions if q.get("name")}
    by_text = {str(q.get("question")): str(q.get("name")) for q in questions if q.get("question")}
    evidence = _evidence_map(raw)
    unused = [str(q.get("name", f"q{i}")) for i, q in enumerate(questions)]
    results: list[QuestionResult] = []

    for item, hint in _candidates(raw, None, set(by_name)):
        name_val = _first(item, _NAME_KEYS)
        q_text = item.get("question")
        if isinstance(name_val, str) and name_val in by_name:
            name = name_val
        elif isinstance(q_text, str) and q_text in by_text:
            name = by_text[q_text]
        elif hint in by_name:
            name = hint
        elif isinstance(name_val, str):
            name = name_val
        elif unused:
            name = unused[0]  # positional fallback
        else:
            name = f"q{len(results)}"
        if name in unused:
            unused.remove(name)

        q = by_name.get(name)
        labels = _labels(q)
        probs = _parse_probabilities(_first(item, _PROB_KEYS), labels)
        raw_score = _num(_first(item, _SCORE_KEYS))
        if raw_score is None and probs:
            raw_score = sum(i * p for i, p in enumerate(probs))
        n_levels = len(labels) or (len(probs) if probs else 0)
        score: float | None = None
        if raw_score is not None:
            if n_levels > 1:
                score = raw_score / (n_levels - 1)
            elif 0.0 <= raw_score <= 1.0:
                score = raw_score
            if score is not None:
                score = min(1.0, max(0.0, score))
        results.append(
            QuestionResult(
                name=name,
                raw_score=raw_score,
                score=score,
                confidence=_num(_first(item, _CONFIDENCE_KEYS)),
                probabilities=probs,
                evidence=_as_text(evidence.get(name) or _first(item, _TEXT_KEYS)),
            )
        )

    scores = [r.score for r in results if r.score is not None]
    agg = sum(scores) / len(scores) if scores else None
    verdict: Verdict = "unknown" if agg is None else ("pass" if agg >= threshold else "fail")
    return ParsedDecision(
        results=results,
        score=agg,
        verdict=verdict,
        reasoning=_format_reasoning(results, labels_of=by_name),
    )


def _format_reasoning(
    results: list[QuestionResult], labels_of: Mapping[str, Question]
) -> str | None:
    if not results:
        return None
    lines = []
    for r in results:
        parts = [f"{r.name}: " + ("n/a" if r.score is None else f"{r.score:.2f}")]
        details = []
        labels = _labels(labels_of.get(r.name))
        if r.probabilities and labels and len(r.probabilities) == len(labels):
            best = max(
                range(len(labels)), key=lambda i: r.probabilities[i] if r.probabilities else 0
            )
            details.append(f"most likely '{labels[best]}'")
        if r.confidence is not None:
            details.append(f"confidence {r.confidence:.2f}")
        if details:
            parts.append(f" ({', '.join(details)})")
        if r.evidence:
            parts.append(f" — {r.evidence}")
        lines.append("".join(parts))
    return "\n".join(lines)


# --------------------------------------------------------------------------- judge


class RavenJudge:
    """`Judge` backed by Raven 1. Inject `client` (e.g. with `httpx.MockTransport`) in tests."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        questions: Sequence[Question] | None = None,
        client: httpx.Client | None = None,
        threshold: float = PASS_THRESHOLD,
    ) -> None:
        self.settings = settings or get_settings()
        self.model = self.settings.judge_model
        self.questions = list(questions) if questions is not None else load_questions()
        self.threshold = threshold
        self._client = client

    @property
    def url(self) -> str:
        return self.settings.ai_gateway_base_url.rstrip("/") + "/decisions"

    def _api_key(self) -> str:
        key = self.settings.ai_gateway_api_key or os.environ.get("VERCEL_OIDC_TOKEN", "")
        if not key:
            raise RavenError("AI_GATEWAY_API_KEY (or VERCEL_OIDC_TOKEN) is not set")
        return key

    def build_body(self, trajectory: Trajectory) -> dict[str, Any]:
        return build_request_body(trajectory, self.questions, self.model)

    def request(self, trajectory: Trajectory) -> dict[str, Any]:
        """POST the trajectory and return the raw JSON response (raises `RavenError`)."""
        headers = {"Authorization": f"Bearer {self._api_key()}"}
        body = self.build_body(trajectory)
        client = self._client or httpx.Client(timeout=self.settings.request_timeout_s)
        try:
            resp = client.post(self.url, json=body, headers=headers)
        except httpx.HTTPError as e:
            raise RavenError(f"Request to {self.url} failed: {e!r}") from e
        finally:
            if self._client is None:
                client.close()
        if resp.is_error:
            raise RavenAPIError(
                f"Raven API returned HTTP {resp.status_code}: {resp.text[:500]}",
                status_code=resp.status_code,
                body=resp.text,
            )
        try:
            data = resp.json()
        except ValueError as e:
            raise RavenAPIError(
                f"Raven API returned non-JSON body: {resp.text[:500]}",
                status_code=resp.status_code,
                body=resp.text,
            ) from e
        return data if isinstance(data, dict) else {"response": data}

    def evaluate(self, trajectory: Trajectory) -> Evaluation:
        t0 = time.perf_counter()
        raw = self.request(trajectory)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        parsed = parse_decisions_response(raw, self.questions, self.threshold)
        return Evaluation(
            judge_model=self.model,
            verdict=parsed.verdict,
            score=parsed.score,
            reasoning=parsed.reasoning,
            criteria=[
                CriterionResult(
                    name=r.name,
                    score=r.score,
                    raw_score=r.raw_score,
                    confidence=r.confidence,
                    probabilities=r.probabilities,
                    evidence=r.evidence,
                )
                for r in parsed.results
            ],
            raw=raw,
            latency_ms=latency_ms,
        )


def build_judge(settings: Settings | None = None) -> Judge:
    """The default judge (Raven 1 via Vercel AI Gateway)."""
    return RavenJudge(settings)
