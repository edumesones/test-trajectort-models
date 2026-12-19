"""Per-question judge results on evaluations.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from trajectory_eval.db import JSONText

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# SQL Server has no JSON type: JSON-encoded NVARCHAR(MAX) there (see trajectory_eval.db).
JSONType = (
    sa.JSON().with_variant(postgresql.JSONB(), "postgresql").with_variant(JSONText(), "mssql")
)


def upgrade() -> None:
    op.add_column("evaluations", sa.Column("criteria", JSONType, nullable=True))


def downgrade() -> None:
    op.drop_column("evaluations", "criteria")
