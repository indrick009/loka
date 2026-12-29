"""Relaunch idia Rencontre after a pause, as if it had only been paused.

The maintenance of 27 Nov to 1 Dec 2026 froze members at every step: a
registration waiting for its photo, a yes or no owed on someone, a talk, a
« tu as vu tous les profils » while new people joined. Restarting the worker
only answered whoever wrote next; the matchmaker never looked at what was
already there (product owner, 1 Dec 2026). This puts everything back in place.

    python -m loka.interfaces.cli.dating_resume read         # data, no message
    python -m loka.interfaces.cli.dating_resume plan         # what would be sent
    python -m loka.interfaces.cli.dating_resume send         # send it

``read`` gives the matchmaker what the old engine never stored: what each
profile photo shows, and why each « non » was said (from the journal).
``send`` writes to each member where they stopped. Every sentence is said by
the model in the member's register (``notify(voiced=True)``); only a card and
an amount go out exactly (skill ``kora-ai-decides``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from loka.bounded_contexts.conversation.application.plugs.desk import ConversationDesk
from loka.bounded_contexts.conversation.application.plugs.turn import Steer
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.conversation.infrastructure.composition import (
    domain_turns,
    match_judge,
    photo_judge,
)
from loka.bounded_contexts.conversation.infrastructure.messaging_composition import (
    CONVERSATION_SESSION_REPOSITORY,
)
from loka.bounded_contexts.conversation.infrastructure.persistence.messaging_models import (
    ConversationSessionRow,
)
from loka.bounded_contexts.dating.application.matchmaking import pick, ranked_for
from loka.bounded_contexts.dating.conversation.keys import (
    LIKE_KEY,
    PROPOSED_KEY,
    TALK_KEY,
    UNLOCK_KEY,
)
from loka.bounded_contexts.dating.conversation.ranking import proposing
from loka.bounded_contexts.dating.conversation.spec import DATING
from loka.bounded_contexts.dating.domain.matching import suits
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.infrastructure.models import (
    DatingAnswerRow,
    DatingProfileRow,
)
from loka.bounded_contexts.dating.infrastructure.store import SqlAlchemyDatingStore
from loka.bounded_contexts.dating.presentation import exact, notices
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings, get_settings
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database

JOURNAL = Path("logs/conversations.jsonl")
# Someone who wrote this recently is already followed by the engine.
QUIET = timedelta(hours=20)
MATCH_QUIET = timedelta(days=7)
OWED_LOOK_BACK = timedelta(days=30)
# A « non » is explained by what the member wrote just before it was stored.
REASON_WINDOW = timedelta(minutes=3)
# Words that answer without saying why: never kept as a reason.
_BARE = {
    "non", "no", "nn", "non merci", "pas du tout", "nope", "non non", "ok", "oki",
    "merci", "merci quand même", "une autre", "une autre stp", "suivant", "next",
}
CARD_DELAY_SECONDS = 3


@dataclass(slots=True)
class Step:
    """What one member gets: voiced lines, then maybe an exact text or a card."""

    user_id: uuid.UUID
    phone: str
    where: str
    lines: list[str]
    card: Profile | None = None
    why: str = ""
    exact: str = ""
    member: Profile | None = None
    # The question the member's next message answers. Without it a « non » to
    # « Duclair attend ta réponse » was read in a fresh thread and Duclair was
    # proposed again (bench of 16 Dec 2026, 03:31 Douala).
    steer: Steer | None = None

    def steered(self) -> Steer | None:
        return self.steer or (proposing(self.card) if self.card is not None else None)


# --- read: what the old engine never stored ---------------------------------


async def read(settings: Settings, database: Database) -> None:
    photos = photo_judge(settings)
    read_now = 0
    async with unit_of_work(database) as uow:
        store = SqlAlchemyDatingStore(uow.session)
        for member in await store.members():
            if "teint" in member.traits or not member.photo_key or photos is None:
                continue
            verdict = await photos.check(
                member.photo_key, sex=member.sex or None, language="fr", said=None
            )
            seen = verdict.reading.traits() if verdict.reading else {}
            if seen:
                await store.update_attributes(
                    member.user_id, {**member.traits, **seen}, member.wishes
                )
                read_now += 1
                print(f"photo  {member.first_name}: {seen}")
        await uow.commit()
    print(f"photos read: {read_now}")
    print(f"reasons found: {await _reasons(database)}")


async def _reasons(database: Database) -> int:
    said: dict[str, list[tuple[datetime, str]]] = {}
    for line in JOURNAL.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("event") == "in" and event.get("text"):
            phone = str(event.get("phone", "")).lstrip("+")
            said.setdefault(phone, []).append(
                (datetime.fromisoformat(event["at"]), str(event["text"]))
            )
    found = 0
    async with unit_of_work(database) as uow:
        phones = await _phones(uow.session)
        rows = (
            await uow.session.execute(
                select(DatingAnswerRow).where(
                    DatingAnswerRow.liked.is_(False), DatingAnswerRow.reason.is_(None)
                )
            )
        ).scalars()
        for row in rows:
            phone = phones.get(row.from_profile, "")
            start, end = row.created_at - REASON_WINDOW, row.created_at + timedelta(seconds=5)
            before = [text for at, text in said.get(phone, []) if start <= at <= end]
            reason = before[-1].strip() if before else ""
            if reason and reason.casefold().strip(" .!") not in _BARE:
                row.reason = reason[:300]
                found += 1
        await uow.commit()
    return found


def _last_told() -> dict[str, datetime]:
    """Per phone (digits), when idia last wrote to it."""
    told: dict[str, datetime] = {}
    for line in JOURNAL.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("event") == "out":
            told[str(event.get("phone", "")).lstrip("+")] = datetime.fromisoformat(event["at"])
    return told


async def _phones(session: Any) -> dict[uuid.UUID, str]:
    """Profile id to the phone of its owner's latest conversation, digits only."""
    rows = await session.execute(
        select(DatingProfileRow.id, ConversationSessionRow.phone_e164)
        .join(ConversationSessionRow, ConversationSessionRow.user_id == DatingProfileRow.user_id)
        .order_by(ConversationSessionRow.updated_at)
    )
    return {pid: str(phone).lstrip("+") for pid, phone in rows}


