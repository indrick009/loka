"""The services store on PostgreSQL (``domain/store.ServicesStore``)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from loka.bounded_contexts.services.domain.catalogue import Service
from loka.bounded_contexts.services.domain.design import (
    ANSWER_HOURS,
    CANCELLED,
    DELIVERED,
    OPEN,
    DesignRequest,
    Earning,
    Proposal,
    Provider,
)
from loka.bounded_contexts.services.infrastructure.models import (
    DesignProposalRow,
    DesignRequestRow,
    ProviderEarningRow,
    ServiceProviderRow,
    ServiceRow,
)


class SqlAlchemyServicesStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def services(self, *, active_only: bool) -> list[Service]:
        statement = select(ServiceRow).order_by(ServiceRow.created_at)
        if active_only:
            statement = statement.where(ServiceRow.active.is_(True))
        return [_service(row) for row in (await self._session.execute(statement)).scalars()]

    async def service(self, key: str) -> Service | None:
        row = await self._session.get(ServiceRow, key)
        return _service(row) if row is not None else None

    async def save_service(self, service: Service) -> None:
        row = await self._session.get(ServiceRow, service.key)
        if row is None:
            row = ServiceRow(key=service.key, created_at=service.created_at)
            self._session.add(row)
        row.name_fr, row.name_en = service.name_fr, service.name_en
        row.kind, row.about, row.active = service.kind, service.about, service.active
        await self._session.flush()

    async def providers_of(self, service_key: str) -> list[Provider]:
        rows = (
            await self._session.execute(
                select(ServiceProviderRow).where(ServiceProviderRow.active.is_(True))
            )
        ).scalars()
        return [p for p in (_provider(row) for row in rows) if p.offers(service_key)]

    async def provider_of(self, user_id: uuid.UUID) -> Provider | None:
        row = (
            await self._session.execute(
                select(ServiceProviderRow).where(ServiceProviderRow.user_id == user_id)
            )
        ).scalar_one_or_none()
        return _provider(row) if row is not None else None

    async def provider(self, provider_id: uuid.UUID) -> Provider | None:
        row = await self._session.get(ServiceProviderRow, provider_id)
        return _provider(row) if row is not None else None

    async def all_providers(self) -> list[Provider]:
        rows = (
            await self._session.execute(
                select(ServiceProviderRow).order_by(ServiceProviderRow.created_at)
            )
        ).scalars()
        return [_provider(row) for row in rows]

    async def save_provider(self, provider: Provider) -> None:
        row = await self._session.get(ServiceProviderRow, provider.provider_id)
        if row is None:
            row = ServiceProviderRow(
                id=provider.provider_id, user_id=provider.user_id, created_at=provider.created_at
            )
            self._session.add(row)
        row.name, row.active = provider.name, provider.active
        row.service_keys = list(provider.service_keys)
        await self._session.flush()

    async def request(self, request_id: uuid.UUID) -> DesignRequest | None:
        row = await self._session.get(DesignRequestRow, request_id)
        return await self._request(row) if row is not None else None

    async def open_request_of(self, client_user_id: uuid.UUID) -> DesignRequest | None:
        row = (
            await self._session.execute(
                select(DesignRequestRow)
                .where(
                    DesignRequestRow.client_user_id == client_user_id,
                    DesignRequestRow.status.not_in((DELIVERED, CANCELLED)),
                )
                .order_by(DesignRequestRow.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return await self._request(row) if row is not None else None

    async def save_request(self, request: DesignRequest) -> None:
        row = await self._session.get(DesignRequestRow, request.request_id)
        if row is None:
            row = DesignRequestRow(
                id=request.request_id,
                client_user_id=request.client_user_id,
                created_at=request.created_at,
            )
            self._session.add(row)
        row.service_key, row.brief, row.status = request.service_key, request.brief, request.status
        row.price_xaf, row.chosen_id, row.paid_at = (
            request.price_xaf,
            request.chosen_id,
            request.paid_at,
        )
        row.payer_phone, row.attachments = request.payer_phone, list(request.attachments)
        known = set(
            (
                await self._session.execute(
                    select(DesignProposalRow.id).where(
                        DesignProposalRow.request_id == request.request_id
                    )
                )
            ).scalars()
        )
        for p in request.proposals:
            if p.proposal_id not in known:
                self._session.add(
                    DesignProposalRow(
                        id=p.proposal_id,
                        request_id=request.request_id,
                        provider_id=p.provider_id,
                        original_key=p.original_key,
                        preview_key=p.preview_key,
                        received_at=p.received_at,
                    )
                )
        await self._session.flush()

    async def answerable(self, service_key: str, *, now: datetime) -> list[DesignRequest]:
        rows = (
            await self._session.execute(
                select(DesignRequestRow)
                .where(
                    DesignRequestRow.service_key == service_key,
                    DesignRequestRow.status == OPEN,
                    DesignRequestRow.paid_at >= now - timedelta(hours=ANSWER_HOURS),
                )
                .order_by(DesignRequestRow.paid_at)
            )
        ).scalars()
        requests = [await self._request(row) for row in rows]
        return [request for request in requests if request.takes_proposals(now)]

    async def record_earning(self, earning: Earning) -> None:
        self._session.add(
            ProviderEarningRow(
                id=earning.earning_id,
                provider_id=earning.provider_id,
                request_id=earning.request_id,
                amount_xaf=earning.amount_xaf,
                created_at=earning.created_at,
            )
        )
        await self._session.flush()

    async def owed(self) -> dict[uuid.UUID, int]:
        rows = await self._session.execute(
            select(
                ProviderEarningRow.provider_id, func.sum(ProviderEarningRow.amount_xaf)
            ).group_by(ProviderEarningRow.provider_id)
        )
        return {provider: int(total) for provider, total in rows.all()}

    async def _request(self, row: DesignRequestRow) -> DesignRequest:
        proposals = (
            await self._session.execute(
                select(DesignProposalRow)
                .where(DesignProposalRow.request_id == row.id)
                .order_by(DesignProposalRow.received_at)
            )
        ).scalars()
        return DesignRequest(
            request_id=row.id,
            client_user_id=row.client_user_id,
            service_key=row.service_key,
            brief=row.brief,
            status=row.status,
            price_xaf=row.price_xaf,
            created_at=row.created_at,
            paid_at=row.paid_at,
            chosen_id=row.chosen_id,
            payer_phone=row.payer_phone,
            attachments=list(row.attachments or ()),
            proposals=[
                Proposal(p.id, p.provider_id, p.original_key, p.preview_key, p.received_at)
                for p in proposals
            ],
        )


def _service(row: ServiceRow) -> Service:
    return Service(
        key=row.key,
        name_fr=row.name_fr,
        name_en=row.name_en,
        kind=row.kind,
        about=row.about,
        active=row.active,
        created_at=row.created_at,
    )


def _provider(row: ServiceProviderRow) -> Provider:
    return Provider(
        provider_id=row.id,
        user_id=row.user_id,
        name=row.name,
        service_keys=tuple(row.service_keys or ()),
        active=row.active,
        created_at=row.created_at,
    )
