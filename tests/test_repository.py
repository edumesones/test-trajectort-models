from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from tests.storage_support import (  # noqa: F401  (fixtures)
    engine,
    make_evaluation,
    make_trajectory,
    repo,
    session,
)
from trajectory_eval.db import RunRow
from trajectory_eval.repository import JUDGE_ERROR_PREFIX, RunRepository


def test_save_and_get_round_trip(repo: RunRepository) -> None:  # noqa: F811
    traj = make_trajectory()
    saved = repo.save_run(task=traj.task, agent="stub", trajectory=traj, client_ip_hash="h")
    repo.add_evaluation(saved.id, make_evaluation())

    record = repo.get_run(saved.id)
    assert record is not None
    assert record.trajectory == traj
    assert record.evaluation == make_evaluation()
    assert record.error is None
    assert record.created_at.tzinfo is not None


def test_denormalised_columns(repo: RunRepository, session: Session) -> None:  # noqa: F811
    traj = make_trajectory()
    saved = repo.save_run(task=traj.task, agent="stub", trajectory=traj)
    row = session.get(RunRow, saved.id)
    assert row is not None
    assert (row.agent_model, row.stop_reason, row.n_steps) == ("stub-model", "final_answer", 4)
    assert (row.prompt_tokens, row.completion_tokens, row.cost_usd) == (100, 20, 0.0001)
    assert row.latency_ms == 42.0


def test_get_unknown_returns_none(repo: RunRepository) -> None:  # noqa: F811
    assert repo.get_run(uuid.uuid4()) is None


def test_run_without_trajectory(repo: RunRepository) -> None:  # noqa: F811
    saved = repo.save_run(task="t", agent="stub", trajectory=None, error="Agent failed: boom")
    record = repo.get_run(saved.id)
    assert record is not None
    assert record.trajectory is None
    assert record.evaluation is None
    assert record.error == "Agent failed: boom"
    assert repo.get_trajectory(saved.id) is None


def test_judge_failure_surfaces_as_error(repo: RunRepository) -> None:  # noqa: F811
    saved = repo.save_run(task="t", agent="stub", trajectory=make_trajectory())
    repo.add_evaluation(saved.id, "TimeoutError: slow", judge_model="j", latency_ms=5.0)
    record = repo.get_run(saved.id)
    assert record is not None
    assert record.evaluation is None
    assert record.trajectory is not None
    assert record.error == JUDGE_ERROR_PREFIX + "TimeoutError: slow"


def test_latest_evaluation_wins(repo: RunRepository) -> None:  # noqa: F811
    saved = repo.save_run(task="t", agent="stub", trajectory=make_trajectory())
    repo.add_evaluation(saved.id, "boom", judge_model="j1")
    repo.add_evaluation(saved.id, make_evaluation("j2", "fail", 0.2))
    record = repo.get_run(saved.id)
    assert record is not None
    assert record.error is None
    assert record.evaluation is not None
    assert (record.evaluation.judge_model, record.evaluation.verdict) == ("j2", "fail")


def test_list_runs_newest_first_with_latest_verdict(repo: RunRepository, session: Session) -> None:  # noqa: F811
    ids = []
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(3):
        saved = repo.save_run(task=f"task {i}", agent="stub", trajectory=make_trajectory())
        row = session.get(RunRow, saved.id)
        assert row is not None
        row.created_at = base + timedelta(minutes=i)
        ids.append(saved.id)
    session.commit()
    repo.add_evaluation(ids[1], make_evaluation(verdict="fail", score=0.1))
    repo.add_evaluation(ids[2], "nope", judge_model="j")

    runs = repo.list_runs(limit=10)
    assert [r.id for r in runs] == ids[::-1]
    newest, middle, oldest = runs
    assert newest.verdict is None and newest.error == JUDGE_ERROR_PREFIX + "nope"
    assert (middle.verdict, middle.score, middle.error) == ("fail", 0.1, None)
    assert oldest.verdict is None and oldest.error is None
    assert middle.model == "stub-model" and middle.n_steps == 4 and middle.latency_ms == 42.0

    assert [r.id for r in repo.list_runs(limit=2)] == ids[:0:-1]


def test_list_runs_empty(repo: RunRepository) -> None:  # noqa: F811
    assert repo.list_runs() == []


def test_count_recent_runs(repo: RunRepository, session: Session) -> None:  # noqa: F811
    now = datetime.now(UTC)
    for ip in ("a", "a", "b"):
        repo.save_run(task="t", agent="stub", trajectory=None, client_ip_hash=ip)
    old = repo.save_run(task="t", agent="stub", trajectory=None, client_ip_hash="a")
    row = session.get(RunRow, old.id)
    assert row is not None
    row.created_at = now - timedelta(hours=2)
    session.commit()

    since = now - timedelta(hours=1)
    assert repo.count_recent_runs(since, client_ip_hash="a") == 2
    assert repo.count_recent_runs(since, client_ip_hash="b") == 1
    assert repo.count_recent_runs(since, client_ip_hash="c") == 0
    with pytest.raises(ValueError):
        repo.count_recent_runs(since)


def test_count_recent_runs_by_user_ignores_ip(repo: RunRepository) -> None:  # noqa: F811
    since = datetime.now(UTC) - timedelta(hours=1)
    repo.save_run(task="t", agent="stub", trajectory=None, client_ip_hash="a", user_id="u1")
    repo.save_run(task="t", agent="stub", trajectory=None, client_ip_hash="b", user_id="u1")
    repo.save_run(task="t", agent="stub", trajectory=None, client_ip_hash="a", user_id="u2")
    assert repo.count_recent_runs(since, user_id="u1", client_ip_hash="a") == 2
    assert repo.count_recent_runs(since, user_id="u3") == 0


def test_user_id_round_trip(repo: RunRepository) -> None:  # noqa: F811
    saved = repo.save_run(task="t", agent="stub", trajectory=make_trajectory(), user_id="a@b.c")
    assert saved.user_id == "a@b.c"
    assert repo.list_runs()[0].user_id == "a@b.c"
    anonymous = repo.save_run(task="t", agent="stub", trajectory=None)
    assert anonymous.user_id is None


def test_total_cost_since(repo: RunRepository, session: Session) -> None:  # noqa: F811
    now = datetime.now(UTC)
    assert repo.total_cost_since(now - timedelta(days=1)) == 0.0
    repo.save_run(task="t", agent="stub", trajectory=make_trajectory())  # cost 0.0001
    repo.save_run(task="t", agent="stub", trajectory=None)  # unknown cost counts as 0
    old = repo.save_run(task="t", agent="stub", trajectory=make_trajectory())
    row = session.get(RunRow, old.id)
    assert row is not None
    row.created_at = now - timedelta(days=2)
    session.commit()
    assert repo.total_cost_since(now - timedelta(hours=1)) == pytest.approx(0.0001)


def test_criteria_round_trip(repo: RunRepository) -> None:  # noqa: F811
    from trajectory_eval.schemas import CriterionResult

    traj = make_trajectory()
    saved = repo.save_run(task=traj.task, agent="stub", trajectory=traj, client_ip_hash="h")
    ev = make_evaluation().model_copy(
        update={
            "criteria": [
                CriterionResult(
                    name="tool_use", score=0.5, raw_score=1.0, probabilities=[0.2, 0.6, 0.2]
                )
            ]
        }
    )
    repo.add_evaluation(saved.id, ev)
    record = repo.get_run(saved.id)
    assert record is not None and record.evaluation == ev
