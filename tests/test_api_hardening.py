"""Auth, rate limit by user, daily budget, logging, body cap, error hygiene, docs gating."""

from __future__ import annotations

import io
import json
import logging
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from api import index as api
from tests.api_support import Fakes
from trajectory_eval.db import RunRow
from trajectory_eval.observability import ROOT_LOGGER, JsonFormatter
from trajectory_eval.security import make_header

SECRET = "s" * 64
TASK = {"task": "What is 2+2?", "agent": "stub"}


def signed(
    method: str, path: str, user: str = "ada@example.com", *, ts: int | None = None, **kw: str
) -> dict[str, str]:
    ts = int(time.time()) if ts is None else ts
    return {
        "x-auth-user": user,
        "x-internal-auth": make_header(kw.get("secret", SECRET), ts, method, path, user),
    }


@pytest.fixture
def auth_on(fakes: Fakes) -> Fakes:
    fakes.settings.auth_enabled = True
    fakes.settings.internal_api_secret = SECRET
    return fakes


@pytest.fixture
def logs() -> Iterator[Callable[[], list[dict[str, Any]]]]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger(ROOT_LOGGER)
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.INFO)
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    logger.removeHandler(handler)
    logger.setLevel(previous)


# --------------------------------------------------------------------------- auth


def test_auth_disabled_needs_no_headers(client: TestClient) -> None:
    assert client.get("/api/py/agents").status_code == 200
    run = client.post("/api/py/runs", json=TASK).json()
    assert run["user_id"] is None


@pytest.mark.usefixtures("auth_on")
def test_auth_valid_signature_and_user_stored(client: TestClient) -> None:
    assert client.get("/api/py/agents", headers=signed("GET", "/api/py/agents")).status_code == 200
    resp = client.post("/api/py/runs", json=TASK, headers=signed("POST", "/api/py/runs"))
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["user_id"] == "ada@example.com"
    path = f"/api/py/runs/{run['id']}"
    assert client.get(path, headers=signed("GET", path)).json()["user_id"] == "ada@example.com"
    listed = client.get("/api/py/runs", headers=signed("GET", "/api/py/runs")).json()
    assert listed["runs"][0]["user_id"] == "ada@example.com"


@pytest.mark.usefixtures("auth_on")
@pytest.mark.parametrize(
    "headers",
    [
        {},  # missing
        {"x-auth-user": "ada@example.com"},  # signature missing
        signed("GET", "/api/py/agents", secret="wrong-secret"),  # bad signature
        signed("GET", "/api/py/runs"),  # signed for another path
        signed("POST", "/api/py/agents"),  # signed for another method
        {**signed("GET", "/api/py/agents"), "x-auth-user": "eve@example.com"},  # user swapped
        signed("GET", "/api/py/agents", ts=int(time.time()) - 301),  # expired
        {"x-auth-user": "ada@example.com", "x-internal-auth": "garbage"},  # malformed
    ],
    ids=["missing", "no-sig", "bad-sig", "path", "method", "user", "expired", "malformed"],
)
def test_auth_rejections_are_401(client: TestClient, headers: dict[str, str]) -> None:
    resp = client.get("/api/py/agents", headers=headers)
    assert resp.status_code == 401
    assert resp.json() == {"detail": "Not authenticated."}


@pytest.mark.usefixtures("auth_on")
def test_auth_protects_every_route_but_health(client: TestClient, fakes: Fakes) -> None:
    assert client.get("/api/py/health").status_code == 200
    assert client.get("/api/py/runs").status_code == 401
    assert client.get("/api/py/runs/00000000-0000-0000-0000-000000000000").status_code == 401
    assert client.post("/api/py/runs", json=TASK).status_code == 401
    rejudge = "/api/py/runs/00000000-0000-0000-0000-000000000000/evaluations"
    assert client.post(rejudge).status_code == 401
    assert fakes.agent.calls == []


