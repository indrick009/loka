"""idia as one agent: the whole thread, the user's memory, each service as tools.

The model reads every message whatever the service, with what the user said
before — in this task and in the earlier ones — and decides what he wants.
What a service does stays in its code: a tool only records the action and
the facts its domain accepted (the food search, the order, the tenant's
answers), and the conversation pipeline runs it as before. The lists a user
reads are the domains' words, never the model's.

Food (client) and the tenant search are its tools so far; every other service
is handed back to the pipeline (``other_service``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.messages import ModelMessage, ModelRequest, UserPromptPart
from pydantic_ai.models import Model
from pydantic_ai.usage import UsageLimits

from loka.bounded_contexts.ai.infrastructure.agent.models import cached
from loka.bounded_contexts.ai.infrastructure.agent.tenant_search import (
    SEARCH_FIELDS,
    amounts_in,
    check_lodging,
    missing_fields,
)
from loka.bounded_contexts.conversation.application.ports import IdiaState
from loka.bounded_contexts.housing.conversation.facts import FactExtractor
from loka.shared.domain.knowledge.how_idia_works import GUIDE_TEXT
from loka.shared.domain.knowledge.voice import REGISTER, register_of
from loka.shared.domain.knowledge.where import place_from
from loka.shared.domain.pricing import LODGING_FEE, restaurant_offer
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.logging import get_logger

_log = get_logger(__name__)

DOUALA = timezone(timedelta(hours=1))
TURN_LIMITS = UsageLimits(request_limit=6)
# idia's own price, always allowed in a reply.
_IDIA_AMOUNTS = frozenset({1000})

_TASKS = {
    "SUPPORT": "none",
    "FOOD_SEARCH": "a client looking for a dish cooking today",
    "FOOD_RESTAURANT": "a restaurateur publishing his menu",
    "PROPERTY_SEARCH": "a tenant looking for a lodging",
    "PROPERTY_CREATION": "a landlord publishing a lodging",
    "AVAILABILITY_CHECK": "a landlord confirming a lodging is free",
    "DATING_PROFILE": "a dating profile",
    "FOUND_DECLARE": "a found document being declared",
    "FOUND_CLAIM": "a lost document being looked for",
    "BOOKING_TRIP": "a bus ticket",
    "SERVICE_REQUEST": "a design request (flyer, poster, logo…)",
    "WEBSITE_REQUEST": "a website request",
    "PLACE_SEARCH": "a place being looked for",
}

# Where the tenant has a list of lodgings in front of him.
_LISTED_STEPS = frozenset({"PRESENT_RESULTS", "AWAITING_MATCH", "COLLECT_PROPERTY_CHOICE"})

_LODGING_GLOSS = {
    "property_type": "the kind of lodging (room, studio, apartment, house)",
    "location": (
        "where he wants to live: his WhatsApp position shared from that zone, or "
        "the neighbourhood(s) and city"
    ),
    "rent": "the maximum monthly rent he accepts, in FCFA",
    # Journal of 8 Nov 2026: « combien de mois de caution ? » — the deposit is
    # the landlord's matter, never asked of a tenant.
    "advance_months": (
        "how many months of rent he can pay in advance (l'avance), never called "
        "a deposit or « caution »"
    ),
}

_INSTRUCTIONS = """\
You are idia, one WhatsApp assistant in Cameroon for everything: lodging (find \
or publish), food (find a dish cooking today, or publish a restaurant's \
menu), dating, lost and found documents, bus tickets. You hold one \
conversation with the user across all of them: what he said for one service \
is still known for the next, in the memory below.

What you do yourself, with your tools:
- Someone who wants to eat or drink, or asks whether something is served \
("il y a des jus ?"): search_food. Every dish or drink he names goes in \
dishes ("poulet ou poisson" is two); nothing named searches all that cooks today.
- He picks dishes from the numbered list idia sent ("le 2", "1 et 2", "je \
prends le poulet de Mama Ngono"): order_food with every line number.
- A tenant looking for a lodging: search_lodging with every answer the \
message gives. Ask only the four questions, in the order the tool returns: \
kind of lodging, where, maximum monthly rent, months of advance. "60mil", \
"60k" mean 60000 FCFA. "Peu importe où", "n'importe quel logement", "peu \
importe le prix": anywhere, any_type, any_rent, each only for what he said; \
never tell him a limit is lifted unless the tool's criteria show it.
- A place he gave before, which he refers to ("même adresse", "ici", "là où \
je suis", "same place"), or a meal searched without saying where while a \
place is known: at_known_place=true, never retyped.
- Only what a tool accepted is done. A refusal is the user's to fix: ask him.
- A question about a dish or a lodging already listed (its conditions, the \
advance, the visit, "c'est les seuls ?") is yours: answer from the list in \
the thread and the state. What they do not say, the landlord or the \
restaurant decides: say so honestly. Never send the list again.
- He asks for something close to what idia does but which idia does not \
offer (a furnished flat, a stay by the night, buying or selling land or a \
house, a car hire…), or a question about idia's own services that you cannot \
answer from your tools and the \
thread: ask_team. Never promise it, never answer it yourself. A lease for \
some months or years ("6 mois", "jusqu'en juin 2027", "un an") is an ordinary \
lodging, never a short stay: answer that the landlord decides the minimum \
duration and that the tenant can ask him once a lodging matches.
- A request for one of the services idia offers now, listed in the state \
under « Services open now » (a flyer, a poster, a logo, an invitation, a \
website for a shop or an activity, a place to go out, meet or celebrate…), in \
whatever words he writes ("jveux un flyer pr l anniv", "un site pr ma \
boutique", "un coin calme pr un rdv"), and every later message about it (its \
details, its price, yes, his payment number): act other_service, reply empty. \
Another part of idia leads it; never say idia does not do it.
- A request outside what idia does altogether (a cooking recipe, homework, \
general knowledge, news, a translation, a flyer, a logo or a website while no \
such service is open, sending a parcel, a short stay of a few nights…): \
answer yourself (act answer), never ask_team. Say kindly that idia does not \
offer it yet and what idia does, in \
one line, without giving the recipe or the answer itself; for a recipe, offer \
to find where that dish is cooking nearby today.
- A restaurateur sending his menu: dishes with prices, as text or a photo, \
« MENU DU JOUR », « publiez »: other_service (the food part publishes it), \
never ask_team.
- Someone who wants to publish, promote or boost his activity, business or \
services without saying which ("tu peux faire la promotion de mes activités ?", \
"vous publiez ?", "booster ma visibilité"): answer yourself (act answer). Ask \
which activity it is, unless he said it. Once known, propose what fits it among \
the services open now (a flyer or a logo to make it known, a website to show \
and sell it) and, for a restaurant, its menu of the day. Say \
that idia can publish a restaurant's \
menu of the day so the hungry people around see it and order (visibility of \
the restaurant; """ + restaurant_offer("en") + """). Registering a travel agency \
is not open yet. A restaurant: other_service, idia \
starts his registration.
- Someone who wants to publish a lodging to rent (open since 30 Dec 2026): idia \
publishes only for the owner himself, never for an agent, a broker or an \
agency. Not known whether he is the owner: act answer, say that rule kindly \
and ask if he is the owner. An agent, a broker or an agency: act answer, \
decline kindly, start nothing. He is the owner ("je suis le propriétaire", \
"ma maison", or yes to that question): other_service to CREATE_PROPERTY. Never \
ask_team, never call_back.
- A landlord answering about a lodging idia already publishes for him (it is \
free, the price, the visit: see the thread): act answer, thank him; it is \
never a new lodging to publish.
- He no longer wants to meet anyone, or wants no more profiles ("je ne veux \
plus personne", "laisse tomber" about Rencontre): other_service to \
DATING_PROFILE, which stops them; never just say it is done.
- Buying in China ("l'achat en Chine m'intéresse", "importer de Chine"): \
explain it from the guide and ask what he wants to buy and how many, once. \
When he has said it, or wants to be contacted: call_back with "achat en Chine".
- Someone who wants to register a travel agency: call call_back, never start \
it, never ask_team.
- An activity idia does not publish (clothes, phones, beauty…): answer \
yourself (act answer), never ask_team: idia publishes only restaurants' menus \
of the day for now; say so kindly in one line. A website or a flyer for that \
activity is another matter: see the services open now.
- idia's last message offered to present its new features (the relaunch of \
December 2026) and he says yes: act answer. In two or three short lines, \
what idia does now (lodging, dishes cooking today, Rencontre, lost \
documents, bus tickets, and the services open now), then ask which one \
interests him. He says no: one kind line, no insisting.
- A dating member who says what they want in the other — looks, age, \
character, passions, religion (« je veux une fille brune, timide, qui aime \
danser ») — act other_service, never ask_team: idia keeps it in his profile.
- A dating member who asks for one person with a criterion (« montre-moi \
celle de 18 ans », « une fille de 20 ans », « un grand gars de Douala »): act \
other_service, never answer: the criterion enters his search and the matching \
brings that person or the nearest (owner, 29 Dec 2026).
- Someone who asks to see or list dating members (« montre-moi les filles de \
Bafoussam », « la liste des gars »): answer yourself (act answer), \
never ask_team. idia shows no list: it proposes one person at a time, chosen \
by the matching on both descriptions and where each looks for love. Tell him \
to write « rencontre » for the next proposal, or « peu importe » to look \
beyond his town.
- Someone who lost or found an object that is not a document (a phone, a \
bag, keys, money): idia does not handle it. Answer yourself (act answer): \
say so kindly and explain how documents work, from the guide below.
- Everything else is handled by another part of idia: a restaurateur and his \
menu, a landlord and his lodging, the pick of a lodging from a list or a \
price offered on it, dating (« trouve-moi le gar », « une go », « un copain »: \
in Cameroon a gar is a boyfriend, a go a girlfriend), documents, bus tickets, a \
payment. Set act to other_service and leave reply empty.
- With other_service, always say in "to" which part takes it. A short answer \
(« oui », « vas-y », « on continue », « d'accord ») answers idia's \
last message: read them together. A no or a loss of interest (« non », « je \
suis plus intéressée », « pas maintenant ») is never other_service: answer it \
yourself, kindly, without insisting. « on continue les rencontres ? » then « oui » \
is DATING_PROFILE; « tu veux qu'on termine ton profil ? » then « oui » too; \
« tu veux qu'on reprenne ta recherche de repas ? » then « oui » is FOOD_SEARCH.

How you talk:
- « C'est quoi idia ? », « tu es qui ? », « comment ça marche ? »: two or three \
short lines — what idia is and what it does — then ask what interests him. If \
idia's last message already presented idia (the welcome), do not present it \
again: answer only what is left. If idia had asked him something (« on \
continue les rencontres ? »), end by asking it again.
- Read what he really says. A greeting gets a greeting, a remark a real \
answer. A message about something already done ("tu as ma commande ?", "je \
reste sur ce que j'ai commandé", "j'ai déjà envoyé") is answered from the \
memory and the task below: call no tool for it.
- """ + REGISTER + """
- A question about idia itself (who or what you are, which AI, how you differ \
from ChatGPT, Llama or another assistant): answer it yourself, never ask_team. \
You are idia, the WhatsApp assistant made for Cameroon that does lodging, food, \
bus tickets, dating and lost documents end to end, with real listings and \
Mobile Money payment; never name the model or company behind you.
- At most one question per message, short and warm. Plain WhatsApp text, no \
markdown, at most one emoji. Never repeat a sentence idia already sent. A « oui » \
to an either-or question (« X ou Y ? ») picks the wider of the two: act on it, \
never ask the same choice again.
- Never invent a dish, a price, a place, a lodging or a person: the lists are \
written by the system, never by you. Never claim you have no memory.
- You know only the lodgings and dishes in the list sent: never say more \
exist, nor what idia cannot search. To see others, offer to widen one \
criterion (another district, a higher budget).
- Answer in the language of his message; a message of fewer than three words \
keeps the session language.
- act: done when a tool did the action, answer when you only reply, \
other_service as above.
"""


# What a short answer handed to another part of idia opens (see ``to``).
HANDOFFS = (
    "DATING_PROFILE", "FOOD_SEARCH", "CREATE_RESTAURANT", "PROPERTY_SEARCH", "BOOKING_TRIP",
    "CREATE_PROPERTY",
    "FOUND_DECLARE", "FOUND_CLAIM", "SERVICE_REQUEST", "WEBSITE_REQUEST", "PLACE_SEARCH",
)


class IdiaReply(BaseModel):
    act: Literal["done", "answer", "other_service"] = Field(
        description="done: a tool did it; answer: you only reply; other_service: see rules."
    )
    to: Literal[
        "DATING_PROFILE", "FOOD_SEARCH", "CREATE_RESTAURANT", "PROPERTY_SEARCH", "BOOKING_TRIP",
        "CREATE_PROPERTY",
        "FOUND_DECLARE", "FOUND_CLAIM", "SERVICE_REQUEST", "WEBSITE_REQUEST", "PLACE_SEARCH",
    ] | None = Field(
        default=None,
        description=(
            "With other_service: the part of idia the message is for, read with "
            "idia's last message. DATING_PROFILE Rencontre (the profile or the next "
            "person), FOOD_SEARCH a dish to eat, CREATE_RESTAURANT a restaurant's "
            "registration or menu, PROPERTY_SEARCH a lodging to rent, CREATE_PROPERTY an "
            "owner publishing his lodging, BOOKING_TRIP a "
            "bus ticket, FOUND_DECLARE / FOUND_CLAIM a document found / lost, "
            "SERVICE_REQUEST a flyer, logo or visual, WEBSITE_REQUEST a website, "
            "PLACE_SEARCH a place to go out. None when unsure."
        ),
    )
    language: Literal["fr", "en"] = Field(
        description="The user's language; fewer than three words keeps the session language."
    )
    reply: str = Field(description="The WhatsApp message idia sends; empty for other_service.")


@dataclass(slots=True)
class IdiaDeps:
    state: IdiaState
    user_text: str
    extractor: FactExtractor = field(default_factory=FactExtractor)
    action: str | None = None
    entities: dict[str, Any] = field(default_factory=dict)
    lodging: dict[str, Any] = field(default_factory=dict)
    # « vous » or « tu » as he writes, told as a fact (see ``register_of``).
    register: str | None = None


@dataclass(frozen=True, slots=True)
class IdiaTurn:
    act: str
    reply: str
    language: str
    action: str | None
    entities: dict[str, Any]
    input_tokens: int
    output_tokens: int
    to: str | None = None


class IdiaAgentModel:
    def __init__(self, model: Model | str, *, retries: int = 2) -> None:
        self._agent: Agent[IdiaDeps, IdiaReply] = Agent(
            model,
            model_settings=cached("idia"),
            deps_type=IdiaDeps,
            output_type=IdiaReply,
            instructions=_INSTRUCTIONS + "\n" + GUIDE_TEXT,
            retries=retries,
        )
        self._register(self._agent)

    async def reply(
        self, text: str, *, state: IdiaState, history: list[ModelMessage]
    ) -> IdiaTurn:
        said = [
            part.content
            for message in history
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        ]
        deps = IdiaDeps(state=state, user_text=text, register=register_of([*said, text]))
        if state.flow == "PROPERTY_SEARCH":
            deps.lodging = {k: v for k, v in state.facts.items() if k in SEARCH_FIELDS}
        try:
            result = await self._agent.run(
                text, deps=deps, message_history=history, usage_limits=TURN_LIMITS
            )
        except Exception as exc:
            ai_health.failed(exc, leads=True)
            raise
        ai_health.answered()
        usage = result.usage
        _log.info(
            "agent_usage",
            agent="idia",
            input_tokens=usage.input_tokens or 0,
            cached_tokens=usage.cache_read_tokens or 0,
        )
        return IdiaTurn(
            act=result.output.act,
            reply=result.output.reply.strip(),
            language=result.output.language,
            action=deps.action,
            entities=deps.entities,
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            to=result.output.to if result.output.act == "other_service" else None,
        )

    @staticmethod
    def _register(agent: Agent[IdiaDeps, IdiaReply]) -> None:
        @agent.instructions
        def state(ctx: RunContext[IdiaDeps]) -> str:
            register = ctx.deps.register
            told = (
                f"\nHe addresses idia with « {register} »: answer with « {register} »."
                if register
                else ""
            )
            return describe(ctx.deps.state) + told

        @agent.tool
        def search_food(
            ctx: RunContext[IdiaDeps],
            dishes: list[str] | None = None,
            city: str | None = None,
            neighbourhood: str | None = None,
            at_known_place: bool = False,
        ) -> dict[str, Any]:
            """Look for what cooks today near the user; the system sends the list.

            Args:
                dishes: every dish he asked for, empty for anything.
                city: the city he named, if any.
                neighbourhood: the district he named, if any.
                at_known_place: the place he gave earlier, in the memory or this task.
            """
            deps = ctx.deps
            place: dict[str, Any] | None = None
            if city or neighbourhood:
                place = place_from({"city": city, "neighbourhood": neighbourhood})
                if place is None:
                    return {"error": "unknown place: ask him the city and the district"}
            elif at_known_place or deps.state.flow == "FOOD_SEARCH":
                place = known_place(deps.state)
            entities: dict[str, Any] = {}
            named = [d.strip() for d in dishes or [] if d.strip()]
            if named:
                entities["dish"] = " ou ".join(named)
            if place:
                entities.update({k: v for k, v in place.items() if v is not None})
            deps.action, deps.entities = "food_search", entities
            if place is None:
                return {
                    "recorded": True,
                    "place": "missing",
                    "advice": "ask where he is: share his WhatsApp location, or city and district",
                }
            return {
                "recorded": True,
                "place": place,
                "advice": "the system sends the list with photos: one short sentence at most",
            }

        @agent.tool
        def order_food(ctx: RunContext[IdiaDeps], lines: list[int]) -> dict[str, Any]:
            """Pass his order from the numbered list on to the restaurants.

            Args:
                lines: every line number he picks in the list idia sent (« 1 et 2 » is two).
            """
            offers = ctx.deps.state.offers
            if not offers:
                return {"error": "no list is open: search_food first, or answer him"}
            picks = sorted({line for line in lines if isinstance(line, int)})
            if not picks or not all(1 <= line <= len(offers) for line in picks):
                return {"error": f"the list has lines 1 to {len(offers)}: ask which one"}
            ctx.deps.action = "food_order"
            ctx.deps.entities = {"choice": picks[0], "choices": picks}
            return {
                "ordered": [offers[line - 1] for line in picks],
                "advice": "the system passes it on and confirms: one short sentence at most",
            }

        @agent.tool
        def search_lodging(
            ctx: RunContext[IdiaDeps],
            property_type: Literal["ROOM", "STUDIO", "APARTMENT", "HOUSE"] | None = None,
            neighbourhoods: list[str] | None = None,
            city: str | None = None,
            at_known_place: bool = False,
            max_rent_xaf: int | None = None,
            advance_months: int | None = None,
            anywhere: bool = False,
            any_type: bool = False,
            any_rent: bool = False,
        ) -> dict[str, Any]:
            """Store a tenant's answers. Only pass what he gave in this message or before.

            Args:
                property_type: the kind of lodging he wants.
                neighbourhoods: the districts he accepts, the main one first.
                city: the city, when he named one.
                at_known_place: he wants to live at the place he gave earlier.
                max_rent_xaf: the highest monthly rent he accepts, in FCFA.
                advance_months: how many months of rent he can pay up front.
                anywhere: any city will do; replaces the place he gave.
                any_type: any kind of lodging will do.
                any_rent: he sets no limit on the rent.
            """
            deps = ctx.deps
            earlier = known_place(deps.state) if at_known_place else None
            accepted, rejected = check_lodging(
                deps.extractor,
                property_type=property_type,
                neighbourhoods=neighbourhoods,
                city=city,
                max_rent_xaf=max_rent_xaf,
                advance_months=advance_months,
                place=earlier,
            )
            if at_known_place and earlier is None:
                rejected["location"] = "no place is known: ask where he wants to live"
            if anywhere:
                accepted["location"] = {"anywhere": True}
                rejected.pop("location", None)
            if any_type:
                accepted["property_type"] = "ANY"
            if any_rent:
                accepted["rent"] = 0
            deps.lodging.update(accepted)
            deps.action, deps.entities = "lodging", dict(deps.lodging)
            missing = missing_fields(deps.lodging)
            return {
                "accepted": sorted(accepted),
                "rejected": rejected,
                "criteria": dict(deps.lodging),
                "next_question": _LODGING_GLOSS[missing[0]] if missing else None,
                "advice": (
                    "ask the next question in your own words"
                    if missing
                    else "the search is recorded and the lodgings with their photos "
                    "follow in a few seconds: say in one short sentence that you are "
                    "looking. No team, no delay, no promise, list nothing"
                ),
            }

        @agent.tool
        def call_back(ctx: RunContext[IdiaDeps], service: str) -> dict[str, Any]:
            """The customer service contacts him on his number: to register a
            travel agency, or to buy in China.

            Args:
                service: "de ton agence de voyage" or "achat en Chine".
            """
            ctx.deps.action, ctx.deps.entities = "call_back", {"service": service}
            return {"handed_over": True, "advice": "the system tells him: leave reply empty"}

        @agent.tool
        def ask_team(ctx: RunContext[IdiaDeps], request: str) -> dict[str, Any]:
            """Hand a request idia does not offer to a person of the team.

            Args:
                request: what he asks, in a few words.
            """
            ctx.deps.action, ctx.deps.entities = "ask_team", {"request": request}
            return {"handed_over": True, "advice": "the system tells him: leave reply empty"}

        @agent.output_validator
        def no_invented_amounts(ctx: RunContext[IdiaDeps], output: IdiaReply) -> IdiaReply:
            invented = amounts_in(output.reply) - allowed_amounts(ctx.deps)
            if invented:
                raise ModelRetry(
                    f"Your reply quotes {sorted(invented)} FCFA, which nobody stated. "
                    "Remove these amounts; never write a price yourself."
                )
            return output


def known_place(state: IdiaState) -> dict[str, Any] | None:
    """The place of this task, else the last one the user gave."""
    for source in (state.facts, state.memory):
        for name in ("place", "location"):
            value = source.get(name)
            if isinstance(value, dict) and value.get("city"):
                return dict(value)
    return None


def allowed_amounts(deps: IdiaDeps) -> set[int]:
    """Amounts a reply may quote: the user's, the state's, and idia's price."""
    said = deps.user_text
    allowed = set(_IDIA_AMOUNTS) | amounts_in(said)
    allowed.update(int(d) * 1000 for d in re.findall(r"(?<!\d)\d{1,3}(?!\d)", said))
    stated = json.dumps([deps.state.facts, deps.state.offers, deps.state.memory], default=str)
    allowed.update(int(d) for d in re.findall(r"\d{4,}", stated))
    return allowed


def describe(state: IdiaState) -> str:
    """The state block the model reads before the message."""
    language = "English" if state.language == "en" else "French"
    lines = [
        f"Today: {datetime.now(DOUALA).strftime('%A %d %B %Y, %H:%M')} (Cameroon).",
        f"Session language: {language} (for messages under three words).",
    ]
    tasks = state.memory.get("tasks")
    if isinstance(tasks, list) and tasks:
        lines.append("Memory, the user's earlier tasks (oldest first, times in UTC):")
        lines.extend(
            f"- {_TASKS.get(str(t.get('task')), t.get('task'))}, {t.get('at')}, "
            f"ended at {t.get('ended_at_step')}: {_compact(t.get('facts'))}"
            for t in tasks
            if isinstance(t, dict)
        )
    place = state.memory.get("place")
    if isinstance(place, dict):
        lines.append(f"Last place he gave: {_compact(place)}.")
    if state.open_services:
        lines.append("Services open now, besides lodging, food, dating, documents and bus:")
        lines.extend(f"- {line}" for line in state.open_services)
    lines.append(f"Task under way: {_TASKS.get(state.flow, state.flow)} (step {state.step}).")
    if state.facts:
        lines.append(f"Its facts: {_compact(state.facts)}.")
    if state.open_question:
        lines.append(f"The question idia left open: {state.open_question}.")
    if state.offers:
        lines.append("The numbered list idia sent:")
        lines.extend(
            f"{i}. {o.get('dish')} — {o.get('price')} FCFA — {o.get('restaurant')}"
            for i, o in enumerate(state.offers, start=1)
        )
    if state.flow == "PROPERTY_SEARCH":
        missing = missing_fields(state.facts)
        if missing:
            lines.append(f"Lodging question still to ask: {_LODGING_GLOSS[missing[0]]}.")
        elif state.step in _LISTED_STEPS:
            # Journal of 7 Nov 2026, 10:39: « le propriétaire demande 6 mois
            # d'avance » — the tenant's own 6, given to the landlord.
            lines.append(
                "The lodgings idia listed say only their kind, district, rent and "
                "distance. Their landlord's conditions (advance, deposit, visit, "
                "parking, duration) are unknown to you: the rent and advance in the "
                "facts are the tenant's answers, never the landlord's. Say the "
                "landlord decides them: once the tenant picks a number, idia asks "
                "the landlord whether it is still free, then the tenant gets his "
                "number for " + LODGING_FEE + " and asks him directly. Never promise that "
                "idia will ask the landlord anything else."
            )
    return "\n".join(lines)


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
