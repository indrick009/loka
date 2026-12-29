"""Worker bootstrap.

One process per queue family. Consumers are idempotent, so scaling out means
starting more processes, not changing code.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal

from redis.asyncio import Redis

from loka.bounded_contexts.conversation.infrastructure.composition import validate_ai_settings
from loka.interfaces.worker.maintenance_desk import replay_forever
from loka.interfaces.workers import (
    ai_watch,
    booking_payments,
    dating_morning,
    dating_nudges,
    housing_payments,
    menu_reminders,
    openrouter_watch,
    referral_commissions,
    unlock_payments,
)
from loka.interfaces.workers.demand_follow_up import sweep_forever
from loka.interfaces.workers.registry import handler_registry
from loka.shared.infrastructure.broker.topology import Broker
from loka.shared.infrastructure.config.settings import get_settings
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import configure_logging, get_logger
from loka.shared.infrastructure.worker.consumers import build_consumers
from loka.shared.infrastructure.worker.outbox_dispatcher import OutboxDispatcher


async def run() -> None:
    settings = get_settings()
    configure_logging(
        level=settings.observability.log_level,
        json_output=settings.observability.log_json,
    )
    logger = get_logger("worker")

    # Before any consumer starts: a worker that boots with an AI pipeline it
    # cannot run safely would accept traffic and then answer every landlord
    # badly, which is worse than refusing to start.
    validate_ai_settings(settings)

    database = Database(settings.database, application_name=f"{settings.service_name}-worker")
    await database.connect()
    broker = Broker(settings.broker)
    await broker.connect()
    await broker.declare_topology()

    consumers = build_consumers(broker, database, settings, handler_registry())
    for consumer in consumers:
        await consumer.start()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    logger.info("worker_started", queues=[c.queue_spec.name for c in consumers])

    # Rows committed by a consumer only reach the broker through the outbox, so
    # without this loop the AI analysis, the outbound WhatsApp replies and every
    # projection stay silent while the workers look healthy. Claiming is done
    # with SKIP LOCKED, so a second worker process publishes nothing twice.
    dispatcher = OutboxDispatcher(database, broker)
    dispatch_task = asyncio.create_task(dispatcher.run_forever(), name="outbox-dispatcher")
    logger.info("outbox_dispatcher_started")
    # A month on, a tenant is asked whether he is still looking; a week of
    # silence after that ends the search. Nothing else would ever end it.
    follow_up_task = asyncio.create_task(sweep_forever(database), name="demand-follow-up")
    # A validated Mobile Money withdrawal becomes a bus ticket.
    booking_task = asyncio.create_task(
        booking_payments.sweep_forever(database, settings), name="booking-payments"
    )
    # A validated paid unlock hands over the two contacts.
    unlock_task = asyncio.create_task(
        unlock_payments.sweep_forever(database, settings), name="unlock-payments"
    )
    # A paid lodging unlock, settled without waiting for a webhook.
    housing_task = asyncio.create_task(
        housing_payments.sweep_forever(database, settings), name="housing-payments"
    )

    # 10 % of a referee's settled purchase, credited to whoever brought them.
    referral_task = asyncio.create_task(
        referral_commissions.sweep_forever(database, settings), name="referral-commissions"
    )

    # Each morning, a restaurant whose menu is not out is asked for it.
    menu_task = asyncio.create_task(
        menu_reminders.sweep_forever(database, settings), name="menu-reminders"
    )

    # Maintenance over: the messages kept meanwhile are answered by themselves.
    maintenance_task = asyncio.create_task(
        replay_forever(database, Redis.from_url(settings.redis_url, decode_responses=True)),
        name="maintenance-replay",
    )

    # OpenRouter, the backup behind the shared model proxy, watched for credit.
    openrouter_task = asyncio.create_task(
        openrouter_watch.watch_forever(database, settings), name="openrouter-watch"
    )

    # The AI stops answering: the messages are kept until « IA rétablie ».
    ai_watch_task = asyncio.create_task(
        ai_watch.watch_forever(database, settings), name="ai-watch"
    )

    # Whoever waits on a silent match is offered other profiles.
    nudges_task = asyncio.create_task(
        dating_nudges.sweep_forever(database, settings), name="dating-nudges"
    )
    # Every morning, a new profile for whoever has nothing under way.
    morning_task = asyncio.create_task(
        dating_morning.propose_forever(database, settings), name="dating-morning"
    )

    try:
        await stop.wait()
    finally:
        for task in (
            dispatch_task,
            follow_up_task,
            booking_task,
            unlock_task,
            housing_task,
            referral_task,
            menu_task,
            maintenance_task,
            openrouter_task,
            ai_watch_task,
            nudges_task,
            morning_task,
        ):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for consumer in consumers:
            await consumer.stop()
        await broker.close()
        await database.dispose()
        logger.info("worker_stopped")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()