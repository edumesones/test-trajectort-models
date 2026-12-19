"""Storage layer: SQLAlchemy 2.0 typed ORM models and engine/session factories.

Two tables:

* ``runs``: one row per agent execution (task, trajectory, usage, latency, errors).
* ``evaluations``: one row per judge call on a run. A run can have many, so stored
  trajectories can be re-judged (another judge model, a new prompt) without running
  the agent again. The "current" evaluation of a run is its most recent one.

Works on sqlite (local dev, tests), Postgres (Neon in production) and SQL Server
(``mssql+pyodbc://``, optional extra ``mssql``). JSON columns become ``JSONB`` on
Postgres and JSON-encoded ``NVARCHAR(MAX)`` on SQL Server, which has no JSON type.
Free text (`TextType`) is ``TEXT`` elsewhere and ``NVARCHAR(max)`` on SQL Server: plain
``Text`` would be ``VARCHAR(max)`` (mangles accents) and ``UnicodeText`` becomes the
deprecated ``NTEXT`` whenever the server version is unknown (offline DDL).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    TypeDecorator,
    UnicodeText,
    Uuid,
    create_engine,
    event,
)
from sqlalchemy.dialects.mssql import NVARCHAR
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import make_url
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)
from sqlalchemy.pool import NullPool, StaticPool

TextType = UnicodeText().with_variant(NVARCHAR(), "mssql")  # NVARCHAR() = NVARCHAR(max)


class JSONText(TypeDecorator[Any]):
    """JSON stored as ``NVARCHAR(max)``, for SQL Server (which has no JSON type)."""

    impl = NVARCHAR
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> str | None:
        return None if value is None else json.dumps(value, ensure_ascii=False)

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        return None if value is None else json.loads(value)


JSONType = JSON().with_variant(JSONB(), "postgresql").with_variant(JSONText(), "mssql")

# Deterministic constraint names, so Alembic migrations are stable across backends.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy reads this class attribute
        dict[str, Any]: JSONType,
        datetime: DateTime(timezone=True),
    }


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    task: Mapped[str] = mapped_column(TextType)
    agent: Mapped[str] = mapped_column(String(100))
    agent_model: Mapped[str | None] = mapped_column(String(200))
    # Serialised `schemas.Trajectory`; NULL when the agent crashed before producing one.
    trajectory: Mapped[dict[str, Any] | None]
    stop_reason: Mapped[str | None] = mapped_column(String(32))
    n_steps: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(TextType)
    # sha256(salt + ip) hex digest; the raw IP is never stored.
    client_ip_hash: Mapped[str | None] = mapped_column(String(64))
    # Authenticated user (X-Auth-User) when auth is enabled; NULL for anonymous runs.
    user_id: Mapped[str | None] = mapped_column(String(320))

    evaluations: Mapped[list[EvaluationRow]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="EvaluationRow.created_at",
    )

    __table_args__ = (
        Index("ix_runs_created_at", "created_at"),
        Index("ix_runs_client_ip_hash_created_at", "client_ip_hash", "created_at"),
        Index("ix_runs_user_id_created_at", "user_id", "created_at"),
    )


class EvaluationRow(Base):
    __tablename__ = "evaluations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("runs.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    judge_model: Mapped[str] = mapped_column(String(200))
    verdict: Mapped[str | None] = mapped_column(String(16))  # NULL when the judge failed
    score: Mapped[float | None] = mapped_column(Float)
    reasoning: Mapped[str | None] = mapped_column(TextType)
    criteria: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType)
    raw: Mapped[dict[str, Any] | None]
    latency_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(TextType)

    run: Mapped[RunRow] = relationship(back_populates="evaluations")

    __table_args__ = (Index("ix_evaluations_run_id_created_at", "run_id", "created_at"),)


# --------------------------------------------------------------------------- engine


def normalize_database_url(url: str) -> str:
    """Map the URLs Neon/Vercel inject (``postgres://``, ``postgresql://``) to psycopg 3.

    SQLAlchemy would otherwise pick psycopg2 (not installed) or reject ``postgres://``.
    Query parameters such as ``sslmode=require`` are kept untouched.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def is_sqlite(url: str) -> bool:
    return make_url(normalize_database_url(url)).get_backend_name() == "sqlite"


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def create_db_engine(url: str) -> Engine:
    """Build an engine suited to the backend (uncached; see `get_engine`).

    * Postgres: ``NullPool``. Serverless instances are short-lived and frozen between
      invocations, so a client-side pool only holds stale sockets; Neon's pooler
      (PgBouncer, the ``-pooler`` host) does the pooling. Prepared statements are
      disabled because PgBouncer in transaction mode does not keep them across
      transactions.
    * sqlite: usable from FastAPI's threadpool; in-memory databases share a single
      connection so every session sees the same data.
    """
    url = normalize_database_url(url)
    sa_url = make_url(url)
    if sa_url.get_backend_name() == "sqlite":
        kwargs: dict[str, Any] = {"connect_args": {"check_same_thread": False}}
        if sa_url.database in (None, "", ":memory:"):
            kwargs["poolclass"] = StaticPool
        engine = create_engine(url, **kwargs)
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
        return engine
    connect_args: dict[str, Any] = {}
    if sa_url.get_driver_name() == "psycopg":
        connect_args["prepare_threshold"] = None
    return create_engine(url, poolclass=NullPool, connect_args=connect_args)


@lru_cache(maxsize=8)
def get_engine(url: str) -> Engine:
    """Process-wide engine per URL (reused across warm serverless invocations)."""
    return create_db_engine(url)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    # expire_on_commit=False: ORM objects stay readable after the repository commits.
    return sessionmaker(bind=engine, expire_on_commit=False)


def create_all(engine: Engine) -> None:
    """Create tables directly (sqlite dev/tests only; Postgres is managed by Alembic)."""
    Base.metadata.create_all(engine)
