import json
from pathlib import Path

from trajectory_eval.schemas import Trajectory

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> Trajectory:
    return Trajectory.model_validate_json((FIXTURES / f"{name}.json").read_text())


def test_to_openai_messages_shape() -> None:
    traj = load("good_trajectory")
    msgs = traj.to_openai_messages()

    assert [m["role"] for m in msgs] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "tool",
        "assistant",
    ]
    call = msgs[2]["tool_calls"][0]
    assert call["type"] == "function"
    assert call["function"]["name"] == "search_docs"
    # OpenAI format: arguments are a JSON *string*
    assert json.loads(call["function"]["arguments"]) == traj.steps[2].tool_calls[0].arguments
    assert msgs[3]["tool_call_id"] == call["id"]
    assert msgs[3]["name"] == "search_docs"
    assert "tool_calls" not in msgs[-1]
    assert msgs[-1]["content"] == traj.final_answer
    json.dumps(msgs)  # serialisable


def test_fixtures_are_valid() -> None:
    for name in ("good_trajectory", "bad_trajectory"):
        traj = load(name)
        assert traj.stop_reason == "final_answer"
        tool_ids = {tc.id for s in traj.steps for tc in s.tool_calls}
        assert {s.tool_call_id for s in traj.steps if s.role == "tool"} == tool_ids
