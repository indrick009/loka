"""The « Prestation de service » catalogue, by hand (decision of 4 Dec 2026).

    python -m loka.interfaces.cli.services list
    python -m loka.interfaces.cli.services add KEY --name "Nom" --name-en "Name" \\
        --kind INTERNAL --about "ce que fait le service, pour l'IA"
    python -m loka.interfaces.cli.services on KEY
    python -m loka.interfaces.cli.services off KEY
    python -m loka.interfaces.cli.services provider +2376XXXXXXXX --name "Nom" --services website
    python -m loka.interfaces.cli.services providers
    python -m loka.interfaces.cli.services owed
    python -m loka.interfaces.cli.services place "Nom" --kind café --city Douala \
        --area Bonapriso --about "calme, wifi, salle de réunion" --tags travail,chic

A service is added switched off and turned on once its flow is ready; a
service switched off is never proposed. ``providers`` lists the providers, the
ones who joined on WhatsApp and wait for the owner too; ``provider`` lets one in
(or registers him), the name kept when not given. ``owed`` lists what idia owes each
provider: nothing is paid out yet.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from loka.bounded_contexts.conversation.infrastructure.persistence.messaging_models import (
    ConversationSessionRow,
)
from loka.bounded_contexts.services.domain.catalogue import KINDS, Service
from loka.bounded_contexts.services.domain.design import Provider
from loka.bounded_contexts.services.domain.places import OWNER, Place
from loka.bounded_contexts.services.infrastructure.place_store import SqlAlchemyPlacesStore
from loka.bounded_contexts.services.infrastructure.store import SqlAlchemyServicesStore
from loka.shared.domain.knowledge import market
from loka.shared.domain.pricing import QUOTED_SERVICES, fcfa, service_price
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import get_settings
from loka.shared.infrastructure.db.engine import Database


async def _run(args: argparse.Namespace) -> None:
    settings = get_settings()
    database = Database(settings.database, application_name="loka-services")
    await database.connect()
    try:
        async with unit_of_work(database) as uow:
            await _command(SqlAlchemyServicesStore(uow.session), uow.session, args)
            await uow.commit()
    finally:
        await database.dispose()


async def _command(
    store: SqlAlchemyServicesStore, session: AsyncSession, args: argparse.Namespace
) -> None:
    now = datetime.now(UTC)
    if args.command == "list":
        for service in await store.services(active_only=False):
            price = service_price(service.key)
            cost = fcfa(price) if price else "gratuit"
            if service.key in QUOTED_SERVICES:
                cost = "sur devis"
            print(
                f"{'ON ' if service.active else 'off'} {service.key:<12} {service.name_fr:<16} "
                f"{service.kind:<8} {cost}"
            )
        return
    if args.command == "add":
        if await store.service(args.key) is not None:
            raise SystemExit(f"{args.key} exists already")
        await store.save_service(
            Service.new(
                args.key,
                name_fr=args.name,
                name_en=args.name_en or args.name,
                kind=args.kind,
                about=args.about,
                now=now,
            )
        )
        print(f"added {args.key}, switched off")
        return
    if args.command in ("on", "off"):
        found = await store.service(args.key)
        if found is None:
            raise SystemExit(f"no service {args.key}")
        turned = found.activated() if args.command == "on" else found.deactivated()
        await store.save_service(turned)
        print(f"{args.key} {args.command}")
        return
    if args.command == "provider":
        await _provider(store, session, args, now)
        return
    if args.command == "providers":
        for provider in await store.all_providers():
            phone = await _phone_of(session, provider.user_id)
            print(
                f"{'ON ' if provider.active else 'attente'} {phone or '?':<14} "
                f"{provider.name:<24} {', '.join(provider.service_keys)}"
            )
        return
    if args.command == "place":
        city = market.resolve_city(args.city)
        if city is None:
            raise SystemExit(f"unknown city {args.city}")
        place = Place.new(
            args.name,
            kind=args.kind,
            city=city,
            neighbourhood=args.area or None,
            about=args.about,
            tags=tuple(args.tags.split(",")),
            source=OWNER,
            now=now,
        )
        await SqlAlchemyPlacesStore(session).save_place(place)
        print(f"place {place.name} ({place.kind}, {city}) added")
        return
    if args.command == "owed":
        owed = await store.owed()
        if not owed:
            print("nothing owed")
        for provider_id, amount in owed.items():
            print(f"{provider_id}  {fcfa(amount)}")


async def _provider(
    store: SqlAlchemyServicesStore, session: AsyncSession, args: argparse.Namespace, now: datetime
) -> None:
    user_id = await _user_of(session, args.phone)
    if user_id is None:
        raise SystemExit(f"{args.phone} never wrote to idia")
    keys = tuple(key.strip() for key in args.services.split(",") if key.strip())
    for key in keys:
        if await store.service(key) is None:
            raise SystemExit(f"no service {key}")
    known = await store.provider_of(user_id)
    name = args.name or (known.name if known else "")
    if not name:
        raise SystemExit("--name is needed for a new provider")
    await store.save_provider(
        Provider(
            provider_id=known.provider_id if known else uuid.uuid4(),
            user_id=user_id,
            name=name,
            service_keys=keys,
            active=True,
            created_at=known.created_at if known else now,
        )
    )
    print(f"provider {name}: {', '.join(keys)}, active")


async def _phone_of(session: AsyncSession, user_id: uuid.UUID) -> str | None:
    found = (
        await session.execute(
            select(ConversationSessionRow.phone_e164)
            .where(ConversationSessionRow.user_id == user_id)
            .limit(1)
        )
    ).scalar_one_or_none()
    return found if isinstance(found, str) else None


async def _user_of(session: AsyncSession, phone: str) -> uuid.UUID | None:
    """The user behind a number that has written to idia."""
    digits = re.sub(r"\D", "", phone)[-9:]
    found = (
        await session.execute(
            select(ConversationSessionRow.user_id)
            .where(
                ConversationSessionRow.phone_e164.like(f"%{digits}"),
                ConversationSessionRow.user_id.is_not(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return found if isinstance(found, uuid.UUID) else None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="services")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    add = sub.add_parser("add")
    add.add_argument("key")
    add.add_argument("--name", required=True)
    add.add_argument("--name-en", default="")
    add.add_argument("--kind", choices=KINDS, required=True)
    add.add_argument("--about", required=True, help="what it does, told to the AI")
    for name in ("on", "off"):
        sub.add_parser(name).add_argument("key")
    provider = sub.add_parser("provider")
    provider.add_argument("phone")
    provider.add_argument("--name", default="")
    provider.add_argument("--services", default="design", help="keys, comma separated")
    sub.add_parser("providers")
    place = sub.add_parser("place")
    place.add_argument("name")
    place.add_argument("--kind", required=True)
    place.add_argument("--city", required=True)
    place.add_argument("--area", default="")
    place.add_argument("--about", default="")
    place.add_argument("--tags", default="", help="comma separated")
    sub.add_parser("owed")
    asyncio.run(_run(parser.parse_args(argv)))


if __name__ == "__main__":
    main()
