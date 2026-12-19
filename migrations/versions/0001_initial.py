"""Initial schema: runs and evaluations.

Revision ID: 0001
Revises:
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from trajectory_eval.db import JSONText, TextType

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# SQL Server has no JSON type: JSON-encoded NVARCHAR(MAX) there (see trajectory_eval.db).
JSONType = (
    sa.JSON().with_variant(postgresql.JSONB(), "postgresql").with_variant(JSONText(), "mssql")
)


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("task", TextType, nullable=False),
        sa.Column("agent", sa.String(length=100), nullable=False),
        sa.Column("agent_model", sa.String(length=200), nullable=True),
        sa.Column("trajectory", JSONType, nullable=True),
        sa.Column("stop_reason", sa.String(length=32), nullable=True),
        sa.Column("n_steps", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=True),
        sa.Column("error", TextType, nullable=True),
        sa.Column("client_ip_hash", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
    )
    op.create_index("ix_runs_created_at", "runs", ["created_at"])
    op.create_index("ix_runs_client_ip_hash_created_at", "runs", ["client_ip_hash", "created_at"])

    op.create_table(
        "evaluations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("judge_model", sa.String(length=200), nullable=False),
        sa.Column("verdict", sa.String(length=16), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("reasoning", TextType, nullable=True),
        sa.Column("raw", JSONType, nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("error", TextType, nullable=True),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["runs.id"],
            name=op.f("fk_evaluations_run_id_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluations")),
    )
    op.create_index("ix_evaluations_run_id_created_at", "evaluations", ["run_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_evaluations_run_id_created_at", table_name="evaluations")
    op.drop_table("evaluations")
    op.drop_index("ix_runs_client_ip_hash_created_at", table_name="runs")
    op.drop_index("ix_runs_created_at", table_name="runs")
    op.drop_table("runs")
