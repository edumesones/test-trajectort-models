"""FastAPI app: the Vercel Python Function entrypoint (see docs/api-contract.md).

Every route lives under ``/api/py``. Locally: ``uv run uvicorn api.index:app --reload``.
"""

# ruff: noqa: E402  (imports follow the sys.path shim below)
# No `from __future__ import annotations`: FastAPI/Pydantic resolve annotations eagerly,
# which keeps working however the serverless runtime loads this file.
import sys
from pathlib import Path

# The package uses a src/ layout. On Vercel only third-party deps are installed from
# requirements.txt, but the project files (src/ included) are bundled with the function,
# so make `trajectory_eval` importable from source. A no-op when it is already installed
# (uv venv, editable install).
_SRC = Path(__file__).resolve().parent.parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import logging
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trajectory_eval.agents.base import Agent
from trajectory_eval.config import Settings, get_settings
from trajectory_eval.db import create_all, get_engine, is_sqlite, make_session_factory
from trajectory_eval.judge import Judge
from trajectory_eval.repository import RunRepository
from trajectory_eval.schemas import Evaluation, RunRecord, RunRequest, RunSummary, Trajectory
from trajectory_eval.service import (
    NoTrajectoryError,
    RunNotFoundError,
    execute_run,
    hash_client_ip,
    rejudge_run,
)

logger = logging.getLogger("trajectory_eval.api")

RATE_LIMIT_WINDOW = timedelta(hours=1)


# --------------------------------------------------------------------------- response models


class HealthResponse(BaseModel):
    status: str = "ok"


class AgentsResponse(BaseModel):
    agents: list[str]


class RunsResponse(BaseModel):
    runs: list[RunSummary]


class RejudgeRequest(BaseModel):
    judge_model: str | None = Field(
        default=None, description="Override the configured judge model for this evaluation."
    )


# --------------------------------------------------------------------------- dependencies

SettingsDep = Annotated[Settings, Depends(get_settings)]


@lru_cache(maxsize=8)
def _engine_for(url: str) -> Engine:
    engine = get_engine(url)
    if is_sqlite(url):
        create_all(engine)  # dev convenience; Postgres schema is managed by Alembic
    return engine


def get_session(settings: SettingsDep) -> Generator[Session]:
    session = make_session_factory(_engine_for(settings.database_url))()
    try:
        yield session
    finally:
        session.close()


def get_repository(session: Annotated[Session, Depends(get_session)]) -> RunRepository:
    return RunRepository(session)


RepoDep = Annotated[RunRepository, Depends(get_repository)]

AgentResolver = Callable[[str], Agent]
JudgeFactory = Callable[[Settings], Judge]


def get_agent_resolver() -> AgentResolver:
    from trajectory_eval.agents import get_agent

    return get_agent


def get_agent_names() -> list[str]:
    from trajectory_eval.agents import available_agents

    return available_agents()


class _UnavailableJudge:
    """Stands in for a judge that could not be built (e.g. missing API key).

    The run is still executed and stored; the build error is recorded as a failed
    evaluation, so the run can be re-judged once the judge is configured.
    """

    def __init__(self, model: str, error: Exception) -> None:
        self.model = model
        self._error = error

    def evaluate(self, trajectory: Trajectory) -> Evaluation:
        raise RuntimeError(f"Judge unavailable: {type(self._error).__name__}: {self._error}")


def _build_judge(settings: Settings) -> Judge:
    from trajectory_eval.evaluator import build_judge

    try:
        return build_judge(settings)
    except Exception as exc:
        logger.exception("Could not build judge %s", settings.judge_model)
        return _UnavailableJudge(settings.judge_model, exc)


def get_judge_factory() -> JudgeFactory:
    return _build_judge


def client_ip(request: Request) -> str:
    """Client IP as seen by Vercel's edge (it sets x-forwarded-for / x-real-ip).

    Outside Vercel these headers are client-controlled; the limiter is abuse
    protection, not security.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


def get_client_ip_hash(request: Request, settings: SettingsDep) -> str:
    return hash_client_ip(client_ip(request), settings.ip_hash_salt)


ClientIpHashDep = Annotated[str, Depends(get_client_ip_hash)]


def enforce_rate_limit(ip_hash: ClientIpHashDep, repo: RepoDep, settings: SettingsDep) -> str:
    """DB-backed limiter: serverless instances share no memory, the database is the
    only shared state. Counts this client's runs in the last hour. Not atomic: a
    burst of concurrent requests can overshoot slightly, which is acceptable here."""
    limit = settings.rate_limit_per_hour
    if limit > 0:
        since = datetime.now(UTC) - RATE_LIMIT_WINDOW
        if repo.count_recent_runs(ip_hash, since) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded: {limit} runs per hour. Try again later.",
                headers={"Retry-After": str(int(RATE_LIMIT_WINDOW.total_seconds()))},
            )
    return ip_hash


RateLimitedIpHashDep = Annotated[str, Depends(enforce_rate_limit)]


# --------------------------------------------------------------------------- app

app = FastAPI(
    title="trajectory-eval",
    version="0.1.0",
    docs_url="/api/py/docs",
    redoc_url=None,
    openapi_url="/api/py/openapi.json",
)


@app.get("/api/py/health")
def health() -> HealthResponse:
    return HealthResponse()


@app.get("/api/py/agents")
def list_agents(names: Annotated[list[str], Depends(get_agent_names)]) -> AgentsResponse:
    return AgentsResponse(agents=names)


@app.post("/api/py/runs", status_code=status.HTTP_201_CREATED)
def create_run(
    body: RunRequest,
    repo: RepoDep,
    settings: SettingsDep,
    resolve_agent: Annotated[AgentResolver, Depends(get_agent_resolver)],
    judge_factory: Annotated[JudgeFactory, Depends(get_judge_factory)],
    ip_hash: RateLimitedIpHashDep,
) -> RunRecord:
    try:
        agent = resolve_agent(body.agent)
    except KeyError as exc:
        detail = exc.args[0] if exc.args else f"Unknown agent {body.agent!r}"
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(detail)) from exc
    return execute_run(body, agent, judge_factory(settings), repo, client_ip_hash=ip_hash)


@app.get("/api/py/runs")
def list_runs(repo: RepoDep, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> RunsResponse:
    return RunsResponse(runs=repo.list_runs(limit))


@app.get("/api/py/runs/{run_id}")
def get_run(run_id: UUID, repo: RepoDep) -> RunRecord:
    record = repo.get_run(run_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Run {run_id} not found")
    return record


@app.post("/api/py/runs/{run_id}/evaluations", status_code=status.HTTP_201_CREATED)
def rejudge(
    run_id: UUID,
    repo: RepoDep,
    settings: SettingsDep,
    judge_factory: Annotated[JudgeFactory, Depends(get_judge_factory)],
    _ip_hash: RateLimitedIpHashDep,
    body: RejudgeRequest | None = None,
) -> RunRecord:
    if body is not None and body.judge_model:
        settings = settings.model_copy(update={"judge_model": body.judge_model})
    try:
        return rejudge_run(run_id, judge_factory(settings), repo)
    except RunNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Run {run_id} not found") from exc
    except NoTrajectoryError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
