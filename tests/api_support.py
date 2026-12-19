"""App fixtures for the API tests: the real FastAPI app with stub agent/judge/DB."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from api import index as api
from tests.storage_support import StubAgent, StubJudge
from trajectory_eval.config import Settings, get_settings
from trajectory_eval.db import make_session_factory


@dataclass
class Fakes:
    settings: Settings
    agent: StubAgent = field(default_factory=StubAgent)
    judge: StubJudge = field(default_factory=StubJudge)
    judges_built: list[str] = field(default_factory=list)


@pytest.fixture
def fakes() -> Fakes:
    return Fakes(
        settings=Settings(
            _env_file=None,
            database_url="sqlite://",
            rate_limit_per_hour=3,
            ip_hash_salt="test-salt",
        )
    )


@pytest.fixture
def client(engine: Engine, fakes: Fakes) -> Iterator[TestClient]:
    factory = make_session_factory(engine)

    def session_override() -> Iterator[Session]:
        with factory() as s:
            yield s

    def resolver(name: str) -> StubAgent:
        if name != "stub":
            raise KeyError(f"Unknown agent {name!r}. Available: ['stub']")
        return fakes.agent

    def judge_factory(settings: Settings) -> StubJudge:
        fakes.judges_built.append(settings.judge_model)
        fakes.judge.model = settings.judge_model
        return fakes.judge

    overrides = api.app.dependency_overrides
    overrides[api.get_session] = session_override
    overrides[get_settings] = lambda: fakes.settings
    overrides[api.get_agent_resolver] = lambda: resolver
    overrides[api.get_agent_names] = lambda: ["stub"]
    overrides[api.get_judge_factory] = lambda: judge_factory
    with TestClient(api.app) as c:
        yield c
    overrides.clear()
