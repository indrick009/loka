"""Conversation session aggregate.

The conversational state machine lives in the database, never inside an LLM
prompt. A conversation must resume correctly after a worker crash, a deploy
or a reconnect, which is only possible if the current step is durable and
version-checked.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from loka.bounded_contexts.auth.domain.value_objects.phone_number import PhoneNumber
from loka.shared.domain.aggregate import AggregateRoot
from loka.shared.domain.clock import ensure_utc
from loka.shared.domain.errors import InvalidStateTransition

SESSION_IDLE_TIMEOUT = timedelta(minutes=30)
# A form left half-filled is picked up where it stopped, not started over: a
# member took 35 minutes to write her dating description and was asked her
# first name again, everything she had given lost (journal of 23 Nov 2026,
# 13:45 UTC). After a week the conversation starts afresh as before.
FORM_RESUME_WINDOW = timedelta(days=7)
_FORM_STEPS = frozenset({"CREATE_PROPERTY", "CLARIFY_ROLE", "CONFIRM_PROPERTY"})
# A task left unfinished this recently is taken up where it stopped when the
# same service opens again, its answers kept.
TASK_RESUME_WINDOW = timedelta(days=30)
# What the user said in earlier tasks, kept in the context when a new task
# starts: the food search's place for the lodging asked next, the order passed
# an hour ago (journal of 7 Nov 2026: « toujours dans la même adresse » after a
# food search, and the place had been wiped with the task).
MEMORY_KEY = "_memory"
# The day of the daily allowance of unprompted messages: Cameroon's.
PUSH_DAY_ZONE = ZoneInfo("Africa/Douala")
MEMORY_TASKS = 4
_NOT_FACTS = frozenset({"next_question", "abort_reason", MEMORY_KEY})


class FlowName(StrEnum):
    PROPERTY_CREATION = "PROPERTY_CREATION"
    AVAILABILITY_CHECK = "AVAILABILITY_CHECK"
    PROPERTY_SEARCH = "PROPERTY_SEARCH"
    SUPPORT = "SUPPORT"
    # Food: a restaurateur registering and publishing today's menu, and a
    # client looking for a dish cooking today.
    FOOD_RESTAURANT = "FOOD_RESTAURANT"
    FOOD_SEARCH = "FOOD_SEARCH"
    DATING_PROFILE = "DATING_PROFILE"
    FOUND_DECLARE = "FOUND_DECLARE"
    FOUND_CLAIM = "FOUND_CLAIM"
    BOOKING_TRIP = "BOOKING_TRIP"
    # « Prestation de service »: a design request, led by its agent.
    SERVICE_REQUEST = "SERVICE_REQUEST"
    # A designer: joins idia's providers, sends his proposals (5 Dec 2026).
    SERVICE_PROVIDER = "SERVICE_PROVIDER"
    # Someone looking for a place: a café, a lounge, a hall (5 Dec 2026).
    PLACE_SEARCH = "PLACE_SEARCH"
    # A website built by idia's developer, quoted then paid in two (13 Dec 2026).
    WEBSITE_REQUEST = "WEBSITE_REQUEST"


class FlowStep(StrEnum):
    START = "START"
    CREATE_PROPERTY = "CREATE_PROPERTY"
    COLLECT_PROPERTY_TYPE = "COLLECT_PROPERTY_TYPE"
    COLLECT_LOCATION = "COLLECT_LOCATION"
    COLLECT_PRICE = "COLLECT_PRICE"
    COLLECT_FEATURES = "COLLECT_FEATURES"
    COLLECT_STANDING = "COLLECT_STANDING"
    COLLECT_MEDIA = "COLLECT_MEDIA"
    CONFIRM_PROPERTY = "CONFIRM_PROPERTY"
    PUBLISHED = "PUBLISHED"
    COLLECT_CHARGES = "COLLECT_CHARGES"
    COLLECT_QUANTITY = "COLLECT_QUANTITY"
    COLLECT_DEPOSIT = "COLLECT_DEPOSIT"
    COLLECT_ADVANCE = "COLLECT_ADVANCE"
    COLLECT_SECURITY = "COLLECT_SECURITY"
    COLLECT_MINIMUM_DURATION = "COLLECT_MINIMUM_DURATION"
    COLLECT_AVAILABILITY = "COLLECT_AVAILABILITY"
    COLLECT_CONDITIONS = "COLLECT_CONDITIONS"
    # Reached when the user plainly said something about a lodging but not
    # whether he is offering one or looking for one. idia asks rather than
    # guesses: reading a landlord as a tenant puts him through the wrong form.
    CLARIFY_ROLE = "CLARIFY_ROLE"
    COLLECT_SEARCH_CRITERIA = "COLLECT_SEARCH_CRITERIA"
    PRESENT_RESULTS = "PRESENT_RESULTS"
    COLLECT_PROPERTY_CHOICE = "COLLECT_PROPERTY_CHOICE"
    # His criteria are complete and his demand is recorded. idia answers in a
    # later message, once it has something worth sending: a direct match, a
    # neighbouring area, or a price a little above.
    AWAITING_MATCH = "AWAITING_MATCH"
    AWAITING_AVAILABILITY = "AWAITING_AVAILABILITY"
    # The landlord confirmed; the tenant is asked whether to pay the fee
    # with the number he writes from or with another one.
    CONFIRM_PAYMENT = "CONFIRM_PAYMENT"
    # The withdrawal request is on his phone; only the provider's callback
    # moves him on — never his word that he paid.
    AWAITING_PAYMENT = "AWAITING_PAYMENT"
    COLLECT_ACQUISITION_SOURCE = "COLLECT_ACQUISITION_SOURCE"
    DONE = "DONE"
    # The steps of the domains plugged into the engine (food, dating, found):
    # which field is awaited is the open question key, not the step.
    COLLECT_FIELD = "COLLECT_FIELD"
    COLLECT_CHOICE = "COLLECT_CHOICE"
    AWAITING_REVIEW = "AWAITING_REVIEW"


class SessionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    IDLE = "IDLE"
    COMPLETED = "COMPLETED"
    ABANDONED = "ABANDONED"


# Who someone is does not go stale like a search: a profile begun in November
# was asked again from the first name at the end of December (29 Dec 2026).
_LASTING_TASKS = {FlowName.DATING_PROFILE: timedelta(days=180)}


class ConversationSession(AggregateRoot):
    __slots__ = (
        "assigned_property_id",
        "context",
        "flow",
        "language",
        "last_step_at",
        "phone",
        "revision",
        "session_id",
        "started_at",
        "status",
        "step",
        "updated_at",
        "user_id",
    )

    def __init__(
        self,
        *,
        session_id: uuid.UUID,
        user_id: uuid.UUID | None,
        phone: PhoneNumber,
        now: datetime,
        flow: FlowName = FlowName.SUPPORT,
    ) -> None:
        super().__init__(aggregate_type="ConversationSession")
        self._assign_id(session_id)
        self.session_id = session_id
        self.user_id = user_id
        self.phone = phone
        self.flow = flow
        self.step = FlowStep.START
        self.status = SessionStatus.ACTIVE
        self.context: dict[str, object] = {}
        self.language = "fr"
        self.last_step_at = ensure_utc(now)
        self.started_at = ensure_utc(now)
        self.updated_at = ensure_utc(now)
        self.revision = 0
        self.assigned_property_id: uuid.UUID | None = None

    @property
    def is_active(self) -> bool:
        return self.status is SessionStatus.ACTIVE

    def start_flow(self, flow: FlowName, *, now: datetime, first_step: FlowStep) -> None:
        if self.is_idle(now) and self.status is SessionStatus.ACTIVE:
            self.status = SessionStatus.IDLE
        # Folded before the task changes: the memory names the task that ends.
        remembered = self._remembered()
        self.flow = flow
        self.step = first_step
        self.status = SessionStatus.ACTIVE
        self.context = remembered
        # The same task left half-way: its answers come back, so nothing is
        # asked twice. After the idle window the profile Samantha had begun was
        # folded into the memory, and « Rencontre » asked her name, age and
        # town again (relaunch of 15 Dec 2026: « J'avais déjà dit plus haut »).
        self.context.update(self.unfinished(flow, now))
        # A new task: the lodging the last one saved is not this one's.
        self.assigned_property_id = None
        self._touch(now)
        self.record(
            "ConversationFlowStarted",
            occurred_at=now,
            payload={
                "session_id": str(self.id),
                "flow": flow.value,
                "step": first_step.value,
            },
        )

    def transition(
        self,
        to_step: FlowStep,
        *,
        now: datetime,
        expected_revision: int | None = None,
        context_patch: dict[str, object] | None = None,
    ) -> None:
        """Advance the state machine under optimistic concurrency control.

        ``expected_revision`` guards against two workers advancing the same
        session after a redelivery race.
        """
        if expected_revision is not None and expected_revision != self.revision:
            raise InvalidStateTransition(
                "conversation session was modified concurrently",
                context={
                    "session_id": str(self.id),
                    "expected_revision": expected_revision,
                    "actual_revision": self.revision,
                },
            )
        if self.status in (SessionStatus.COMPLETED, SessionStatus.ABANDONED):
            raise InvalidStateTransition(
                f"cannot advance a {self.status.value} session",
                context={"session_id": str(self.id), "flow": self.flow.value},
            )
        previous = self.step
        self.step = to_step
        if context_patch:
            self.context.update(context_patch)
        self.status = (
            SessionStatus.COMPLETED if to_step is FlowStep.DONE else SessionStatus.ACTIVE
        )
        self._touch(now)
        self.record(
            "ConversationStepAdvanced",
            occurred_at=now,
            payload={
                "session_id": str(self.id),
                "flow": self.flow.value,
                "from_step": previous.value,
                "to_step": to_step.value,
                "revision": self.revision,
            },
        )

    def merge_context(self, patch: dict[str, object], *, now: datetime) -> None:
        """Persist facts extracted from a message so a crash loses nothing."""
        self.context.update(patch)
        self._touch(now)

    def attach_property(self, property_id: uuid.UUID, *, now: datetime) -> None:
        self.assigned_property_id = property_id
        self._touch(now)

    def is_idle(self, now: datetime) -> bool:
        return ensure_utc(now) - self.last_step_at > SESSION_IDLE_TIMEOUT

    def is_mid_form(self, now: datetime) -> bool:
        """A question of a task is still awaiting its answer, and not for too long."""
        return (
            self.flow is not FlowName.SUPPORT
            and bool(self.context.get("next_question"))
            and (self.step.value.startswith("COLLECT_") or self.step.value in _FORM_STEPS)
            and ensure_utc(now) - self.last_step_at <= FORM_RESUME_WINDOW
        )

    def abort(self, *, reason: str, now: datetime) -> None:
        if self.status is SessionStatus.ABANDONED:
            return
        self.status = SessionStatus.ABANDONED
        self.context["abort_reason"] = reason
        self._touch(now)
        self.record(
            "ConversationAbandoned",
            occurred_at=now,
            payload={"session_id": str(self.id), "reason": reason},
        )

    def restart(self, *, now: datetime) -> None:
        remembered = self._remembered()
        self.flow = FlowName.SUPPORT
        self.step = FlowStep.START
        self.status = SessionStatus.ACTIVE
        self.context = remembered
        self.assigned_property_id = None
        self._touch(now)

    @property
    def memory(self) -> dict[str, object]:
        """The earlier tasks of this user, and the last place he gave."""
        kept = self.context.get(MEMORY_KEY)
        return dict(kept) if isinstance(kept, dict) else {}

    def unfinished(self, flow: FlowName, now: datetime) -> dict[str, object]:
        """The answers of the last task of ``flow``, when it stopped before its end."""
        tasks = self.memory.get("tasks")
        if not isinstance(tasks, list):
            return {}
        last = next(
            (t for t in reversed(tasks) if isinstance(t, dict) and t.get("task") == flow.value),
            None,
        )
        if last is None:
            return {}
        step = str(last.get("ended_at_step") or "")
        if not (step.startswith("COLLECT_") or step in _FORM_STEPS):
            return {}
        try:
            ended = ensure_utc(datetime.fromisoformat(str(last.get("at"))))
        except ValueError:
            return {}
        facts = last.get("facts")
        window = _LASTING_TASKS.get(flow, TASK_RESUME_WINDOW)
        if ensure_utc(now) - ended > window or not isinstance(facts, dict):
            return {}
        return {k: v for k, v in facts.items() if not str(k).startswith("_")}

    def may_push(self, kind: str, *, now: datetime, limit: int) -> bool:
        """Whether ``allow_push`` would let one more ``kind`` through today."""
        day = ensure_utc(now).astimezone(PUSH_DAY_ZONE).date().isoformat()
        pushes = self.memory.get("pushes")
        kinds = (
            list(pushes.get("kinds") or [])
            if isinstance(pushes, dict) and pushes.get("day") == day
            else []
        )
        return kind not in kinds and len(kinds) < limit

    def allow_push(self, kind: str, *, now: datetime, limit: int) -> bool:
        """Count one unprompted message of ``kind`` today, if there is room.

        Kept in the memory, so a new task does not reset it. One of each kind a
        day, ``limit`` in all: a restaurateur got the menu reminder, a
        relaunch and a proposal the same morning (journal of 15 Dec 2026).
        """
        day = ensure_utc(now).astimezone(PUSH_DAY_ZONE).date().isoformat()
        memory = self.memory
        pushes = memory.get("pushes")
        kinds = (
            list(pushes.get("kinds") or [])
            if isinstance(pushes, dict) and pushes.get("day") == day
            else []
        )
        if kind in kinds or len(kinds) >= limit:
            return False
        memory["pushes"] = {"day": day, "kinds": [*kinds, kind]}
        self.context[MEMORY_KEY] = memory
        self._touch(now)
        return True

    def _remembered(self) -> dict[str, object]:
        """The context a new task starts with: only the memory, the task folded in."""
        memory = self.memory
        facts = {
            name: value
            for name, value in self.context.items()
            if name not in _NOT_FACTS and not str(name).startswith("_")
        }
        for name in ("place", "location"):
            place = facts.get(name)
            if isinstance(place, dict) and place.get("city"):
                memory["place"] = place
        if facts and self.flow is not FlowName.SUPPORT:
            earlier = memory.get("tasks")
            tasks = list(earlier)[-(MEMORY_TASKS - 1) :] if isinstance(earlier, list) else []
            tasks.append(
                {
                    "task": self.flow.value,
                    "ended_at_step": self.step.value,
                    "at": self.updated_at.isoformat(timespec="minutes"),
                    "facts": facts,
                }
            )
            memory["tasks"] = tasks
        return {MEMORY_KEY: memory} if memory else {}

    def record_pending_question(self, asked: str | None) -> None:
        """Remember the question this turn actually asked, or that none was.

        Clearing matters as much as writing. A question left behind after a turn
        that asked nothing keeps describing something nobody said, and the next
        short answer — a bare number, a bare "oui" — is then bound to that stale
        field. Nothing looks wrong while it happens: the state is populated, the
        logs are clean, and only the conversation makes no sense.
        """
        if asked:
            self.context["next_question"] = asked
        else:
            self.context.pop("next_question", None)

    def _touch(self, now: datetime) -> None:
        self.revision += 1
        self.last_step_at = ensure_utc(now)
        self.updated_at = ensure_utc(now)
        self._bump()