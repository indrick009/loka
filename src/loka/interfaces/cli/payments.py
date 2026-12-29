"""Mark a Mobile Money operator unavailable, or available again (owner, 28 Dec 2026).

    python -m loka.interfaces.cli.payments status
    python -m loka.interfaces.cli.payments down orange
    python -m loka.interfaces.cli.payments up orange
    python -m loka.interfaces.cli.payments waiting orange [--clear]

While an operator is down, a member who wants to pay on it is told so and
offered the other one; he is remembered. ``up`` lists who waited, so each can
be told it works again; nobody is written to from here. ``--clear`` forgets
them once they have been told.
"""

from __future__ import annotations

import argparse
import asyncio
import uuid

from redis.asyncio import Redis
from sqlalchemy import select

from loka.bounded_contexts.auth.infrastructure.persistence.models import UserRow
from loka.bounded_contexts.payment.infrastructure.operator_switch import DOWN_KEY, waiting_key
from loka.shared.infrastructure.config.settings import Settings, get_settings
from loka.shared.infrastructure.db.engine import Database

_OPERATORS = {"orange": "ORANGE", "mtn": "MTN"}


async def _waiting(settings: Settings, redis: Redis, operator: str) -> None:
    ids = sorted(str(i) for i in await redis.smembers(waiting_key(operator)))
    print(f"{len(ids)} member(s) waiting for {operator}")
    if not ids:
        return
    database = Database(settings.database, application_name="loka-payments")
    await database.connect()
    try:
        async with database.session() as session:
            rows = await session.execute(
                select(UserRow.phone_e164, UserRow.display_name).where(
                    UserRow.id.in_([uuid.UUID(i) for i in ids])
                )
            )
            for phone, name in rows:
                print(f"  {phone}  {name or '-'}")
    finally:
        await database.dispose()


async def run(settings: Settings, args: argparse.Namespace) -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    operator = _OPERATORS.get((args.operator or "").casefold(), "")
    if args.command != "status" and not operator:
        raise SystemExit("operator: orange or mtn")
    if args.command == "down":
        await redis.sadd(DOWN_KEY, operator)
    elif args.command == "up":
        await redis.srem(DOWN_KEY, operator)
    if args.command in ("up", "waiting"):
        await _waiting(settings, redis, operator)
        if args.clear:
            await redis.delete(waiting_key(operator))
            print("  forgotten")
    down = sorted(str(o) for o in await redis.smembers(DOWN_KEY))
    print("unavailable: " + (", ".join(down) if down else "none"))
    await redis.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "down", "up", "waiting"))
    parser.add_argument("operator", nargs="?")
    parser.add_argument("--clear", action="store_true")
    asyncio.run(run(get_settings(), parser.parse_args()))


if __name__ == "__main__":
    main()