# --- plan and send: everyone back where they stopped -------------------------


async def plan(settings: Settings, database: Database, now: datetime) -> list[Step]:
    judge = match_judge(settings)
    steps: list[Step] = []
    async with unit_of_work(database) as uow:
        store = SqlAlchemyDatingStore(uow.session)
        wrote = await store.last_wrote()
        # Written to lately (a proposal, a reminder): not one more message today.
        told = _last_told()
        refusals = await store.refusals()
        members = {m.user_id: m for m in await store.members()}
        # A yes given to them and never answered: the closest to a match there is
        # (21 members on 29 Dec 2026). The latest one waits first.
        waits: dict[uuid.UUID, Profile] = {}
        for waiting, silent in await store.unanswered_yeses(
            before=now - timedelta(hours=1), since=now - OWED_LOOK_BACK
        ):
            waits[silent.user_id] = waiting
        latest: dict[uuid.UUID, ConversationSessionRow] = {}
        for row in (
            await uow.session.execute(
                select(ConversationSessionRow).order_by(ConversationSessionRow.updated_at)
            )
        ).scalars():
            if row.user_id is not None:
                latest[row.user_id] = row
        for user_id, row in latest.items():
            if now - told.get(row.phone_e164.lstrip("+"), datetime.min.replace(tzinfo=UTC)) < QUIET:
                continue
            step = await _step_of(
                store, judge, refusals, members.get(user_id), row, wrote, now,
                waits.get(user_id),
            )
            if step is not None:
                steps.append(step)
    return steps


