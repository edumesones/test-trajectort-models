"""Persistence of runs and evaluations, speaking the Pydantic contracts in `schemas`.

`RunRepository` wraps one SQLAlchemy `Session` (one per request). Write methods
commit immediately: a trajectory is durable before the judge is even called, so a
judge failure or a function timeout never loses an agent run.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from trajectory_eval.db import EvaluationRow, RunRow
from trajectory_eval.schemas import (
    CriterionResult,
    Evaluation,
    RunRecord,
    RunSummary,
    Trajectory,
    Verdict,
)

JUDGE_ERROR_PREFIX = "Judge failed: "


def _aware(dt: datetime) -> datetime:
    """sqlite drops tzinfo; every timestamp we write is UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _to_evaluation(row: EvaluationRow) -> Evaluation | None:
    if row.error is not None:
        return None
    return Evaluation(
        judge_model=row.judge_model,
        verdict=cast(Verdict, row.verdict or "unknown"),
        score=row.score,
        reasoning=row.reasoning,
        criteria=[CriterionResult.model_validate(c) for c in row.criteria or []],
        raw=row.raw or {},
        latency_ms=row.latency_ms or 0.0,
    )


def _run_error(run: RunRow, latest: EvaluationRow | None) -> str | None:
    """Run-level error first (agent crash/stop), else the latest judge failure."""
    if run.error:
        return run.error
    if latest is not None and latest.error is not None:
        return JUDGE_ERROR_PREFIX + latest.error
    return None


class RunRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------ writes

    def save_run(
        self,
        *,
        task: str,
        agent: str,
        trajectory: Trajectory | None,
        error: str | None = None,
        client_ip_hash: str | None = None,
        user_id: str | None = None,
    ) -> RunRecord:
        row = RunRow(
            task=task, agent=agent, error=error, client_ip_hash=client_ip_hash, user_id=user_id
        )
        if trajectory is not None:
            row.trajectory = trajectory.model_dump(mode="json")
            row.agent_model = trajectory.model
            row.stop_reason = trajectory.stop_reason
            row.n_steps = len(trajectory.steps)
            row.latency_ms = trajectory.latency_ms
            row.prompt_tokens = trajectory.usage.prompt_tokens
            row.completion_tokens = trajectory.usage.completion_tokens
            row.cost_usd = trajectory.usage.cost_usd
        self.session.add(row)
        self.session.commit()
        return self._to_record(row, latest=None)

    def add_evaluation(
        self,
        run_id: uuid.UUID,
        result: Evaluation | str,
        *,
        judge_model: str | None = None,
        latency_ms: float | None = None,
    ) -> None:
        """Store a judge result, or a judge failure given as an error message.

        For a failure pass ``judge_model`` (and optionally ``latency_ms``) so the row
        records which judge failed.
        """
        if isinstance(result, Evaluation):
            row = EvaluationRow(
                run_id=run_id,
                judge_model=result.judge_model,
                verdict=result.verdict,
                score=result.score,
                reasoning=result.reasoning,
                criteria=[c.model_dump() for c in result.criteria],
                raw=result.raw,
                latency_ms=result.latency_ms,
            )
        else:
            row = EvaluationRow(
                run_id=run_id,
                judge_model=judge_model or "unknown",
                latency_ms=latency_ms,
                error=result,
            )
        self.session.add(row)
        self.session.commit()

    # ------------------------------------------------------------------ reads

    def get_trajectory(self, run_id: uuid.UUID) -> Trajectory | None:
        row = self.session.get(RunRow, run_id)
        if row is None or row.trajectory is None:
            return None
        return Trajectory.model_validate(row.trajectory)

    def exists(self, run_id: uuid.UUID) -> bool:
        return self.session.get(RunRow, run_id) is not None

    def get_run(self, run_id: uuid.UUID) -> RunRecord | None:
        """The run with its most recent evaluation attempt (``None`` if unknown id)."""
        row = self.session.get(RunRow, run_id)
        if row is None:
            return None
        return self._to_record(row, latest=self._latest_evaluations([run_id]).get(run_id))

    def list_runs(self, limit: int = 50) -> list[RunSummary]:
        """Newest first. The trajectory JSON is not loaded."""
        rows = self.session.scalars(
            select(RunRow)
            .options(
                load_only(
                    RunRow.id,
                    RunRow.created_at,
                    RunRow.task,
                    RunRow.agent,
                    RunRow.agent_model,
                    RunRow.n_steps,
                    RunRow.latency_ms,
                    RunRow.error,
                    RunRow.user_id,
                )
            )
            .order_by(RunRow.created_at.desc(), RunRow.id)
            .limit(limit)
        ).all()
        latest = self._latest_evaluations([r.id for r in rows])
        summaries: list[RunSummary] = []
        for r in rows:
            ev = latest.get(r.id)
            ok = ev is not None and ev.error is None
            summaries.append(
                RunSummary(
                    id=r.id,
                    created_at=_aware(r.created_at),
                    task=r.task,
                    agent=r.agent,
                    model=r.agent_model,
                    verdict=cast(Verdict, ev.verdict) if ok and ev is not None else None,
                    score=ev.score if ok and ev is not None else None,
                    n_steps=r.n_steps,
                    latency_ms=r.latency_ms,
                    error=_run_error(r, ev),
                    user_id=r.user_id,
                )
            )
        return summaries

    def count_recent_runs(
        self,
        since: datetime,
        *,
        client_ip_hash: str | None = None,
        user_id: str | None = None,
    ) -> int:
        """Runs since ``since`` by one client, identified by user (preferred) or IP hash."""
        if user_id is not None:
            key = RunRow.user_id == user_id
        elif client_ip_hash is not None:
            key = RunRow.client_ip_hash == client_ip_hash
        else:
            raise ValueError("count_recent_runs needs client_ip_hash or user_id")
        stmt = select(func.count()).select_from(RunRow).where(key, RunRow.created_at >= since)
        return self.session.scalar(stmt) or 0

    def total_cost_since(self, since: datetime) -> float:
        """Summed agent ``cost_usd`` of all runs since ``since`` (unknown costs count as 0)."""
        stmt = select(func.coalesce(func.sum(RunRow.cost_usd), 0.0)).where(
            RunRow.created_at >= since
        )
        return float(self.session.scalar(stmt) or 0.0)

    # ------------------------------------------------------------------ helpers

    def _latest_evaluations(self, run_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, EvaluationRow]:
        if not run_ids:
            return {}
        rows = self.session.scalars(
            select(EvaluationRow)
            .where(EvaluationRow.run_id.in_(run_ids))
            .order_by(EvaluationRow.created_at)
        ).all()
        # Ascending order: later rows overwrite earlier ones, leaving the latest per run.
        return {row.run_id: row for row in rows}

    def _to_record(self, row: RunRow, latest: EvaluationRow | None) -> RunRecord:
        return RunRecord(
            id=row.id,
            created_at=_aware(row.created_at),
            task=row.task,
            agent=row.agent,
            trajectory=(
                Trajectory.model_validate(row.trajectory) if row.trajectory is not None else None
            ),
            evaluation=_to_evaluation(latest) if latest is not None else None,
            error=_run_error(row, latest),
            user_id=row.user_id,
        )
