import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from trajectory_eval.config import Settings
from trajectory_eval.evaluator import (
    RavenAPIError,
    RavenError,
    RavenJudge,
    build_judge,
    load_questions,
    parse_decisions_response,
)
from trajectory_eval.judge import Judge
from trajectory_eval.schemas import Trajectory

FIXTURES = Path(__file__).parent / "fixtures"
QUESTIONS = load_questions()  # task_completion, tool_use, efficiency; 3 levels each


@pytest.fixture
def good() -> Trajectory:
    return Trajectory.model_validate_json((FIXTURES / "good_trajectory.json").read_text())


def settings(**kw: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "ai_gateway_api_key": "gw-key",
        "ai_gateway_base_url": "https://gw.test/v1/",
    }
    return Settings(**(base | kw))


def judge_with(handler: Any, **kw: Any) -> RavenJudge:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return RavenJudge(settings(**kw), client=client)


# --------------------------------------------------------------------------- questions


def test_default_questions_are_well_formed() -> None:
    assert [q["name"] for q in QUESTIONS] == ["task_completion", "tool_use", "efficiency"]
    for q in QUESTIONS:
        assert set(q) == {"name", "question", "levels"}
        assert len(q["levels"]) >= 2
        assert len(q["question"]) < 1500  # well under ~500 tokens


# --------------------------------------------------------------------------- HTTP


