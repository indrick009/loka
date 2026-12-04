"""« Prestation de service »: the catalogue, design requests, providers, earnings.

The two first services are added switched off; the owner turns each on once
its flow is ready (decision of 4 Dec 2026).

Revision ID: f1a2b3c4d5e6
Revises: e9f0a1b2c3d4
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    catalogue = op.create_table(
        "service_catalogue",
        sa.Column("key", sa.String(40), primary_key=True),
        sa.Column("name_fr", sa.String(80), nullable=False),
        sa.Column("name_en", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("about", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "service_providers",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("service_keys", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "design_requests",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("client_user_id", _UUID, nullable=False, index=True),
        sa.Column("service_key", sa.String(40), nullable=False),
        sa.Column("brief", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("price_xaf", sa.Integer(), nullable=False),
        sa.Column("chosen_id", _UUID, nullable=True),
        sa.Column("payer_phone", sa.String(20), nullable=True),
        sa.Column("attachments", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "design_proposals",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("request_id", _UUID, nullable=False, index=True),
        sa.Column("provider_id", _UUID, nullable=False),
        sa.Column("original_key", sa.String(255), nullable=False),
        sa.Column("preview_key", sa.String(255), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("request_id", "provider_id"),
    )
    op.create_table(
        "provider_earnings",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("provider_id", _UUID, nullable=False),
        sa.Column("request_id", _UUID, nullable=False, unique=True),
        sa.Column("amount_xaf", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    now = datetime.now(UTC)
    op.bulk_insert(
        catalogue,
        [
            {
                "key": "design",
                "name_fr": "Design",
                "name_en": "Design",
                "kind": "INTERNAL",
                "about": (
                    "Tout ce qui est graphique : flyer, affiche, photo restaurée ou "
                    "retouchée, programme de mariage ou de deuil, carte d'invitation, logo. "
                    "Prix unique payé d'avance ; la demande part chez nos designers, le "
                    "client reçoit jusqu'à 4 propositions en 24 h, en aperçu, et choisit "
                    "celle qu'il veut ; il reçoit alors le fichier en pleine qualité."
                ),
                "active": False,
                "created_at": now,
            },
            {
                "key": "places",
                "name_fr": "Lieux",
                "name_en": "Places",
                "kind": "EXTERNAL",
                "about": (
                    "Trouver un endroit : un lieu chic pour travailler, un bar calme, une "
                    "salle de fête… d'après les lieux connus d'idia et les avis des "
                    "membres. Quand idia n'en connaît pas, il le dit, et invite à partager "
                    "son expérience et la localisation pour aider les autres."
                ),
                "active": False,
                "created_at": now,
            },
        ],
    )


def downgrade() -> None:
    for table in (
        "provider_earnings",
        "design_proposals",
        "design_requests",
        "service_providers",
        "service_catalogue",
    ):
        op.drop_table(table)
