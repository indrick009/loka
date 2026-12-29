"""Before a message is read: what goes to the team, and what comes from it.

Run by the analysis worker after the privacy desk, before any model:

- **From the admin.** A number of ``WHATSAPP__ALERT_PHONES`` answers a held
  conversation by hand (decision of 28 Dec 2026), from WhatsApp:

  - « prends 6XXXXXXXX »: the member's thread is held for a person, idia stops
    answering it, and a new incident number comes back;
  - « I-7F3A2C texte »: the text goes to the member as written; until the
    end, every message of the member is forwarded to the team;
  - « I-7F3A2C fin »: idia has the thread back. Nothing is sent: the next
    message of the member is read with the whole thread, the person's words
    included;
  - « I-7F3A2C note … »: an instruction for whoever fixes the conversation
    (``holds list``).
- **To the team.** A request close to what idia does but not offered yet
  (``services/unsupported``) is not answered by a model: the user reads that
  idia checks with the team, the conversation waits, the admin is alerted
  with the incident number (``stuck_guard``, through the outbound worker).

A desk that fails lets the message through: never a silence because of it.
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import text

from loka.bounded_contexts.conversation.application.services.privacy import fold
from loka.bounded_contexts.conversation.application.services.unsupported import (
    unsupported_topic,
)
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    ConversationSession,
    FlowStep,
)
from loka.bounded_contexts.conversation.domain.events.message_events import (
    WhatsAppMessageSendRequested,
)
from loka.bounded_contexts.conversation.infrastructure.adapters.redis_holds import (
    Hold,
    RedisConversationHolds,
)
from loka.bounded_contexts.conversation.infrastructure.persistence.conversation_session_repository import (  # noqa: E501
    SqlAlchemyConversationSessionRepository,
)
from loka.bounded_contexts.conversation.infrastructure.persistence.inbound_message_repository import (  # noqa: E501
    SqlAlchemyInboundMessageRepository,
)
from loka.interfaces.worker import signups
from loka.interfaces.worker.stuck_guard import ESCALATE, MANUAL
from loka.shared.application.unit_of_work import UnitOfWork
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

_NOTE = re.compile(r"^\s*(I-[0-9A-F]{6})\b[\s:,-]*(.*)$", re.IGNORECASE | re.DOTALL)
_TAKE = re.compile(r"^\s*(prends|prendre|manuel)\s+(\+?[\d\s]{9,16})\s*$", re.IGNORECASE)
_END_WORDS = {"fin", "stop", "termine", "fini", "ia", "idia", "rends"}
_NOTE_WORD = re.compile(r"^note\b[\s:,-]*", re.IGNORECASE)
# An admin asking for the numbers: answered here, never handed to the team —
# handed over, « combien d'utilisateurs ? » held the admin's own conversation
# (22 Nov 2026, 18:41 UTC).
_FIGURES_ASKED = re.compile(
    r"\b(stats?|statistiques?|chiffres?)\b"
    r"|\b(combien|nombre)\b.*\b(utilisateurs?|inscrits?|users?|clients?|membres?)\b"
)


# A conversation that goes round and round without getting anywhere burns the
# model's credit (decision of 25 Nov 2026): past this many messages in an
# hour, it is handed to a person, once, and waits.
LONG_CHAT_MESSAGES = 30
_LONG_CHAT_KEY = "chat:hour:{phone}"


def _digits(phone: str) -> str:
    return "".join(c for c in phone if c.isdigit())


class TeamDesk:
    def __init__(self, database: Database, redis: Redis, settings: Settings) -> None:
        self._database = database
        self._redis = redis
        self._holds = RedisConversationHolds(redis)
        self._admins = {
            _digits(p) for p in settings.whatsapp.alert_phones.split(",") if p.strip()
        }

    async def note(self, message_id: uuid.UUID, session_id: uuid.UUID) -> bool:
        """An admin's instruction; read even when the admin's own thread is held."""
        return await self._safely(message_id, session_id, notes=True)

    async def escalate(self, message_id: uuid.UUID, session_id: uuid.UUID) -> bool:
        """A request idia does not offer yet, handed to a person."""
        return await self._safely(message_id, session_id, notes=False)

    async def _safely(self, message_id: uuid.UUID, session_id: uuid.UUID, *, notes: bool) -> bool:
        try:
            return await self._handle(message_id, session_id, notes=notes)
        except Exception as exc:  # see the module docstring
            _logger.warning("team_desk_failed", error=type(exc).__name__)
            return False

    async def _handle(self, message_id: uuid.UUID, session_id: uuid.UUID, *, notes: bool) -> bool:
        now = datetime.now(UTC)
        async with unit_of_work(self._database) as uow:
            inbound = SqlAlchemyInboundMessageRepository(uow.session)
            message = await inbound.get_by_id(message_id)
            session = await SqlAlchemyConversationSessionRepository(uow.session).get_by_id(
                session_id
            )
            if message is None or session is None:
                return False
            text = (message.text or "").strip()
            phone = session.phone.e164
            admin = notes and _digits(phone) in self._admins
            if admin and _FIGURES_ASKED.search(fold(text)):
                answer = await signups.figures(uow.session)
                self._say(uow, session, answer, now, intent=None)
                await inbound.mark_processed(message_id)
                await uow.commit()
                journal("team", phone, figures=True)
                return True
            take = _TAKE.match(text) if admin else None
            if take is not None:
                answer = await self._take(uow, _digits(take.group(2)), now)
                self._say(uow, session, answer, now, intent=None)
                await inbound.mark_processed(message_id)
                await uow.commit()
                journal("team", phone, take=True)
                return True
            note = _NOTE.match(text) if admin else None
            if notes and note is None:
                return False
            if note is not None:
                answer = await self._command(
                    uow, note.group(1).upper(), note.group(2).strip(), now
                )
            else:
                topic = unsupported_topic(text) if text else None
                # Answering yes or no to what was shown is progress, not a
                # conversation going nowhere: Yvan and ••5693, going through
                # the profiles, were put on hold (journal of 28 Dec 2026).
                if topic is None and not admin and session.step != FlowStep.COLLECT_CHOICE:
                    topic = await self._too_long(phone)
                if topic is None:
                    return False
                answer = f"{topic} — « {text} »"
            self._say(uow, session, answer, now, intent=None if note is not None else ESCALATE)
            await inbound.mark_processed(message_id)
            await uow.commit()
            journal("team", phone, note=note is not None, text=answer)
            return True

    @staticmethod
    def _say(
        uow: UnitOfWork,
        session: ConversationSession,
        text: str,
        now: datetime,
        *,
        intent: str | None,
    ) -> None:
        if not text:
            return
        uow.events.stage(
            [
                WhatsAppMessageSendRequested(
                    aggregate_type="ConversationSession",
                    aggregate_id=session.id,
                    aggregate_version=session.revision,
                    occurred_at=now,
                    actor_id=session.user_id,
                    session_id=session.id,
                    recipient_phone=session.phone.e164,
                    text=text,
                    intent=intent,
                    language=session.language,
                )
            ],
            correlation_id=f"team-{session.id}",
        )

    async def _too_long(self, phone: str) -> str | None:
        """The hour's message count; the topic once it passes the limit."""
        if _digits(phone) in self._admins:
            return None
        key = _LONG_CHAT_KEY.format(phone=_digits(phone))
        count = int(await self._redis.incr(key))
        if count == 1:
            await self._redis.expire(key, 3600)
        if count != LONG_CHAT_MESSAGES + 1:
            return None
        return f"conversation très longue sans aboutir ({LONG_CHAT_MESSAGES} messages en 1 h)"

    async def take(self, uow: SqlAlchemyUnitOfWork, phone: str, now: datetime) -> str:
        """« prends 6XXXXXXXX », from the dashboard."""
        return await self._take(uow, _digits(phone), now)

    async def command(
        self, uow: SqlAlchemyUnitOfWork, incident: str, rest: str, now: datetime
    ) -> str:
        """« I-7F3A2C … », from the dashboard."""
        return await self._command(uow, incident, rest, now)

    async def _command(
        self, uow: SqlAlchemyUnitOfWork, incident: str, rest: str, now: datetime
    ) -> str:
        """« I-7F3A2C … » from the admin: a note, the end, or words for the member."""
        hold = await self._holds.by_incident(incident)
        if hold is None:
            return f"Incident {incident} introuvable ou déjà réglé."
        if not rest:
            return (
                f"{incident} : écris ton message pour {hold.phone}, "
                f"« {incident} fin » pour rendre la main à idia, "
                f"ou « {incident} note … » pour une consigne."
            )
        if fold(rest) in _END_WORDS:
            await self._holds.release(hold.session_id)
            journal("released", hold.phone, signal=hold.signal, said="by hand")
            return (
                f"✅ idia reprend la conversation avec {hold.phone}. Elle lira tout "
                f"l'échange et répondra à son prochain message."
            )
        if _NOTE_WORD.match(rest):
            await self._holds.add_note(hold, _NOTE_WORD.sub("", rest).strip())
            _logger.warning("incident_note_added", incident=incident)
            return f"Consigne notée pour {incident} ✅ ({hold.phone} attend toujours)."
        member = await SqlAlchemyConversationSessionRepository(uow.session).get_by_id(
            uuid.UUID(hold.session_id)
        )
        if member is None:
            return f"Incident {incident} : conversation introuvable."
        self._say(uow, member, rest, now, intent=None)
        journal("manual", hold.phone, incident=incident, text=rest)
        if hold.manual:
            return ""
        await self._holds.take(hold)
        return (
            f"✋ Tu as la main sur {hold.phone} : idia ne lui répond plus, ses "
            f"messages t'arrivent ici. Écris « {incident} fin » pour rendre la main à idia."
        )

    async def _take(self, uow: SqlAlchemyUnitOfWork, digits: str, now: datetime) -> str:
        """« prends 6XXXXXXXX »: the member's latest thread, held for a person."""
        if len(digits) == 9:
            digits = f"237{digits}"
        user_id = await uow.session.scalar(
            text("select id from users where phone_e164 = :p"), {"p": f"+{digits}"}
        )
        if user_id is None:
            return f"Aucun membre au numéro +{digits}."
        member = await SqlAlchemyConversationSessionRepository(uow.session).latest_by_user(
            user_id
        )
        if member is None:
            return f"+{digits} n'a encore aucune conversation."
        held = await self._holds.get(member.id)
        if held is not None:
            await self._holds.take(held)
            return (
                f"{held.incident} : tu as déjà la main sur +{digits}. "
                f"« {held.incident} fin » pour la rendre."
            )
        hold = Hold(
            incident=f"I-{secrets.token_hex(3).upper()}",
            session_id=str(member.id),
            phone=f"+{digits}",
            signal=MANUAL,
            language=member.language or "fr",
            since=now.isoformat(timespec="seconds"),
            withheld="",
            manual=True,
        )
        await self._holds.put(hold)
        journal("incident", hold.phone, incident=hold.incident, signal=MANUAL)
        return (
            f"✋ {hold.incident} : tu as la main sur {hold.phone}, idia ne lui répond plus.\n"
            f"• Lui écrire : {hold.incident} ton message\n"
            f"• Rendre la main à idia : {hold.incident} fin"
        )

    async def forward(self, hold: Hold, message_id: uuid.UUID) -> None:
        """What a held member says, to the team: they answer « I-… texte »."""
        if not self._admins or _digits(hold.phone) in self._admins:
            return
        try:
            async with unit_of_work(self._database) as uow:
                message = await SqlAlchemyInboundMessageRepository(uow.session).get_by_id(
                    message_id
                )
                if message is None:
                    return
                said = (message.text or "").strip() or f"[{str(message.kind).lower()}]"
                now = datetime.now(UTC)
                uow.events.stage(
                    [
                        WhatsAppMessageSendRequested(
                            aggregate_type="ConversationSession",
                            aggregate_id=uuid.UUID(hold.session_id),
                            aggregate_version=0,
                            occurred_at=now,
                            recipient_phone=f"+{admin}",
                            text=f"💬 {hold.incident} · {hold.phone} :\n{said}",
                            intent="COMPLAINT_ALERT",
                            language="fr",
                        )
                        for admin in sorted(self._admins)
                    ],
                    correlation_id=f"team-forward-{message_id}",
                )
                await uow.commit()
        except Exception as exc:  # the member's message stays stored either way
            _logger.warning("team_forward_failed", error=type(exc).__name__)
