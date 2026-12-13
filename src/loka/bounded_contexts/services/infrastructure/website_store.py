"""Website requests on PostgreSQL (``domain/website_store.WebsiteStore``)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from loka.bounded_contexts.services.domain.website import (
    BUILDING,
    CANCELLED,
    DELIVERED,
    DEPOSIT_DUE,
    QUOTED,
    QUOTING,
    READY,
    WebsiteRequest,
)
from loka.bounded_contexts.services.infrastructure.website_models import WebsiteRequestRow

_FIELDS = (
    "brief",
    "status",
    "dev_id",
    "quote_xaf",
    "site_url",
    "payer_phone",
    "deposit_paid_at",
    "balance_paid_at",
)


class SqlAlchemyWebsiteStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def website(self, request_id: uuid.UUID) -> WebsiteRequest | None:
        row = await self._session.get(WebsiteRequestRow, request_id)
        return _website(row) if row is not None else None

    async def open_website_of(self, client_user_id: uuid.UUID) -> WebsiteRequest | None:
        row = (
            await self._session.execute(
                select(WebsiteRequestRow)
                .where(
                    WebsiteRequestRow.client_user_id == client_user_id,
                    WebsiteRequestRow.status.not_in((DELIVERED, CANCELLED)),
                )
                .order_by(WebsiteRequestRow.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return _website(row) if row is not None else None

    async def save_website(self, request: WebsiteRequest) -> None:
        row = await self._session.get(WebsiteRequestRow, request.request_id)
        if row is None:
            row = WebsiteRequestRow(
                id=request.request_id,
                client_user_id=request.client_user_id,
                created_at=request.created_at,
            )
            self._session.add(row)
        for name in _FIELDS:
            setattr(row, name, getattr(request, name))
        row.attachments = list(request.attachments)
        await self._session.flush()

    async def quoting(self) -> list[WebsiteRequest]:
        rows = (
            await self._session.execute(
                select(WebsiteRequestRow)
                .where(WebsiteRequestRow.status == QUOTING)
                .order_by(WebsiteRequestRow.created_at)
            )
        ).scalars()
        return [_website(row) for row in rows]

    async def websites_of_dev(self, dev_id: uuid.UUID) -> list[WebsiteRequest]:
        rows = (
            await self._session.execute(
                select(WebsiteRequestRow)
                .where(
                    WebsiteRequestRow.dev_id == dev_id,
                    WebsiteRequestRow.status.in_((QUOTED, DEPOSIT_DUE, BUILDING, READY)),
                )
                .order_by(WebsiteRequestRow.created_at)
            )
        ).scalars()
        return [_website(row) for row in rows]


def _website(row: WebsiteRequestRow) -> WebsiteRequest:
    return WebsiteRequest(
        request_id=row.id,
        client_user_id=row.client_user_id,
        brief=row.brief,
        status=row.status,
        created_at=row.created_at,
        attachments=list(row.attachments or ()),
        dev_id=row.dev_id,
        quote_xaf=row.quote_xaf,
        site_url=row.site_url,
        payer_phone=row.payer_phone,
        deposit_paid_at=row.deposit_paid_at,
        balance_paid_at=row.balance_paid_at,
    )
