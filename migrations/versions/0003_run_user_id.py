"""Authenticated user on runs (optional login, docs/internal-auth.md).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("user_id", sa.String(length=320), nullable=True))
    op.create_index("ix_runs_user_id_created_at", "runs", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_runs_user_id_created_at", table_name="runs")
    op.drop_column("runs", "user_id")
