from __future__ import annotations

import uuid

import pytest

from tests.storage_support import (  # noqa: F401  (fixtures)
    StubAgent,
    StubJudge,
    engine,
    repo,
    session,
)
from trajectory_eval.repository import JUDGE_ERROR_PREFIX, RunRepository
from trajectory_eval.schemas import RunRequest
from trajectory_eval.service import (
    NoTrajectoryError,
    RunNotFoundError,
    execute_run,
    hash_client_ip,
    rejudge_run,
)

REQ = RunRequest(task="What is 2+2?", agent="stub")


def test_execute_run_happy_path(repo: RunRepository) -> None:  # noqa: F811
    agent, judge = StubAgent(), StubJudge()
    record = execute_run(REQ, agent, judge, repo, client_ip_hash="h")
    assert agent.calls == [REQ.task]
    assert len(judge.calls) == 1
    assert record.trajectory is not None and record.trajectory.final_answer == "4"
    assert record.evaluation is not None and record.evaluation.verdict == "pass"
    assert record.error is None
    assert repo.get_run(record.id) == record


def test_judge_failure_keeps_trajectory(repo: RunRepository) -> None:  # noqa: F811
    record = execute_run(REQ, StubAgent(), StubJudge(raises=True), repo)
    stored = repo.get_run(record.id)
    assert stored is not None
    assert stored.trajectory is not None
    assert stored.evaluation is None
    assert stored.error == JUDGE_ERROR_PREFIX + "TimeoutError: judge timed out"


def test_agent_crash_is_persisted_and_not_judged(repo: RunRepository) -> None:  # noqa: F811
    judge = StubJudge()
    record = execute_run(REQ, StubAgent(raises=True), judge, repo)
    assert judge.calls == []
    assert record.trajectory is None
    assert record.error == "Agent failed: RuntimeError: agent exploded"
    assert repo.get_run(record.id) == record


def test_agent_error_stop_reason_is_still_judged(repo: RunRepository) -> None:  # noqa: F811
    judge = StubJudge(verdict="fail", score=0.0)
    record = execute_run(REQ, StubAgent(stop_reason="error"), judge, repo)
    assert len(judge.calls) == 1
    assert record.error is not None and record.error.startswith("Agent stopped with an error")
    assert record.evaluation is not None and record.evaluation.verdict == "fail"


def test_no_judge(repo: RunRepository) -> None:  # noqa: F811
    record = execute_run(REQ, StubAgent(), None, repo)
    assert record.trajectory is not None
    assert record.evaluation is None and record.error is None


def test_rejudge_adds_new_latest_evaluation(repo: RunRepository) -> None:  # noqa: F811
    agent = StubAgent()
    first = execute_run(REQ, agent, StubJudge(raises=True), repo)
    assert first.error is not None

    again = rejudge_run(first.id, StubJudge(model="judge-v2", verdict="fail", score=0.3), repo)
    assert len(agent.calls) == 1  # the agent is not re-run
    assert again.error is None
    assert again.evaluation is not None
    assert (again.evaluation.judge_model, again.evaluation.score) == ("judge-v2", 0.3)
    assert again.trajectory == first.trajectory


def test_rejudge_unknown_run(repo: RunRepository) -> None:  # noqa: F811
    with pytest.raises(RunNotFoundError):
        rejudge_run(uuid.uuid4(), StubJudge(), repo)


def test_rejudge_run_without_trajectory(repo: RunRepository) -> None:  # noqa: F811
    record = execute_run(REQ, StubAgent(raises=True), None, repo)
    with pytest.raises(NoTrajectoryError):
        rejudge_run(record.id, StubJudge(), repo)


def test_hash_client_ip_is_salted_and_stable() -> None:
    h = hash_client_ip("1.2.3.4", "salt")
    assert h == hash_client_ip("1.2.3.4", "salt")
    assert h != hash_client_ip("1.2.3.4", "other")
    assert len(h) == 64 and "1.2.3.4" not in h
