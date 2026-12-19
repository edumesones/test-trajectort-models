from __future__ import annotations

import io
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, select
from sqlalchemy.dialects import mssql, postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool, StaticPool
from sqlalchemy.schema import CreateTable

from tests.storage_support import engine, session  # noqa: F401  (fixtures)
from trajectory_eval.db import (
    Base,
    EvaluationRow,
    JSONText,
    RunRow,
    create_db_engine,
    get_engine,
    is_sqlite,
    make_session_factory,
    normalize_database_url,
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "postgres://u:p@ep-x-pooler.neon.tech/db?sslmode=require",
            "postgresql+psycopg://u:p@ep-x-pooler.neon.tech/db?sslmode=require",
        ),
        ("postgresql://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("sqlite:///./x.db", "sqlite:///./x.db"),
    ],
)
def test_normalize_database_url(url: str, expected: str) -> None:
    assert normalize_database_url(url) == expected


def test_is_sqlite() -> None:
    assert is_sqlite("sqlite://")
    assert not is_sqlite("postgres://u@h/db")


def test_postgres_engine_uses_nullpool_without_prepared_statements() -> None:
    eng = create_db_engine("postgres://u:p@localhost:1/db")  # no connection is made
    assert isinstance(eng.pool, NullPool)
    assert eng.dialect.driver == "psycopg"


def test_sqlite_memory_engine_shares_one_connection() -> None:
    assert isinstance(create_db_engine("sqlite://").pool, StaticPool)


def test_get_engine_is_cached_per_url() -> None:
    assert get_engine("sqlite://") is get_engine("sqlite://")


def test_json_columns_are_jsonb_on_postgres() -> None:
    ddl = str(CreateTable(RunRow.__table__).compile(dialect=postgresql.dialect()))  # type: ignore[arg-type,no-untyped-call]
    assert "trajectory JSONB" in ddl
    assert "created_at TIMESTAMP WITH TIME ZONE" in ddl


def test_ddl_compiles_for_sql_server() -> None:
    dialect = mssql.dialect()  # type: ignore[no-untyped-call]
    runs = str(CreateTable(RunRow.__table__).compile(dialect=dialect))  # type: ignore[arg-type]
    evals = str(CreateTable(EvaluationRow.__table__).compile(dialect=dialect))  # type: ignore[arg-type]
    assert "id UNIQUEIDENTIFIER NOT NULL" in runs
    assert "created_at DATETIMEOFFSET NOT NULL" in runs
    assert "trajectory NVARCHAR(max) NULL" in runs  # JSON as text: SQL Server has no JSON type
    assert "task NVARCHAR(max) NOT NULL" in runs  # Unicode, so accents survive
    assert "user_id VARCHAR(320) NULL" in runs
    assert "criteria NVARCHAR(max) NULL" in evals
    assert "raw NVARCHAR(max) NULL" in evals
    assert "ON DELETE CASCADE" in evals


def test_json_text_round_trip() -> None:
    col = JSONText()
    dialect = mssql.dialect()  # type: ignore[no-untyped-call]
    value = {"a": [1, 2.5, None], "task": "¿Cuánto es 2+2?"}
    stored = col.process_bind_param(value, dialect)
    assert stored is not None and "Cuánto" in stored
    assert col.process_result_value(stored, dialect) == value
    assert col.process_bind_param(None, dialect) is None
    assert col.process_result_value(None, dialect) is None


def test_migrations_compile_for_sql_server() -> None:
    """Offline mode (``alembic upgrade head --sql``) renders every migration for mssql
    without a server or the pyodbc driver."""
    buffer = io.StringIO()
    cfg = _alembic_config("mssql+pyodbc://u:p@host/db?driver=ODBC+Driver+18+for+SQL+Server")
    cfg.output_buffer = buffer
    command.upgrade(cfg, "head", sql=True)
    sql = buffer.getvalue()
    assert "trajectory NVARCHAR(max) NULL" in sql
    assert "ALTER TABLE evaluations ADD criteria NVARCHAR(max) NULL" in sql
    assert "ALTER TABLE runs ADD user_id VARCHAR(320) NULL" in sql
    assert "CREATE INDEX ix_runs_user_id_created_at ON runs (user_id, created_at)" in sql
    assert "JSON" not in sql.replace("JSONB", "")


def test_indexes_exist(engine: Engine) -> None:  # noqa: F811
    insp = inspect(engine)
    run_ix = {ix["name"] for ix in insp.get_indexes("runs")}
    assert {
        "ix_runs_created_at",
        "ix_runs_client_ip_hash_created_at",
        "ix_runs_user_id_created_at",
    } <= run_ix
    eval_ix = {ix["name"] for ix in insp.get_indexes("evaluations")}
    assert "ix_evaluations_run_id_created_at" in eval_ix


def test_foreign_key_enforced_and_cascade(engine: Engine) -> None:  # noqa: F811
    factory = make_session_factory(engine)
    with factory() as s:
        s.add(EvaluationRow(run_id=uuid.uuid4(), judge_model="j"))  # dangling FK
        with pytest.raises(IntegrityError):
            s.commit()
    with factory() as s:
        run = RunRow(task="t", agent="a")
        s.add(run)
        s.flush()
        s.add(EvaluationRow(run_id=run.id, judge_model="j", verdict="pass"))
        s.commit()
        s.delete(run)
        s.commit()
        assert s.scalars(select(EvaluationRow)).all() == []


def test_created_at_defaults_to_utc(engine: Engine) -> None:  # noqa: F811
    with make_session_factory(engine)() as s:
        run = RunRow(task="t", agent="a")
        s.add(run)
        s.commit()
        assert run.created_at.utcoffset() is not None
        assert run.n_steps == 0


def _alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    return cfg


def test_migrations_match_models(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(_alembic_config(url), "head")
    eng = create_db_engine(url)
    with eng.connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
        )
    assert diff == []
    command.check(_alembic_config(url))  # `alembic check`: raises on any drift
    command.downgrade(_alembic_config(url), "0002")
    assert "user_id" not in {c["name"] for c in inspect(eng).get_columns("runs")}
    command.upgrade(_alembic_config(url), "head")
    command.downgrade(_alembic_config(url), "base")
    assert set(inspect(eng).get_table_names()) == {"alembic_version"}
    eng.dispose()
