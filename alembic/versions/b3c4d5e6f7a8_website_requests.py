"""« Prestation de service »: website requests, built by idia's developers.

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b3c4d5e6f7a8"
down_revision: str | None = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "website_requests",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("client_user_id", _UUID, nullable=False, index=True),
        sa.Column("brief", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("attachments", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("dev_id", _UUID, nullable=True, index=True),
        sa.Column("quote_xaf", sa.Integer(), nullable=True),
        sa.Column("site_url", sa.String(500), nullable=True),
        sa.Column("payer_phone", sa.String(20), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deposit_paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("balance_paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    catalogue = sa.table(
        "service_catalogue",
        sa.column("key", sa.String),
        sa.column("name_fr", sa.String),
        sa.column("name_en", sa.String),
        sa.column("kind", sa.String),
        sa.column("about", sa.Text),
        sa.column("active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        catalogue,
        [
            {
                "key": "website",
                "name_fr": "Site web",
                "name_en": "Website",
                "kind": "INTERNAL",
                "about": (
                    "Un site internet construit par un développeur d'idia : site vitrine "
                    "d'une activité, boutique en ligne, réservation, portfolio. Le client "
                    "dit ce qu'il veut, le développeur fait un devis ; s'il l'accepte, il "
                    "paie un acompte, le site est construit, puis il paie le reste quand "
                    "on le lui montre. Tout passe par idia."
                ),
                # Switched on by the owner once the flow is tested.
                "active": False,
                "created_at": datetime.now(UTC),
            }
        ],
    )


def downgrade() -> None:
    op.execute("delete from service_catalogue where key = 'website'")
    op.drop_table("website_requests")
