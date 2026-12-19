import json
from pathlib import Path

import pytest

from trajectory_eval import cli
from trajectory_eval.schemas import Evaluation, Trajectory

GOOD = Trajectory.model_validate_json(
    (Path(__file__).parent / "fixtures" / "good_trajectory.json").read_text()
)


class FakeAgent:
    name = "fake"

    def run(self, task: str) -> Trajectory:
        return GOOD


class FakeJudge:
    model = "fake-judge"

    def evaluate(self, trajectory: Trajectory) -> Evaluation:
        return Evaluation(
            judge_model=self.model, verdict="pass", score=0.9, reasoning="ok", latency_ms=1
        )


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_agent", lambda name: FakeAgent())
    monkeypatch.setattr(cli, "build_judge", lambda: FakeJudge())


def test_run_prints_trajectory_and_evaluation(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run", "task"]) == 0
    out = capsys.readouterr().out
    assert "-> search_docs(" in out
    assert "final answer: You will pay $768" in out
    assert "PASS (score 0.90" in out


def test_run_json_no_judge(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run", "task", "--no-judge", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["trajectory"]["final_answer"] == GOOD.final_answer
    assert payload["evaluation"] is None