def test_auth_fails_closed_without_secret(client: TestClient, fakes: Fakes) -> None:
    fakes.settings.auth_enabled = True
    fakes.settings.internal_api_secret = ""
    # Even a request "signed" with the empty key is refused.
    resp = client.get("/api/py/agents", headers=signed("GET", "/api/py/agents", secret=""))
    assert resp.status_code == 500
    assert "misconfigured" in resp.json()["detail"]
    assert client.get("/api/py/health").status_code == 200


@pytest.mark.usefixtures("auth_on")
def test_rate_limit_keyed_by_user_not_ip(client: TestClient, fakes: Fakes) -> None:
    limit = fakes.settings.rate_limit_per_hour
    for i in range(limit):  # same user from different IPs
        headers = {**signed("POST", "/api/py/runs"), "x-forwarded-for": f"10.0.0.{i}"}
        assert client.post("/api/py/runs", json=TASK, headers=headers).status_code == 201
    headers = {**signed("POST", "/api/py/runs"), "x-forwarded-for": "10.9.9.9"}
    blocked = client.post("/api/py/runs", json=TASK, headers=headers)
    assert blocked.status_code == 429
    # Another user behind the same IP is unaffected.
    other = {**signed("POST", "/api/py/runs", "bob@example.com"), "x-forwarded-for": "10.0.0.0"}
    assert client.post("/api/py/runs", json=TASK, headers=other).status_code == 201


# --------------------------------------------------------------------------- budget


def test_daily_budget_exhausted_is_429(client: TestClient, fakes: Fakes, engine: Engine) -> None:
    fakes.settings.daily_budget_usd = 0.5
    fakes.settings.rate_limit_per_hour = 0
    first = client.post("/api/py/runs", json=TASK).json()
    with Session(engine) as s:  # the stub's run cost is tiny: make it count
        s.execute(update(RunRow).where(RunRow.id == uuid.UUID(first["id"])).values(cost_usd=0.5))
        s.commit()

    blocked = client.post("/api/py/runs", json=TASK)
    assert blocked.status_code == 429
    assert "daily budget" in blocked.json()["detail"].lower()
    assert 0 < int(blocked.headers["retry-after"]) <= 86400
    rejudge = client.post(f"/api/py/runs/{first['id']}/evaluations")
    assert rejudge.status_code == 429
    assert len(fakes.agent.calls) == 1

    fakes.settings.daily_budget_usd = 0.0  # disabled
    assert client.post("/api/py/runs", json=TASK).status_code == 201


def test_budget_counts_only_today_utc(client: TestClient, fakes: Fakes, engine: Engine) -> None:
    fakes.settings.daily_budget_usd = 0.5
    first = client.post("/api/py/runs", json=TASK).json()
    yesterday = datetime.now(UTC).replace(hour=0, minute=0, second=0) - timedelta(hours=1)
    with Session(engine) as s:
        s.execute(
            update(RunRow)
            .where(RunRow.id == uuid.UUID(first["id"]))
            .values(cost_usd=10.0, created_at=yesterday)
        )
        s.commit()
    assert client.post("/api/py/runs", json=TASK).status_code == 201


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 12, 19, 23, 59, 30, tzinfo=UTC), 30),
        (datetime(2026, 12, 19, 0, 0, 0, tzinfo=UTC), 86400),
        (datetime(2026, 12, 19, 12, 0, 0, 500000, tzinfo=UTC), 43200),
    ],
)
def test_seconds_until_utc_midnight(now: datetime, expected: int) -> None:
    assert api.seconds_until_utc_midnight(now) == expected


# --------------------------------------------------------------------------- observability


def test_request_id_header_and_json_access_log(
    client: TestClient, logs: Callable[[], list[dict[str, Any]]]
) -> None:
    resp = client.get("/api/py/agents")
    request_id = resp.headers["x-request-id"]
    assert len(request_id) == 32
    access = [r for r in logs() if r["msg"] == "request"]
    assert access[-1] | {"duration_ms": 0} == {
        "ts": access[-1]["ts"],
        "level": "INFO",
        "logger": "trajectory_eval.http",
        "msg": "request",
        "request_id": request_id,
        "method": "GET",
        "path": "/api/py/agents",
        "status": 200,
        "duration_ms": 0,
    }