def test_request_shape_and_evaluation(good: Trajectory) -> None:
    seen: dict[str, Any] = {}
    response = {
        "results": [
            {"name": "task_completion", "score": 2.0, "confidence": 0.9},
            {"name": "tool_use", "score": 1.8, "confidence": 0.8},
            {"name": "efficiency", "score": 1.6, "confidence": 0.7},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=response)

    ev = judge_with(handler).evaluate(good)

    assert seen["url"] == "https://gw.test/v1/decisions"
    assert seen["auth"] == "Bearer gw-key"
    body = seen["body"]
    assert body["model"] == "langchain/raven-1"
    assert body["input"] == good.to_openai_messages()
    assert body["questions"] == QUESTIONS

    assert ev.judge_model == "langchain/raven-1"
    assert ev.raw == response  # untouched
    assert ev.score == pytest.approx((1.0 + 0.9 + 0.8) / 3)
    assert ev.verdict == "pass"
    assert ev.reasoning is not None and "tool_use: 0.90" in ev.reasoning
    assert ev.latency_ms >= 0
    assert [c.name for c in ev.criteria] == ["task_completion", "tool_use", "efficiency"]
    assert ev.criteria[1].score == pytest.approx(0.9)
    assert ev.criteria[1].raw_score == pytest.approx(1.8)
    assert ev.criteria[1].confidence == pytest.approx(0.8)


@pytest.mark.parametrize("status", [400, 401, 422, 500])
def test_http_error_raises_with_status_and_body(good: Trajectory, status: int) -> None:
    judge = judge_with(
        lambda r: httpx.Response(status, text='{"error":"questions[0].levels invalid"}')
    )
    with pytest.raises(RavenAPIError) as exc:
        judge.evaluate(good)
    assert exc.value.status_code == status
    assert str(status) in str(exc.value) and "levels invalid" in str(exc.value)


def test_non_json_body_raises(good: Trajectory) -> None:
    with pytest.raises(RavenAPIError):
        judge_with(lambda r: httpx.Response(200, text="<html>")).evaluate(good)


def test_transport_error_raises(good: Trajectory) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with pytest.raises(RavenError, match="failed"):
        judge_with(boom).evaluate(good)


def test_missing_key_raises(good: Trajectory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VERCEL_OIDC_TOKEN", raising=False)
    judge = judge_with(lambda r: httpx.Response(200, json={}), ai_gateway_api_key="")
    with pytest.raises(RavenError, match="AI_GATEWAY_API_KEY"):
        judge.evaluate(good)


def test_oidc_token_fallback(good: Trajectory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERCEL_OIDC_TOKEN", "oidc")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={})

    ev = judge_with(handler, ai_gateway_api_key="").evaluate(good)
    assert seen["auth"] == "Bearer oidc"
    assert ev.verdict == "unknown" and ev.score is None and ev.raw == {}


def test_build_judge_satisfies_protocol() -> None:
    judge = build_judge(settings())
    assert isinstance(judge, Judge)
    assert judge.model == "langchain/raven-1"


# --------------------------------------------------------------------------- parsing


def test_parse_mapping_keyed_by_name_with_label_probabilities_and_evidence() -> None:
    raw = {
        "decisions": {
            "task_completion": {
                "score": 0.2,
                "confidence": 0.85,
                "probabilities": {
                    "not_completed": 0.85,
                    "partially_completed": 0.1,
                    "fully_completed": 0.05,
                },
            },
            "efficiency": {"score": 0.5},
        },
        "provider_metadata": {
            "langchain": {
                "evidence": {"task_completion": "Final answer $960 ignores the 20% discount."}
            }
        },
    }
    parsed = parse_decisions_response(raw, QUESTIONS)
    by = {r.name: r for r in parsed.results}
    assert by["task_completion"].score == pytest.approx(0.1)
    assert by["task_completion"].probabilities == [0.85, 0.1, 0.05]
    assert by["task_completion"].evidence == "Final answer $960 ignores the 20% discount."
    assert by["efficiency"].score == pytest.approx(0.25)
    assert parsed.verdict == "fail"
    assert parsed.reasoning is not None
    assert "most likely 'not_completed'" in parsed.reasoning
    assert "ignores the 20% discount" in parsed.reasoning


def test_parse_list_without_names_uses_question_order_and_derives_score_from_probs() -> None:
    raw = {
        "output": [
            {
                "levels": [
                    {"label": "incorrect", "probability": 0.0},
                    {"label": "x", "probability": 0.0},
                    {"label": "y", "probability": 1.0},
                ]
            },
            {"probabilities": [0.0, 1.0, 0.0]},
        ]
    }
    parsed = parse_decisions_response(raw, QUESTIONS)
    assert [r.name for r in parsed.results] == ["task_completion", "tool_use"]
    assert [r.raw_score for r in parsed.results] == [2.0, 1.0]
    assert parsed.score == pytest.approx(0.75)
    assert parsed.verdict == "pass"


def test_parse_bare_scores_mapping() -> None:
    parsed = parse_decisions_response({"scores": {"task_completion": 2, "tool_use": 0}}, QUESTIONS)
    assert {r.name: r.score for r in parsed.results} == {"task_completion": 1.0, "tool_use": 0.0}
    assert parsed.score == pytest.approx(0.5) and parsed.verdict == "pass"


def test_parse_matches_by_question_text() -> None:
    raw = {"answers": [{"question": QUESTIONS[2]["question"], "score": 0.0}]}
    parsed = parse_decisions_response(raw, QUESTIONS)
    assert parsed.results[0].name == "efficiency"
    assert parsed.verdict == "fail"


def test_parse_unknown_shape_is_unknown() -> None:
    parsed = parse_decisions_response({"id": "dec_1", "status": "completed"}, QUESTIONS)
    assert parsed.results == [] and parsed.score is None
    assert parsed.verdict == "unknown" and parsed.reasoning is None


def test_parse_clamps_out_of_range_scores() -> None:
    parsed = parse_decisions_response({"results": [{"name": "tool_use", "score": 7}]}, QUESTIONS)
    assert parsed.results[0].score == 1.0


def test_parse_prefers_per_question_results_over_aggregate_wrapper() -> None:
    raw = {
        "score": 0.99,
        "results": [{"name": "task_completion", "score": 0.0}, {"name": "tool_use", "score": 0.0}],
    }
    parsed = parse_decisions_response(raw, QUESTIONS)
    assert [r.name for r in parsed.results] == ["task_completion", "tool_use"]
    assert parsed.verdict == "fail"


def test_parse_single_top_level_result() -> None:
    raw = {"score": 1.5, "confidence": 0.6}
    parsed = parse_decisions_response(raw, QUESTIONS[:1])
    assert parsed.results[0].name == "task_completion"
    assert parsed.results[0].score == pytest.approx(0.75)