async def _step_of(
    store: SqlAlchemyDatingStore,
    judge: Any,
    refusals: dict[uuid.UUID, tuple[int, int]],
    member: Profile | None,
    row: ConversationSessionRow,
    wrote: dict[uuid.UUID, datetime],
    now: datetime,
    waiting: Profile | None = None,
) -> Step | None:
    user_id = row.user_id
    dating = row.flow == FlowName.DATING_PROFILE.value
    if user_id is None or (member is None and not dating):
        return None
    last = wrote.get(user_id)
    if last is not None and now - last < QUIET:
        return None
    context = dict(row.context_json or {})
    question = context.get("next_question")
    phone = row.phone_e164
    if member is None:
        # A registration that stopped: taken up at the field it waited for.
        name = DATING.field_of(question if isinstance(question, str) else None)
        field = next((f for f in DATING.form(FlowName.DATING_PROFILE) if f.name == name), None)
        if field is None:
            return None
        line = f"On reprend ton profil Rencontre là où on s'était arrêtés. {field.ask('fr')}"
        return Step(user_id, phone, f"inscription: {name}", [line])
    raw = context.get(PROPOSED_KEY)
    owed = dating and question in (LIKE_KEY, UNLOCK_KEY) and isinstance(raw, str)
    proposed = await store.profile(uuid.UUID(raw)) if owed and isinstance(raw, str) else None
    if proposed is not None and question == UNLOCK_KEY:
        # A match waiting for its unlock: the amount goes out exactly.
        # Owner, 29 Dec 2026: the other person's enthusiasm, then « on finalise ? ».
        line = (
            f"{proposed.first_name} t'a dit oui et a hâte de te rencontrer 💛 "
            "On finalise ?"
        )
        return Step(
            user_id, phone, f"déblocage: {proposed.first_name}", [line],
            exact=exact.match(proposed, "fr"), member=member, steer=_back_to(context),
        )
    if await store.in_relation(user_id) or await store.matched_since(
        member.profile_id, now - MATCH_QUIET
    ):
        return None
    if member.paused:
        return None
    talk = await store.open_talk_of(member.profile_id)
    if talk is not None:
        other = await store.profile(talk.other(member.profile_id).profile_id)
        if other is None:
            return None
        line = (
            f"Ta discussion avec {other.first_name} est toujours ouverte : écris-lui ici "
            "quand tu veux, je lui transmets."
        )
        return Step(user_id, phone, f"discussion: {other.first_name}", [line], member=member)
    if proposed is not None and question == LIKE_KEY and suits(member, proposed):
        return Step(
            user_id, phone, f"oui/non dû: {proposed.first_name}",
            [notices.still_awaits(proposed)], member=member, steer=_back_to(context),
        )
    if dating and question == TALK_KEY:
        return None
    if (
        waiting is not None
        and suits(member, waiting)
        and not await store.in_relation(waiting.user_id)
    ):
        said = f"{notices.someone_waits()} {notices.proposal(waiting, 'fr')}"
        return Step(
            user_id, phone, f"oui en attente: {waiting.first_name}", [said],
            card=waiting, member=member,
        )
    ranked = await ranked_for(store, member, now=now)
    if not ranked:
        if not (dating and question == LIKE_KEY):
            return None
        # The person shown no longer fits and nobody else does: that question is
        # closed, or the « oui » to « on continue ? » is taken for a yes to them.
        return Step(
            user_id, phone, "on continue",
            ["Bonjour ! Je suis là si tu veux qu'on continue tes rencontres : on continue ?"],
            member=member,
            steer=Steer(FlowName.DATING_PROFILE, FlowStep.PUBLISHED, None),
        )
    other, _, why = await pick(store, judge, member, ranked, refusals)
    said = f"{notices.morning_hello()} {notices.proposal(other, 'fr')}"
    return Step(
        user_id, phone, "nouvelle proposition", [said], card=other, why=why, member=member
    )


async def send(settings: Settings, database: Database, steps: list[Step], now: datetime) -> int:
    sent = 0
    async with unit_of_work(database) as uow:
        desk = ConversationDesk(uow, uow.repository(CONVERSATION_SESSION_REPOSITORY))
        writer = domain_turns(uow, settings)["dating"].writer
        for step in steps:
            if step.member is not None:
                # Written by the agent from the member's situation (step 6).
                await writer.tell(
                    desk, step.member, " ".join(step.lines), now=now, card=step.card,
                    steer=step.steered(),
                )
            else:
                for line in step.lines:
                    await desk.notify(step.user_id, line, now=now)
            if step.exact:
                await desk.notify(
                    step.user_id, step.exact, now=now, delay_seconds=CARD_DELAY_SECONDS,
                    voiced=False,
                )
            journal(
                "dating_resume", step.phone, where=step.where,
                other=step.card.first_name if step.card else None,
            )
            sent += 1
        await uow.commit()
    return sent


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("read", "plan", "send"))
    args = parser.parse_args()
    settings = get_settings()
    database = Database(settings.database, application_name="dating-resume")
    await database.connect()
    now = datetime.now(UTC)
    if args.action == "read":
        await read(settings, database)
        return
    steps = await plan(settings, database, now)
    for step in steps:
        card = (
            f" → {step.card.first_name}, {step.card.age} ({step.why[:90]})" if step.card else ""
        )
        print(f"{step.phone} | {step.where} | {' / '.join(step.lines)}{card}")
    print(f"{len(steps)} members")
    if args.action == "send":
        print(f"sent: {await send(settings, database, steps, now)}")


if __name__ == "__main__":
    asyncio.run(main())


def _back_to(context: dict[str, Any]) -> Steer:
    """The thread put back on the question it waited on, with what it knew."""
    question = context.get("next_question")
    kept = {k: v for k, v in context.items() if k != "next_question" and k != "_memory"}
    return Steer(
        flow=FlowName.DATING_PROFILE,
        step=FlowStep.COLLECT_CHOICE,
        question_key=question if isinstance(question, str) else None,
        context=kept,
    )
