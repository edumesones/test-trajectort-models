"""Spike: send a known-GOOD and a known-BAD trajectory to Raven 1 and look at the answers.

This is the first thing to run with real keys. The request/response shape of the
Decisions API is not confirmed, so this script shows everything: the request body
(`--dry-run`), the raw JSON response, and what our parser makes of it. Raw responses
(and error bodies, which usually name the offending field) are saved to
`scripts/spike_output/` so the parser in `trajectory_eval/evaluator.py` can be adapted.

    uv run python scripts/spike_raven.py --dry-run
    AI_GATEWAY_API_KEY=... uv run python scripts/spike_raven.py
    uv run python scripts/spike_raven.py --questions my_questions.json --only bad

Expectation: GOOD scores high on all three questions; BAD (calculator misused for a
lookup, a repeated search, an irrelevant date call, and a final answer that ignores
the 20% annual discount: $960 instead of $768) scores low.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trajectory_eval.config import get_settings
from trajectory_eval.evaluator import (
    RavenAPIError,
    RavenError,
    RavenJudge,
    load_questions,
    parse_decisions_response,
)
from trajectory_eval.schemas import Evaluation, Trajectory

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
OUTPUT = Path(__file__).resolve().parent / "spike_output"
CASES = {"good": FIXTURES / "good_trajectory.json", "bad": FIXTURES / "bad_trajectory.json"}


def dump(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def save(name: str, payload: Any) -> Path:
    OUTPUT.mkdir(exist_ok=True)
    path = OUTPUT / f"{datetime.now(UTC):%Y%m%dT%H%M%S}_{name}.json"
    path.write_text(dump(payload) + "\n")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--dry-run", action="store_true", help="print request bodies, send nothing")
    parser.add_argument("--questions", type=Path, help="alternative questions JSON file")
    parser.add_argument("--only", choices=sorted(CASES), help="send just one trajectory")
    args = parser.parse_args()

    questions = load_questions(args.questions)
    judge = RavenJudge(get_settings(), questions=questions)
    print(f"POST {judge.url}  model={judge.model}  questions={[q.get('name') for q in questions]}")

    scores: dict[str, float | None] = {}
    failed = False
    for name, path in CASES.items():
        if args.only and name != args.only:
            continue
        traj = Trajectory.model_validate_json(path.read_text())
        body = judge.build_body(traj)
        print(f"\n{'=' * 30} {name.upper()} trajectory ({len(traj.steps)} steps) {'=' * 30}")
        if args.dry_run:
            print(dump(body))
            continue

        t0 = time.perf_counter()
        try:
            raw = judge.request(traj)
        except RavenAPIError as e:
            failed = True
            print(f"HTTP {e.status_code} from Raven:\n{e.body}")
            out = save(f"{name}_error", {"status": e.status_code, "body": e.body, "request": body})
            print(f"(saved to {out.relative_to(ROOT)})")
            continue
        except RavenError as e:
            failed = True
            print(f"Request failed: {e}")
            continue
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)

        print("Raw response:")
        print(dump(raw))
        out = save(name, {"request": body, "response": raw, "latency_ms": latency_ms})
        print(f"(saved to {out.relative_to(ROOT)})")

        parsed = parse_decisions_response(raw, questions)
        evaluation = Evaluation(
            judge_model=judge.model,
            verdict=parsed.verdict,
            score=parsed.score,
            reasoning=parsed.reasoning,
            raw=raw,
            latency_ms=latency_ms,
        )
        print("\nParsed per question:")
        for r in parsed.results:
            print(
                f"  {r.name}: raw={r.raw_score} score={r.score} "
                f"confidence={r.confidence} probs={r.probabilities}"
            )
        if not parsed.results:
            print("  (nothing parsed: adapt parse_decisions_response to the shape above)")
        print("\nEvaluation:")
        print(dump(evaluation.model_dump(mode="json", exclude={"raw"})))
        scores[name] = parsed.score

    good, bad = scores.get("good"), scores.get("bad")
    if good is not None and bad is not None:
        verdict = "OK" if good > bad else "UNEXPECTED (good <= bad)"
        print(f"\nSanity check: good={good:.2f} bad={bad:.2f} -> {verdict}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
