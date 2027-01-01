"""What a Dating turn does: build the profile, propose, record a yes or a no.

Two yeses open a talk (see ``talk``): questions relayed by idia, then each
confirms. Only then is it a match, and the contact can be unlocked.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime

from loka.bounded_contexts.conversation.application.plugs.forms import ask_field, say, stored
from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, PlugTurn
from loka.bounded_contexts.conversation.application.services.privacy import fold
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
    TurnOutcome,
)
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    ConversationSession,
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.dating.application.matchmaking import Matchmaking, pick, ranked_for
from loka.bounded_contexts.dating.conversation.answers import NEXT, read_answer
from loka.bounded_contexts.dating.conversation.cards import send_card
from loka.bounded_contexts.dating.conversation.conductor import DatingConductor
from loka.bounded_contexts.dating.conversation.keys import (
    BACK_KEY,
    LIKE_KEY,
    MATCH_KEY,
    PLUS_KEY,
    PROPOSED_AT,
    PROPOSED_KEY,
    REASON_KEY,
    RELAY_KEY,
    TALK_ID,
    TALK_KEY,
    TRAIT_KEY,
    UNLOCK_KEY,
)
from loka.bounded_contexts.dating.conversation.notice_writer import NoticeWriter
from loka.bounded_contexts.dating.conversation.shown import remember_shown, shown_before
from loka.bounded_contexts.dating.conversation.spec import DATING, country_of
from loka.bounded_contexts.dating.conversation.talk import DatingTalk, ThreadOf
from loka.bounded_contexts.dating.domain.dating_agent import DatingAgent
from loka.bounded_contexts.dating.domain.faces import FaceReader, same_person
from loka.bounded_contexts.dating.domain.judge import MatchJudge
from loka.bounded_contexts.dating.domain.photo_check import PhotoCheck, PhotoReading
from loka.bounded_contexts.dating.domain.profile import ADULT_AGE, Profile
from loka.bounded_contexts.dating.domain.profile_reader import ProfileReader
from loka.bounded_contexts.dating.domain.store import DatingStore
from loka.bounded_contexts.dating.domain.talk_agent import TalkAgent
from loka.bounded_contexts.dating.domain.talk_reader import TalkReader
from loka.bounded_contexts.dating.presentation import exact, notices, replies
from loka.bounded_contexts.payment.application.unlock_contact import (
    NEEDS_NUMBER,
    OTHER_NUMBER,
    UnlockContact,
    wants_to_pay,
)
from loka.bounded_contexts.payment.domain.contact_unlock import DATING as DATING_PURPOSE
from loka.shared.infrastructure.conversation_log import journal

# A photo that looks this many years away from the age said is looked at.
AGE_GAP = 10


@dataclass(frozen=True, slots=True)
class _Look:
    refused: str = ""
    advice: str = ""
    reading: PhotoReading = field(default_factory=PhotoReading)


# Never taken from a passing remark: the description is asked with its privacy
# promise. Where to look is kept when said, and still asked after the
# description when it was not: « je cherche l'amour dans mon quartier » got
# « c'est noté ! » then the question again at the end (journal of 7 Nov 2026).
ASKED_ONLY = ("description",)
# « ça n'a pas marché », « c'est fini entre nous »: said straight away, no
# question needed.
_DID_NOT_WORK = re.compile(
    r"pas (marche|fonctionne|abouti)|c.?est fini|on a (rompu|arrete)|separe|"
    r"didn.?t work|not working|broke up"
)


PHOTO_KEY = DATING.question_key("photo")
# When the pending proposal went out, and how soon after it an « ok » is
# taken for an answer to the message before rather than a yes to it.
RACE_SECONDS = 20



_PROFILE = re.compile(r"\bprofil\w*\b")
# The name in a proposal: « Voici quelqu'un qui pourrait te plaire : Jordan, 24 ans ».
_PROPOSED_NAME = re.compile(r"te plaire\s*:\s*([^,\n]+),\s*(\d+)\s*ans,[^,\n]*,\s*([^(\n]+)")
# « Supprime mon profil »: idia's model answered « je supprime ton profil »,
# then « oui, c'est supprimé », and nothing was done: the profile was still
# proposed (journal of 25 Nov 2026, 18:05, Al-harazi).
_ERASE = r"(supprim|effac|retir|desactiv|enlev|delete|remove)\w*"
_LEAVE = re.compile(rf"\b{_ERASE}\b.*\bprofil|\bprofil\w*\b.*\b{_ERASE}\b")


MAX_REASON_SKIPS = 2
_SKIP_REASON = re.compile(
    r"^\W*(passer|passe|skip|rien|non|no|aucune?|je sais pas|je ne sais pas|ok|okay|oki|"
    r"d accord|rien de special|comme ca)\W*$"
)
_REFUSAL_WORDS = re.compile(
    r"^\W*(non+|no|nan|pas interesse\w*|je ne veux pas|bof)\b[\W]*"
    r"|^\W*((il|elle|ca) ne me (plait|convient|dit rien) pas|pas pour moi)\W*$"
)


def _reason_in(text: str) -> str | None:
    """The reason given with the « non » itself: « Non il est trop âgé »."""
    rest = _REFUSAL_WORDS.sub("", fold(text)).strip(" .,!")
    if len(rest.split()) < 3 or NEXT.search(rest):
        return None
    return " ".join(text.split())


# Asked about the person sought, the member speaks of someone else: what he
# says there never rewrites who he is. « entre 25 ans et 35 ans » made Patrick,
# 29, become 25; « 27-33 ans … je veux un homme » made Patricia, a woman of 23,
# a man of 33 (journal of 28 Dec 2026, 10:09 and 10:37).
_SOUGHT_FIELDS = frozenset({"ages", "looking"})
_OWN_FIELDS = ("age", "sex", "first_name")
# No word boundary after the digits: « A partir de 19ans jusqu'à 30ans » was
# missed, and the age sought was asked three times (journal of 29 Dec 2026, 14:16).
_AN_AGE = re.compile(r"(?<!\d)(1[89]|[2-9]\d)(?!\d)")


def _sought_only(turn: PlugTurn, known: dict[str, object]) -> dict[str, object]:
    """Who the member is changes only when he is asked it: « je voudrais une
    demoiselle … 23 ans maximum » in his description made Leo, a man of 26, a
    woman of 23 shown men (journal of 28 Dec 2026, 20:41)."""
    kept = dict(known)
    for name in _OWN_FIELDS:
        before = turn.session.context.get(name)
        if before is not None and name in turn.facts and turn.open_field != name:
            kept[name] = before
    if turn.open_field == "ages" and "ages" not in turn.facts:
        ages = sorted({int(n) for n in _AN_AGE.findall(turn.text or "")})
        if ages:
            kept["ages"] = {"min": ages[0], "max": ages[-1] if len(ages) > 1 else None}
    return kept


class DatingTurns:
    def __init__(
        self,
        store: DatingStore,
        *,
        unlock: UnlockContact | None = None,
        judge: MatchJudge | None = None,
        photos: PhotoCheck | None = None,
        reader: TalkReader | None = None,
        thread_of: ThreadOf | None = None,
        profiles: ProfileReader | None = None,
        faces: FaceReader | None = None,
        talk_agent: TalkAgent | None = None,
        talk_agent_phones: frozenset[str] | None = None,
        agent: DatingAgent | None = None,
        agent_phones: frozenset[str] | None = None,
    ) -> None:
        self._store = store
        self._faces = faces
        self._unlock = unlock
        self._judge = judge
        self._photos = photos
        self._profiles = profiles
        # The rules, said as results (architecture v2): the turns below only
        # say them until the agent takes over (see ``dating/application``).
        self._matchmaking = Matchmaking(store, judge=judge, profiles=profiles)
        self._talk = DatingTalk(
            store,
            unlock=unlock,
            reader=reader,
            thread_of=thread_of,
            photos=photos,
            agent=talk_agent,
            agent_phones=talk_agent_phones,
        )
        # The model conducts the member's thread (decision of 27 Nov 2026); the
        # same tools answer by rules when it cannot be asked (architecture v2).
        self._conductor = DatingConductor(self, agent, agent_phones)
        # What idia tells a member on its own, written by the same agent.
        self._writer = NoticeWriter(self, agent, thread_of)

    @property
    def matchmaking(self) -> Matchmaking:
        return self._matchmaking

    @property
    def writer(self) -> NoticeWriter:
        return self._writer

    async def leads(self, session: ConversationSession, text: str) -> str | None:
        """The intent to apply without a reading model, when the matchmaker
        agent leads the member's thread: one model call per message instead
        of a reading, the agent and a rewrite (architecture v2, 2 Dec 2026).
        ``None`` for anything else: registration, a talk, a question asked by
        the rules, a photo."""
        conducting = self._conductor is not None and self._conductor.conducts(
            session.phone.e164
        )
        question = session.context.get("next_question")
        if (
            not conducting
            or not text.strip()
            or session.flow is not FlowName.DATING_PROFILE
            or session.user_id is None
            or question not in (None, LIKE_KEY, BACK_KEY, REASON_KEY, TRAIT_KEY)
            or session.context.get(TALK_ID)
        ):
            return None
        member = await self._store.profile_of(session.user_id)
        if member is None or not member.photo_key or await self._store.in_relation(session.user_id):
            return None
        return "DATING_PROFILE"

    async def apply(self, turn: PlugTurn, desk: PlugDesk) -> TurnOutcome:
        user, lang = turn.session.user_id, turn.language
        if user is None or await self._store.refused_minor(user):
            return await self._close(turn, desk, exact.minor(lang), voiced=False)
        if await self._store.blocked(user):
            return await self._close(turn, desk, replies.blocked(lang))
        if _LEAVE.search(fold(turn.text or "")) and not fold(turn.text or "").startswith(
            "comment"
        ):
            return await self._withdraw(turn, desk, user)
        if await self._store.in_relation(user):
            return await self._relation(turn, desk, user)
        member = await self._store.profile_of(user)
        if member is None:
            return await self._register(turn, desk, user)
        question = turn.session.context.get("next_question")
        unlocking = turn.session.context.get(MATCH_KEY)
        if (
            unlocking
            and unlocking == turn.session.context.get(PROPOSED_KEY)
            and not turn.fresh
            and question is None
            and wants_to_pay(turn.text)
        ):
            # The request is out: another number, or PAYER again. Only while
            # this match is still the last person shown.
            return await self._pay(turn, desk, member, uuid.UUID(str(unlocking)))
        if (
            question == TRAIT_KEY
            and not turn.fresh
            and not self._conductor.led_by_model(turn.session.phone.e164)
        ):
            # By rules only without the model: « rencontre » was recorded as a
            # height (check of 2 Dec 2026); the model tells an answer apart.
            answered = await self._conductor.answer_trait(turn, desk, member)
            if answered is not None:
                return answered
        photo = turn.facts.get("photo")
        if not member.photo_key and not turn.session.context.get(TALK_ID):
            # No valid photo, no activation: the photo comes first.
            return await self._photo_first(turn, desk, member, photo)
        if isinstance(photo, str) and photo and question in (None, BACK_KEY):
            # A photo once the profile exists replaces the profile's: Jerry was
            # told he could, then nothing happened (journal of 24 Nov, 11:32).
            look = await self._look(photo, turn, member.sex)
            if look.refused:
                return await self._close(turn, desk, look.refused, voiced=False)
            await self._keep_photo(member, photo, look)
            updated = replies.photo_updated(turn.language)
            return await self._close(turn, desk, f"{updated} {look.advice}".strip())
        in_thread = question in (None, BACK_KEY, LIKE_KEY, REASON_KEY, TRAIT_KEY) or turn.fresh
        if in_thread:
            # The model leads the member's thread; by rules when it cannot be
            # asked (see ``DatingConductor``) — never the old machine's words.
            return await self._conductor.conduct(turn, desk, member)
        talk_id = turn.session.context.get(TALK_ID)
        in_talk = not turn.fresh and question in (TALK_KEY, PLUS_KEY, RELAY_KEY) and talk_id
        if in_talk and isinstance(photo, str) and photo and _PROFILE.search(fold(turn.text or "")):
            # « Je veux changer ma photo » mid-talk: the photo captioned
            # « profil » is hers, not one for the other (journal of 25 Nov
            # 2026, 12:48). The talk goes on.
            look = await self._look(photo, turn, member.sex)
            if not look.refused:
                await self._keep_photo(member, photo, look)
            updated = f"{replies.photo_updated(turn.language)} {look.advice}".strip()
            return say(
                look.refused or updated,
                question=str(question),
                step=FlowStep.COLLECT_CHOICE,
                voiced=not look.refused,
            )
        if in_talk:
            return await self._talk.apply(
                turn,
                desk,
                member,
                uuid.UUID(str(talk_id)),
                propose=lambda prefix: self._propose(turn, desk, member, prefix=prefix),
            )
        matched = turn.session.context.get(MATCH_KEY)
        if not turn.fresh and turn.session.context.get("next_question") == UNLOCK_KEY and matched:
            return await self._pay(turn, desk, member, uuid.UUID(str(matched)))
        return await self._propose(turn, desk, member, prefix="")

    async def leave(self, desk: PlugDesk, member: Profile, *, now: datetime) -> None:
        """Delete a profile, and say so to whoever was talking with them.

        Arturo was never told Serena had left: he confirmed, then was guided to
        a payment for nobody (30 Dec 2026)."""
        talk = await self._store.open_talk_of(member.profile_id)
        partner = (
            await self._store.profile(talk.other(member.profile_id).profile_id) if talk else None
        )
        await self.matchmaking.withdraw(member)
        if partner is not None:
            await self.writer.tell(
                desk, partner, notices.no_follow_up(member, more=False), now=now,
                names=(member.first_name,),
            )

    async def _withdraw(self, turn: PlugTurn, desk: PlugDesk, user: uuid.UUID) -> TurnOutcome:
        member = await self._store.named(user)
        if member is None:
            # Asked again once erased: « C'est fait ✅ » went out three times
            # to someone who had no profile left (replay of 2 Dec 2026).
            return await self._close(turn, desk, replies.nothing_to_withdraw(turn.language))
        await self.leave(desk, member, now=turn.now)
        return await self._close(turn, desk, replies.withdrawn(turn.language))

    async def _read(self, member: Profile) -> Profile:
        return await self._matchmaking.read(member)

    async def _learn_reason(self, member: Profile, other: Profile, reason: str) -> Profile:
        return await self._matchmaking.learn_reason(member, other, reason)

    async def _read_face(self, member: Profile) -> Profile:
        """The face of the photo as a vector (see ``faces``); unchanged without."""
        if self._faces is None or not member.photo_key:
            return member
        face = await self._faces.vector(member.photo_key)
        if face is None:
            return member
        await self._store.update_face(member.user_id, face)
        return replace(member, face=face)

    async def _photo_first(
        self, turn: PlugTurn, desk: PlugDesk, member: Profile, photo: object
    ) -> TurnOutcome:
        """A profile whose photo was refused or removed: activated by a valid one."""
        lang = turn.language
        if not isinstance(photo, str) or not photo:
            await desk.settle(
                turn, step=FlowStep.COLLECT_FIELD, question_key=PHOTO_KEY, context={}
            )
            return say(exact.photo_needed(lang), question=PHOTO_KEY, voiced=False)
        look = await self._look(photo, turn, member.sex)
        if look.refused:
            await desk.settle(
                turn, step=FlowStep.COLLECT_FIELD, question_key=PHOTO_KEY, context={}
            )
            return say(look.refused, question=PHOTO_KEY, voiced=False)
        member = await self._keep_photo(member, photo, look)
        prefix = f"{replies.photo_updated(lang)} {look.advice}".strip()
        return await self._propose(turn, desk, member, prefix=prefix)

    async def _relation(self, turn: PlugTurn, desk: PlugDesk, user: uuid.UUID) -> TurnOutcome:
        """Contacts exchanged: proposed to nobody until the member says it did not work.

        Each one says it for themself: the other stays in the relation until they
        write too.
        """
        lang = turn.language
        asked = not turn.fresh and turn.session.context.get("next_question") == BACK_KEY
        answer = read_answer(turn) if asked else None
        if answer is False:
            return await self._close(turn, desk, replies.stay_in_relation(lang))
        if answer or _DID_NOT_WORK.search(fold(turn.text or "")):
            await self._store.back_on_market(user)
            member = await self._store.profile_of(user)
            if member is not None:
                return await self._propose(turn, desk, member, prefix=replies.back_on_market(lang))
        await desk.settle(turn, step=FlowStep.COLLECT_CHOICE, question_key=BACK_KEY, context={})
        return say(
            replies.in_relation(lang), question=BACK_KEY, step=FlowStep.COLLECT_CHOICE
        )

    async def _close(
        self,
        turn: PlugTurn,
        desk: PlugDesk,
        text: str,
        context: dict[str, object] | None = None,
        *,
        voiced: bool = True,
    ) -> TurnOutcome:
        """Nothing pending after this answer. Said in the member's voice
        (skill ``kora-ai-decides``); ``voiced=False`` only for exact copy — a
        rule, an amount, a number, or a sentence a model already wrote."""
        await desk.settle(
            turn, step=FlowStep.PUBLISHED, question_key=None, context=context or {}
        )
        return say(text, step=FlowStep.PUBLISHED, voiced=voiced)

    async def _register(self, turn: PlugTurn, desk: PlugDesk, user: uuid.UUID) -> TurnOutcome:
        known, lang = turn.known, turn.language
        known = _sought_only(turn, known)
        unasked = {name for name in ASKED_ONLY if name in turn.facts and turn.open_field != name}
        if unasked:
            # Only answers to their own questions: observed live, « je cherche une
            # femme sérieuse » was kept as the description and « je vis à
            # Yaoundé » as where to look, so the member was never told the
            # description matters most and nobody else reads it.
            known = {name: value for name, value in known.items() if name not in unasked}
            # What was already given stays, and what is added to it completes
            # it. Dropped whole, a member's red flags sent after his description
            # erased the description too, and he was asked for it again
            # (journal of 22 Nov 2026, 21:25 UTC).
            for name in unasked:
                before, added = turn.session.context.get(name), turn.facts.get(name)
                if isinstance(before, str) and before.strip():
                    extra = added.strip() if isinstance(added, str) else ""
                    known[name] = f"{before}\n{extra}" if extra and extra not in before else before
        if known.get("city") and not known.get("country"):
            # Never asked: a Cameroonian city already set it, else the number does.
            known["country"] = country_of(turn.session.phone.e164)
        age = known.get("age")
        if isinstance(age, int) and age < ADULT_AGE:
            # Refused, not hidden: nothing about the person is kept.
            await self._store.refuse_minor(user, now=turn.now)
            return await self._close(turn, desk, exact.minor(lang), voiced=False)
        new_photo = turn.facts.get("photo")
        look = (
            await self._look(new_photo, turn, known.get("sex"))
            if isinstance(new_photo, str)
            else _Look()
        )
        refused = look.refused
        if refused:
            known = {name: value for name, value in known.items() if name != "photo"}
        missing = DATING.missing(turn.flow, known)
        if missing:
            field = missing[0]
            prefix = refused or (
                replies.inappropriate(lang)
                if turn.rejected.get("description") == "inappropriate"
                else ""
            )
            key = DATING.question_key(field.name)
            await desk.settle(
                turn, step=FlowStep.COLLECT_FIELD, question_key=key, context=stored(known)
            )
            return ask_field(turn, DATING, field, prefix=prefix, missing=missing)
        member = Profile.create(
            user_id=user,
            now=turn.now,
            fields={**known, "photo_key": known["photo"]},
        )
        await self._store.add(member)
        member = await self._read(member)
        member = await self._read_face(member)
        member = await self._keep_reading(member, look)
        prefix = f"{replies.ready(lang)} {look.advice}".strip()
        twin = next(
            (
                other
                for other in await self._store.members()
                if member.looks_like(other)
                or (other.user_id != member.user_id and same_person(member.face, other.face))
            ),
            None,
        )
        if twin is not None:
            # Warned now; the team deletes both if they prove to be one person
            # (decision of 26 Nov 2026).
            journal("dating_lookalike", str(user), twin=str(twin.user_id))
            prefix = f"{replies.looks_like_another(lang)}\n\n{prefix}"
        return await self._propose(turn, desk, member, prefix=prefix)

    async def _propose(
        self, turn: PlugTurn, desk: PlugDesk, member: Profile, *, prefix: str
    ) -> TurnOutcome:
        lang = turn.language
        if member.paused:  # they ask again: the pause is over
            member = await self._matchmaking.pause(member, False)
        partner = await self._talk.waiting(member)
        if partner is not None:
            return await self._talk.begin(
                turn,
                desk,
                member,
                partner,
                prefix=prefix,
                propose=lambda again: self._propose(turn, desk, member, prefix=again),
            )
        # Nor anyone who already said no to them: Dave was shown Ornela, who had
        # passed on him, and his yes met « n'a pas donné suite » at once
        # (journal of 25 Nov 2026, 10:26).
        excluded = await self._store.answered(member.profile_id) | await self._store.passed_by(
            member.profile_id
        )
        refusals = await self._store.refusals()
        ranked = await ranked_for(self._store, member, now=turn.now)
        seen = shown_before(turn.session)
        ranked = [(other, score) for other, score in ranked if other.profile_id not in seen]
        if not ranked:
            state = await self._standing(member, lang)
            raw = turn.session.context.get("_quiet")
            # Read even on a fresh turn: « montre-moi d'autres profils » opens the
            # flow anew each time, and a counter reset there sent the same
            # sentence three times (journal of 24 Nov 2026, 13:14 to 13:17).
            # After something happened (a talk closed, a « non »), the state is
            # said in full: Milly, out of her talk, got « D'accord 👍 » alone
            # (journal of 26 Nov 2026, 10:15).
            quiet = raw if isinstance(raw, int) and not prefix else 0
            anywhere = replace(member, looking=("PEU_IMPORTE",))
            narrow = "PEU_IMPORTE" not in member.looking and bool(
                await ranked_for(self._store, anywhere, now=turn.now)
            )
            nobody = replies.nobody_now(
                state, quiet, lang, seen_any=bool(excluded), narrow=narrow
            )
            text = f"{prefix}\n{nobody}".strip()
            return await self._close(
                turn,
                desk,
                text,
                context={"rencontres": state or "aucune demande en cours", "_quiet": quiet + 1},
            )
        pending = (
            turn.session.context.get(PROPOSED_KEY)
            if not turn.fresh and turn.session.context.get("next_question") == LIKE_KEY
            else None
        )
        other, score, why = await self._best(member, ranked, refusals)
        if pending == str(other.profile_id):
            # Already shown and still waiting for a yes or a no: never the card
            # and the photo twice — a sticker after « tu n'as plus de
            # propositions ? » sent Serena again (reopening of 1 Dec 2026).
            text = f"{prefix}\n{replies.yes_or_no_to(other, lang)}".strip()
            return say(text, question=LIKE_KEY, step=FlowStep.COLLECT_CHOICE)
        await desk.settle(
            turn,
            step=FlowStep.COLLECT_CHOICE,
            question_key=LIKE_KEY,
            context={
                PROPOSED_KEY: str(other.profile_id),
                "_score": round(score, 3),
                "_why": why,
                PROPOSED_AT: turn.now.timestamp(),
            },
        )
        remember_shown(turn.session, other)
        await send_card(desk, member.user_id, other, now=turn.now, language=lang)
        text = f"{prefix}\n{notices.proposal(other, lang)}".strip()
        return say(text, question=LIKE_KEY, step=FlowStep.COLLECT_CHOICE)

    async def _look(self, photo: str | None, turn: PlugTurn, sex: object = None) -> _Look:
        """The photo looked at once: refused, kept with an advice, or kept."""
        language = turn.language
        if not photo or self._photos is None:
            return _Look()
        verdict = await self._photos.check(
            photo,
            sex=sex if isinstance(sex, str) else None,
            language=language,
            said=turn.text or None,
        )
        if not verdict.ok:
            return _Look(refused=verdict.message or replies.photo_refused(verdict.reason, language))
        contact = verdict.contact
        if contact is None:
            contact = await self._photos.shows_contact(photo)
        if contact:
            # The profile photo is shown before any match: no number on it either.
            return _Look(refused=replies.photo_refused("CONTACT", language))
        advice = ""
        if verdict.advice:
            advice = verdict.message or replies.photo_advice(language)
        return _Look(advice=advice, reading=verdict.reading)

    async def _keep_photo(self, member: Profile, photo: str, look: _Look) -> Profile:
        await self._store.update_photo(member.user_id, photo)
        member = await self._read_face(replace(member, photo_key=photo))
        return await self._keep_reading(member, look)

    async def _keep_reading(self, member: Profile, look: _Look) -> Profile:
        """What the photo shows, into the traits the wishes are matched against."""
        read = look.reading.traits()
        if not read:
            return member
        apparent = look.reading.apparent_age
        if apparent and abs(apparent - member.age) >= AGE_GAP:
            # Kept, not refused: the team looks (decision of 27 Nov 2026).
            journal("dating_photo_age_gap", str(member.user_id), age=member.age, looks=apparent)
        traits = {**member.traits, **read}
        await self._store.update_attributes(member.user_id, traits, member.wishes)
        return replace(member, traits=traits)

    async def _standing(self, member: Profile, language: str) -> str:
        """The member's yeses: those awaiting an answer, those not followed up."""
        standing = await self._matchmaking.standing(member)
        return replies.standing(list(standing.waiting_on), list(standing.not_followed), language)

    async def _best(
        self,
        member: Profile,
        ranked: list[tuple[Profile, float]],
        refusals: dict[uuid.UUID, tuple[int, int]],
    ) -> tuple[Profile, float, str]:
        """The model's pick among the best few (see ``matchmaker.pick``)."""
        return await pick(self._store, self._judge, member, ranked, refusals)

    async def _pay(
        self, turn: PlugTurn, desk: PlugDesk, member: Profile, matched: uuid.UUID
    ) -> TurnOutcome:
        """The paid unlock, only ever offered after both said yes."""
        other = await self._store.profile(matched)
        if other is None or self._unlock is None:
            return await self._propose(turn, desk, member, prefix="")
        if member.sex == "FEMME":
            # Only the man unlocks for now: she is never asked to pay.
            return await self._close(turn, desk, notices.match_waiting(other, turn.language))
        payer = await self._unlock.payer(turn.text, turn.session.phone.e164, member.user_id)
        if payer is None:
            return say(exact.pay_or_not(), question=UNLOCK_KEY)
        if payer == NEEDS_NUMBER:
            return say(replies.payment_number_needed(), question=UNLOCK_KEY)
        if payer == OTHER_NUMBER:
            return say(replies.payment_number_other(), question=UNLOCK_KEY)
        if payer == "":
            return await self._close(turn, desk, replies.unlock_later())
        down = await self._unlock.down_for(payer, member.user_id)
        if down is not None:
            return say(replies.operator_down(down), question=UNLOCK_KEY)
        asked = await self._unlock.request(
            payer_user_id=member.user_id,
            target_user_id=other.user_id,
            purpose=DATING_PURPOSE,
            subject_id=other.profile_id,
            payer_phone=payer,
            now=turn.now,
        )
        if not asked:
            return say(replies.unlock_failed(), question=UNLOCK_KEY)
        return await self._close(turn, desk, exact.unlock_sent(payer), voiced=False)
