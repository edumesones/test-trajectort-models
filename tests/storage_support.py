"""Stubs and fixtures shared by the storage/service/API tests (no network, no real LLM)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trajectory_eval.db import Base, create_all, create_db_engine, make_session_factory
from trajectory_eval.repository import RunRepository
from trajectory_eval.schemas import (
    Evaluation,
    Step,
    ToolCall,
    Trajectory,
    Usage,
)

# Opt-in: run the DB-backed tests against Postgres as well, e.g.
#   TEST_DATABASE_URL=postgresql://postgres@localhost:5432/te_test uv run pytest
PG_URL = os.environ.get("TEST_DATABASE_URL")
DB_URLS = ["sqlite://", *([PG_URL] if PG_URL else [])]


def make_trajectory(task: str = "What is 2+2?", *, stop_reason: str = "final_answer") -> Trajectory:
    return Trajectory(
        agent="stub",
        model="stub-model",
        task=task,
        steps=[
            Step(index=0, role="user", content=task),
            Step(
                index=1,
                role="assistant",
                tool_calls=[ToolCall(id="c1", name="calculator", arguments={"expr": "2+2"})],
                latency_ms=12.5,
            ),
            Step(index=2, role="tool", content="4", tool_call_id="c1", name="calculator"),
            Step(index=3, role="assistant", content="4", latency_ms=8.0),
        ],
        final_answer="4" if stop_reason == "final_answer" else None,
        stop_reason=stop_reason,
        usage=Usage(prompt_tokens=100, completion_tokens=20, cost_usd=0.0001),
        latency_ms=42.0,
    )


def make_evaluation(
    model: str = "stub-judge", verdict: str = "pass", score: float = 0.9
) -> Evaluation:
    return Evaluation(
        judge_model=model,
        verdict=verdict,
        score=score,
        reasoning="Correct tool use and answer.",
        raw={"decision": verdict, "p": score},
        latency_ms=150.0,
    )


class StubAgent:
    def __init__(
        self, name: str = "stub", *, raises: bool = False, stop_reason: str = "final_answer"
    ) -> None:
        self.name = name
        self.raises = raises
        self.stop_reason = stop_reason
        self.calls: list[str] = []

    def run(self, task: str) -> Trajectory:
        self.calls.append(task)
        if self.raises:
            raise RuntimeError("agent exploded")
        return make_trajectory(task, stop_reason=self.stop_reason)


class StubJudge:
    def __init__(
        self,
        model: str = "stub-judge",
        *,
        raises: bool = False,
        verdict: str = "pass",
        score: float = 0.9,
    ) -> None:
        self.model = model
        self.raises = raises
        self.verdict = verdict
        self.score = score
        self.calls: list[Trajectory] = []

    def evaluate(self, trajectory: Trajectory) -> Evaluation:
        self.calls.append(trajectory)
        if self.raises:
            raise TimeoutError("judge timed out")
        return make_evaluation(self.model, self.verdict, self.score)


def _fresh_engine(url: str) -> Engine:
    engine = create_db_engine(url)
    if url == "sqlite://":
        create_all(engine)
    else:
        Base.metadata.drop_all(engine)
        create_all(engine)
    return engine


@pytest.fixture(params=DB_URLS, ids=lambda u: u.split(":", 1)[0])
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    eng = _fresh_engine(request.param)
    yield eng
    if request.param != "sqlite://":
        Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with make_session_factory(engine)() as s:
        yield s


@pytest.fixture
def repo(session: Session) -> RunRepository:
    return RunRepository(session)
