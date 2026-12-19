"""Use cases: run an agent, judge its trajectory, persist both; re-judge stored runs.

Order matters for durability: the run (with its trajectory) is committed *before*
the judge is called, so a judge exception, a timeout or a crashed function never
loses the agent's work. The judge outcome (success or failure) is a separate row.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid

from trajectory_eval.agents.base import Agent
from trajectory_eval.judge import Judge
from trajectory_eval.repository import RunRepository
from trajectory_eval.schemas import RunRecord, RunRequest, Trajectory

logger = logging.getLogger(__name__)


class RunNotFoundError(LookupError):
    pass


class NoTrajectoryError(ValueError):
    """The run has no stored trajectory (the agent crashed), so there is nothing to judge."""


def hash_client_ip(ip: str, salt: str) -> str:
    """Pseudonymous, stable client key for rate limiting (raw IPs are never stored)."""
    return hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _judge_and_store(
    run_id: uuid.UUID, trajectory: Trajectory, judge: Judge, repo: RunRepository
) -> None:
    start = time.perf_counter()
    try:
        evaluation = judge.evaluate(trajectory)
    except Exception as exc:
        logger.exception("Judge %s failed on run %s", getattr(judge, "model", "?"), run_id)
        repo.add_evaluation(
            run_id,
            _describe(exc),
            judge_model=getattr(judge, "model", None),
            latency_ms=(time.perf_counter() - start) * 1000,
        )
        return
    repo.add_evaluation(run_id, evaluation)


def execute_run(
    request: RunRequest,
    agent: Agent,
    judge: Judge | None,
    repo: RunRepository,
    client_ip_hash: str | None = None,
) -> RunRecord:
    """Run ``agent`` on the task, persist the trajectory, then judge it (if a judge is given).

    Never raises for agent or judge failures: they are persisted in ``error`` fields.
    Database errors do propagate.
    """
    trajectory: Trajectory | None = None
    error: str | None = None
    try:
        trajectory = agent.run(request.task)
    except Exception as exc:  # the protocol says agents should not raise; be defensive
        logger.exception("Agent %s crashed", request.agent)
        error = f"Agent failed: {_describe(exc)}"
    else:
        if trajectory.stop_reason == "error":
            detail = (
                trajectory.error
                or trajectory.final_answer
                or next((s.content for s in reversed(trajectory.steps) if s.content), None)
            )
            error = "Agent stopped with an error" + (f": {detail}" if detail else "")

    saved = repo.save_run(
        task=request.task,
        agent=request.agent,
        trajectory=trajectory,
        error=error,
        client_ip_hash=client_ip_hash,
    )
    # Failed trajectories are judged too: assessing failures is part of the point.
    if trajectory is not None and judge is not None:
        _judge_and_store(saved.id, trajectory, judge, repo)
    return _reload(saved.id, repo)


def rejudge_run(run_id: uuid.UUID, judge: Judge, repo: RunRepository) -> RunRecord:
    """Evaluate a stored trajectory again (e.g. with another judge model) without re-running
    the agent. Adds a new evaluation row; the run then reports this latest evaluation."""
    if not repo.exists(run_id):
        raise RunNotFoundError(run_id)
    trajectory = repo.get_trajectory(run_id)
    if trajectory is None:
        raise NoTrajectoryError(f"Run {run_id} has no trajectory to judge")
    _judge_and_store(run_id, trajectory, judge, repo)
    return _reload(run_id, repo)


def _reload(run_id: uuid.UUID, repo: RunRepository) -> RunRecord:
    record = repo.get_run(run_id)
    if record is None:  # pragma: no cover - just written in this session
        raise RunNotFoundError(run_id)
    return record
