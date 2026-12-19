from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from starlette.requests import Request

from api import index as api
from tests.storage_support import StubAgent, StubJudge, engine  # noqa: F401  (fixture)
from trajectory_eval.config import Settings, get_settings
from trajectory_eval.db import make_session_factory
from trajectory_eval.repository import JUDGE_ERROR_PREFIX, RunRepository
from trajectory_eval.service import hash_client_ip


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
def client(engine: Engine, fakes: Fakes) -> Iterator[TestClient]:  # noqa: F811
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


def _run(client: TestClient, task: str = "What is 2+2?", ip: str = "1.1.1.1") -> dict[str, Any]:
    resp = client.post(
        "/api/py/runs", json={"task": task, "agent": "stub"}, headers={"x-forwarded-for": ip}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def test_health(client: TestClient) -> None:
    assert client.get("/api/py/health").json() == {"status": "ok"}


def test_agents(client: TestClient) -> None:
    assert client.get("/api/py/agents").json() == {"agents": ["stub"]}


def test_create_and_get_run(client: TestClient) -> None:
    body = _run(client)
    assert body["task"] == "What is 2+2?"
    assert body["agent"] == "stub"
    assert body["trajectory"]["final_answer"] == "4"
    assert body["evaluation"]["verdict"] == "pass"
    assert body["error"] is None

    got = client.get(f"/api/py/runs/{body['id']}")
    assert got.status_code == 200
    assert got.json() == body


def test_judge_failure_still_returns_201_with_trajectory(client: TestClient, fakes: Fakes) -> None:
    fakes.judge.raises = True
    body = _run(client)
    assert body["trajectory"] is not None
    assert body["evaluation"] is None
    assert body["error"].startswith(JUDGE_ERROR_PREFIX)
    assert client.get(f"/api/py/runs/{body['id']}").json()["error"] == body["error"]


def test_unknown_agent_is_400(client: TestClient, fakes: Fakes) -> None:
    resp = client.post("/api/py/runs", json={"task": "t", "agent": "nope"})
    assert resp.status_code == 400
    assert "nope" in resp.json()["detail"]
    assert fakes.agent.calls == []


def test_validation_is_422(client: TestClient) -> None:
    assert client.post("/api/py/runs", json={"task": ""}).status_code == 422
    assert client.get("/api/py/runs?limit=0").status_code == 422
    assert client.get("/api/py/runs/not-a-uuid").status_code == 422


def test_get_unknown_run_is_404(client: TestClient) -> None:
    resp = client.get(f"/api/py/runs/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


def test_list_runs_newest_first(client: TestClient) -> None:
    ids = [_run(client, task=f"task {i}")["id"] for i in range(3)]
    runs = client.get("/api/py/runs").json()["runs"]
    assert [r["id"] for r in runs] == ids[::-1]
    assert runs[0]["verdict"] == "pass" and runs[0]["model"] == "stub-model"
    assert "trajectory" not in runs[0]
    assert len(client.get("/api/py/runs?limit=2").json()["runs"]) == 2


def test_rate_limit_per_ip(client: TestClient, fakes: Fakes) -> None:
    for _ in range(3):
        _run(client, ip="9.9.9.9, 10.0.0.1")
    blocked = client.post(
        "/api/py/runs", json={"task": "t", "agent": "stub"}, headers={"x-forwarded-for": "9.9.9.9"}
    )
    assert blocked.status_code == 429
    assert "Rate limit" in blocked.json()["detail"]
    assert blocked.headers["retry-after"] == "3600"
    assert len(fakes.agent.calls) == 3
    _run(client, ip="8.8.8.8")  # other clients are unaffected


def test_rate_limit_disabled_when_zero(client: TestClient, fakes: Fakes) -> None:
    fakes.settings.rate_limit_per_hour = 0
    for _ in range(5):
        _run(client)


def test_client_ip_never_stored_raw(client: TestClient, engine: Engine) -> None:  # noqa: F811
    _run(client, ip="203.0.113.7")
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT client_ip_hash FROM runs")).scalar_one()
    assert stored == hash_client_ip("203.0.113.7", "test-salt")


def test_rejudge(client: TestClient, fakes: Fakes) -> None:
    fakes.judge.raises = True
    run = _run(client)
    assert run["evaluation"] is None

    fakes.judge.raises = False
    fakes.judge.verdict = "fail"
    resp = client.post(f"/api/py/runs/{run['id']}/evaluations", json={"judge_model": "judge-v2"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["error"] is None
    assert body["evaluation"]["judge_model"] == "judge-v2"
    assert body["evaluation"]["verdict"] == "fail"
    assert len(fakes.agent.calls) == 1  # the agent was not re-run
    assert client.get(f"/api/py/runs/{run['id']}").json() == body


def test_rejudge_without_body_uses_configured_judge(client: TestClient, fakes: Fakes) -> None:
    run = _run(client)
    resp = client.post(f"/api/py/runs/{run['id']}/evaluations")
    assert resp.status_code == 201
    assert fakes.judges_built[-1] == fakes.settings.judge_model


def test_rejudge_unknown_run_is_404(client: TestClient) -> None:
    assert client.post(f"/api/py/runs/{uuid.uuid4()}/evaluations").status_code == 404


def test_rejudge_run_without_trajectory_is_409(client: TestClient, fakes: Fakes) -> None:
    fakes.agent.raises = True
    run = _run(client)
    assert run["trajectory"] is None
    assert client.post(f"/api/py/runs/{run['id']}/evaluations").status_code == 409


def test_client_ip_resolution() -> None:
    def req(headers: dict[str, str]) -> Request:
        raw = [(k.encode(), v.encode()) for k, v in headers.items()]
        return Request({"type": "http", "headers": raw, "client": ("127.0.0.1", 1)})

    assert api.client_ip(req({"x-forwarded-for": "1.2.3.4, 5.6.7.8"})) == "1.2.3.4"
    assert api.client_ip(req({"x-real-ip": "4.3.2.1"})) == "4.3.2.1"
    assert api.client_ip(req({})) == "127.0.0.1"


def test_unavailable_judge_records_failure_instead_of_crashing(client: TestClient) -> None:
    judge = api._UnavailableJudge("langchain/raven-1", ValueError("no API key"))
    with pytest.raises(RuntimeError, match="no API key"):
        judge.evaluate(StubAgent().run("t"))


def test_sqlite_tables_created_on_first_use(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path}/dev.db"
    settings = Settings(_env_file=None, database_url=url)
    sessions = api.get_session(settings)
    session = next(sessions)
    assert RunRepository(session).list_runs() == []
    sessions.close()
