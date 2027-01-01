"""Relaunch every member after the maintenance of December 2026 (product owner, 15 Dec).

Everyone but the restaurateurs gets one message that asks for a yes, chosen
by where they stopped:

- a full Rencontre profile: sorry for the wait, then what waits for them
  (a yes or no owed, a match, a talk, a new person — see ``dating_resume``),
  or « on continue ? »;
- a Rencontre profile begun: « on l'avait commencé, tu veux qu'on le termine ? »;
- Rencontre not achieved (no match, no talk) or a profile begun also gets a
  light word on the festive season, by sex: « tu vas trouver l'argent des fêtes
  où ? » to a woman, « tu vas passer les fêtes seul ? » to a man (owner);
- a search cut by the maintenance: sorry, « tu veux qu'on reprenne ? »;
- everyone else (served once, or only the welcome): idia has new features,
  « tu veux que je te les présente ? ». Their yes is answered by the idia
  agent from the thread.

What is said is decided here; how it is said is the model's, in the member's
register (``notify(voiced=True)``, skill ``kora-ai-decides``). A member held
for the team, or written to lately, is left alone.

    python -m loka.interfaces.cli.relaunch plan                     # what would be sent
    python -m loka.interfaces.cli.relaunch send --gap 30            # one every 30 s
    python -m loka.interfaces.cli.relaunch send --only +2376…       # these numbers only
    python -m loka.interfaces.cli.relaunch plan --special words.json

``--special``: a JSON file kept outside the repository, {"+2376…": "what to
say"}, for members who asked for something particular (a flyer before Design
opened, a parcel idia does not send…). Their hold for the team is released:
this message is the answer.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import text

from loka.bounded_contexts.conversation.application.plugs.desk import ConversationDesk
from loka.bounded_contexts.conversation.infrastructure.adapters.redis_holds import (
    RedisConversationHolds,
)
from loka.bounded_contexts.conversation.infrastructure.composition import domain_turns
from loka.bounded_contexts.conversation.infrastructure.messaging_composition import (
    CONVERSATION_SESSION_REPOSITORY,
)
from loka.bounded_contexts.dating.infrastructure.store import SqlAlchemyDatingStore
from loka.bounded_contexts.payment.domain.value_objects.mobile_operator import operator_of
from loka.bounded_contexts.payment.infrastructure.operator_switch import RedisOperatorSwitch
from loka.interfaces.cli import dating_resume
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings, get_settings
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database

TEST_PHONES = frozenset({"+237692617975", "+237658528664"})
# No more excuse for a maintenance: the campaign of 29 Dec 2026 is a hello.
HELLO = "Bonjour 👋"
# Closest to a result first: a WhatsApp Web campaign takes over an hour.
_ORDER = (
    "rencontre: déblocage", "rencontre: oui en attente", "rencontre: oui/non dû",
    "rencontre: discussion", "profil commencé", "rencontre: nouvelle proposition",
    "tâche interrompue", "rencontre: on continue", "particulier", "nouveautés",
)
_HELD_BACK = "non envoyé"
_FESTIVE = {
    "FEMME": "Et entre nous, tu vas trouver l'argent des fêtes où ? 😄",
    "HOMME": "Et entre nous, tu vas vraiment passer les fêtes seul ? 😄",
}
_FESTIVE_ANY = "Et entre nous, tu comptes passer les fêtes seul ou seule ? 😄"
# Rencontre still waiting on someone: the joke is for them, not for a match or a talk.
_NOT_ACHIEVED = ("nouvelle proposition", "oui/non dû")
_TASKS = {
    "FOOD_SEARCH": "ta recherche de repas",
    "PROPERTY_SEARCH": "ta recherche de logement",
    "FOUND_CLAIM": "ta recherche de document",
    "BOOKING_TRIP": "ton billet de bus",
}
_TALKING = timedelta(hours=12)
_SWITCH = RedisOperatorSwitch(get_settings().redis_url)
_REDIS = Redis.from_url(get_settings().redis_url, decode_responses=True)
_MEMBERS = text(
    """
    with s as (
      select distinct on (cs.user_id) cs.id, cs.user_id, cs.phone_e164, cs.flow, cs.step,
        cs.context_json
      from conversation_sessions cs where cs.user_id is not null
      order by cs.user_id, cs.updated_at desc),
    inb as (select sender_phone, count(*) n, max(received_at) last_at
             from inbound_messages group by sender_phone)
    select s.id, s.user_id, s.phone_e164, s.flow, s.step, coalesce(inb.n, 0),
      inb.last_at,
      exists(select 1 from food_restaurants r where r.owner_user_id = s.user_id),
      exists(select 1 from dating_profiles d where d.user_id = s.user_id
             and d.status = 'ACTIVE'),
      coalesce((select d.sex from dating_profiles d where d.user_id = s.user_id limit 1),
               s.context_json ->> 'sex', '')
    from s left join inb on inb.sender_phone = s.phone_e164
    """
)


@dataclass(frozen=True, slots=True)
class Relaunch:
    user_id: uuid.UUID
    phone: str
    segment: str
    said: str
    step: dating_resume.Step | None = None


async def plan(
    settings: Settings,
    database: Database,
    now: datetime,
    only: frozenset[str],
    special: dict[str, str] | None = None,
) -> list[Relaunch]:
    special = special or {}
    steps = {s.user_id: s for s in await dating_resume.plan(settings, database, now)}
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    out: list[Relaunch] = []
    async with unit_of_work(database) as uow:
        rows = (await uow.session.execute(_MEMBERS)).all()
        quiet = {
            row[1]
            for row in rows
            if not await SqlAlchemyDatingStore(uow.session).open_to_profiles(row[1])
        }
    try:
        for session_id, user_id, phone, flow, step, inbound, last_at, restaurant, profiled, sex in (
            rows
        ):
            if restaurant or (phone in TEST_PHONES and phone not in only):
                continue
            if not only and last_at is not None and now - last_at < _TALKING:
                continue  # already in a conversation: no relaunch on top of it
            if only and phone not in only:
                continue
            if phone in special:
                out.append(Relaunch(user_id, phone, "particulier", special[phone]))
                continue
            if await redis.exists(f"hold:{session_id}"):
                continue
            item = _one(user_id, phone, flow, step, inbound, profiled, steps.get(user_id))
            if item.segment.startswith("rencontre: déblocage") and await _cannot_pay(phone):
                item = replace(item, segment=f"{item.segment} ({_HELD_BACK} : opérateur coupé)")
            elif item.segment.startswith("rencontre:") and user_id in quiet:
                # Two profiles left unanswered: he asks for the next one himself
                # (owner, 29 Dec 2026). News and greetings still go.
                item = replace(
                    item, segment=f"{item.segment} ({_HELD_BACK} : 2 profils sans réponse)"
                )
            out.append(_festive(item, sex))
    finally:
        await redis.aclose()
    return sorted(out, key=_rank)


def _rank(item: Relaunch) -> int:
    return next(
        (i for i, head in enumerate(_ORDER) if item.segment.startswith(head)), len(_ORDER)
    )


async def _cannot_pay(phone: str) -> bool:
    """A match is not asked to pay on an operator Fapshi refuses today."""
    operator = operator_of(phone)
    return operator is not None and await _SWITCH.is_down(operator)


def _one(
    user_id: uuid.UUID,
    phone: str,
    flow: str,
    step: str,
    inbound: int,
    profiled: bool,
    resume: dating_resume.Step | None,
) -> Relaunch:
    if profiled:
        if resume is not None and resume.member is not None:
            said = " ".join(resume.lines)
            return Relaunch(user_id, phone, "rencontre: " + resume.where, said, resume)
        said = f"{HELLO} Je suis là si tu veux qu'on continue tes rencontres : on continue ?"
        return Relaunch(user_id, phone, "rencontre: on continue", said)
    if flow == "DATING_PROFILE":
        said = (
            "Bonjour ! On avait commencé ton profil Rencontre ensemble et il ne manque "
            "plus grand-chose. Tu veux qu'on le termine ?"
        )
        return Relaunch(user_id, phone, "profil commencé", said)
    task = _TASKS.get(flow)
    if task is not None and step not in ("START", "PUBLISHED") and inbound > 2:
        return Relaunch(
            user_id, phone, "tâche interrompue", f"{HELLO} Tu veux qu'on reprenne {task} ?"
        )
    # Only what idia can deliver today: no bus (no agency yet), no places.
    said = (
        f"{HELLO} Je peux t'aider à trouver un logement, un repas du jour près de chez toi, "
        "une rencontre sérieuse, un document perdu, ou te faire un design ou un site web. "
        "Par quoi on commence ?"
    )
    return Relaunch(user_id, phone, "nouveautés", said)


async def _release(settings: Settings, user_id: uuid.UUID, database: Database) -> None:
    """This message answers what the member was held for."""
    async with unit_of_work(database) as uow:
        sessions = (
            await uow.session.execute(
                text("select id from conversation_sessions where user_id = :u"), {"u": user_id}
            )
        ).scalars().all()
    holds = RedisConversationHolds(Redis.from_url(settings.redis_url, decode_responses=True))
    for session_id in sessions:
        await holds.release(session_id)


def _festive(item: Relaunch, sex: str) -> Relaunch:
    """The festive joke, for Rencontre not achieved and profiles begun."""
    joke = _FESTIVE.get(sex, _FESTIVE_ANY)
    if item.segment in ("profil commencé", "rencontre: on continue") or any(
        item.segment.startswith(f"rencontre: {kind}") for kind in _NOT_ACHIEVED
    ):
        return replace(item, said=f"{item.said} {joke}")
    return item


async def send(
    settings: Settings, database: Database, relaunches: list[Relaunch], gap: float
) -> int:
    sent = 0
    for item in relaunches:
        if _HELD_BACK in item.segment:
            continue
        now = datetime.now(UTC)
        async with unit_of_work(database) as uow:
            desk = ConversationDesk(uow, uow.repository(CONVERSATION_SESSION_REPOSITORY))
            step = item.step
            if step is not None and step.member is not None:
                writer = domain_turns(uow, settings)["dating"].writer
                await writer.tell(
                    desk, step.member, item.said, now=now, card=step.card,
                    steer=step.steered(), push="relaunch",
                )
                if step.exact:
                    await desk.notify(
                        item.user_id, step.exact, now=now,
                        delay_seconds=dating_resume.CARD_DELAY_SECONDS, voiced=False,
                    )
            else:
                await desk.notify(item.user_id, item.said, now=now, push="relaunch")
            await uow.commit()
        if item.segment == "particulier":
            await _release(settings, item.user_id, database)
        journal("relaunch", item.phone, segment=item.segment)
        sent += 1
        # WhatsApp Web: a burst of messages from one number gets it flagged.
        await asyncio.sleep(gap)
    return sent


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "send"))
    parser.add_argument("--gap", type=float, default=30.0, help="seconds between members")
    parser.add_argument("--only", nargs="*", default=[], help="these numbers only (+237…)")
    parser.add_argument("--special", help="JSON {phone: what to say}, outside the repo")
    args = parser.parse_args()
    settings = get_settings()
    database = Database(settings.database, application_name="relaunch")
    await database.connect()
    special: dict[str, str] = {}
    if args.special:
        with open(args.special, encoding="utf-8") as handle:
            special = json.load(handle)
    relaunches = await plan(
        settings, database, datetime.now(UTC), frozenset(args.only), special
    )
    for item in relaunches:
        print(f"{item.phone} | {item.segment} | {item.said}")
    print(f"{len(relaunches)} members")
    if args.action == "send":
        print(f"sent: {await send(settings, database, relaunches, args.gap)}")


if __name__ == "__main__":
    asyncio.run(main())