def test_request_id_from_vercel_header(client: TestClient) -> None:
    resp = client.get("/api/py/health", headers={"x-vercel-id": "cdg1::abc-123"})
    assert resp.headers["x-request-id"] == "cdg1::abc-123"


@pytest.mark.usefixtures("auth_on")
def test_run_log_has_metrics_and_no_task_text(
    client: TestClient, logs: Callable[[], list[dict[str, Any]]]
) -> None:
    task = {"task": "my secret customer data", "agent": "stub"}
    resp = client.post("/api/py/runs", json=task, headers=signed("POST", "/api/py/runs"))
    records = logs()
    assert "secret customer" not in json.dumps(records)
    (run_log,) = [r for r in records if r["msg"] == "run completed"]
    assert run_log["run_id"] == resp.json()["id"]
    assert run_log["request_id"] == resp.headers["x-request-id"]
    assert run_log["user"] == "ada@example.com"
    assert run_log["task_chars"] == len(task["task"])
    for key, value in {
        "agent": "stub",
        "model": "stub-model",
        "stop_reason": "final_answer",
        "n_steps": 4,
        "cost_usd": 0.0001,
        "judge_verdict": "pass",
        "judge_score": 0.9,
        "judge_ms": 150.0,
    }.items():
        assert run_log[key] == value, key
    access = [r for r in records if r["msg"] == "request"][-1]
    assert access["status"] == 201 and access["user"] == "ada@example.com"


def test_auth_rejection_is_logged_with_reason(
    client: TestClient, auth_on: Fakes, logs: Callable[[], list[dict[str, Any]]]
) -> None:
    client.get("/api/py/agents")
    (record,) = [r for r in logs() if r["msg"] == "auth rejected"]
    assert record["level"] == "WARNING" and "missing" in record["reason"]


# --------------------------------------------------------------------------- security basics


def test_body_too_large_is_413(client: TestClient, fakes: Fakes) -> None:
    big = {"task": "x" * (api.MAX_BODY_BYTES + 1), "agent": "stub"}
    resp = client.post("/api/py/runs", json=big)
    assert resp.status_code == 413
    assert "x-request-id" in resp.headers
    assert fakes.agent.calls == []


def test_chunked_body_too_large_is_413(client: TestClient, fakes: Fakes) -> None:
    def chunks() -> Iterator[bytes]:
        yield b'{"task": "'
        yield b"x" * api.MAX_BODY_BYTES
        yield b'", "agent": "stub"}'

    resp = client.post(
        "/api/py/runs", content=chunks(), headers={"content-type": "application/json"}
    )
    assert resp.status_code == 413
    assert fakes.agent.calls == []


def test_unhandled_error_is_generic_500(
    client: TestClient, logs: Callable[[], list[dict[str, Any]]]
) -> None:
    def boom() -> list[str]:
        raise RuntimeError("db password is hunter2")

    api.app.dependency_overrides[api.get_agent_names] = boom
    resp = client.get("/api/py/agents")
    assert resp.status_code == 500
    assert resp.json() == {
        "detail": "Internal server error",
        "request_id": resp.headers["x-request-id"],
    }
    assert "hunter2" not in resp.text and "Traceback" not in resp.text
    (error,) = [r for r in logs() if r["msg"] == "unhandled error"]
    assert "hunter2" in error["exc"]  # the detail stays in the server logs


def test_docs_public_in_open_mode(client: TestClient) -> None:
    assert client.get("/api/py/docs").status_code == 200
    schema = client.get("/api/py/openapi.json").json()
    assert "/api/py/runs" in schema["paths"]
    assert "/api/py/docs" not in schema["paths"]


@pytest.mark.parametrize("setting", ["auth_enabled", "expose_docs_off"])
def test_docs_hidden(client: TestClient, fakes: Fakes, setting: str) -> None:
    if setting == "auth_enabled":
        fakes.settings.auth_enabled = True
        fakes.settings.internal_api_secret = SECRET
    else:
        fakes.settings.expose_docs = False
    assert client.get("/api/py/docs").status_code == 404
    assert client.get("/api/py/openapi.json").status_code == 404
