"""Dating: each profile's rating, 1 to 5 (owner, 29 Dec 2026).

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: str | None = "b3c4d5e6f7a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dating_profiles", sa.Column("rating", sa.Float(), nullable=True))
    op.add_column("dating_profiles", sa.Column("rating_start", sa.Float(), nullable=True))
    op.add_column(
        "dating_profiles",
        sa.Column("rating_photo", sa.String(255), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("dating_profiles", "rating_photo")
    op.drop_column("dating_profiles", "rating_start")
    op.drop_column("dating_profiles", "rating")
