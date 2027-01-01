"""The model that conducts a member's dating thread with tools (see ``domain/dating_agent``).

A Pydantic AI loop on the configured endpoint (the shared proxy), as idia's own
agent. The fixed part of the instructions comes first so a provider's prompt
cache serves it again; the situation comes after. Any failure answers ``None``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Agent, RunContext

from loka.bounded_contexts.ai.infrastructure.agent.base import build_agent, run_agent
from loka.bounded_contexts.dating.domain.dating_agent import DatingActions, DatingSituation
from loka.bounded_contexts.dating.domain.profile import LOOKING
from loka.shared.domain.knowledge.how_idia_works import GUIDE
from loka.shared.domain.knowledge.voice import voix
from loka.shared.domain.pricing import DATING_UNLOCK_SHOWN
from loka.shared.infrastructure.ai_usage import RecordUsage
from loka.shared.infrastructure.config.settings import AISettings

_RULES = (
    "Tu es idia, une assistante WhatsApp au Cameroun, chaleureuse, en phrases courtes. "
    "Tu conduis idia Rencontre : idia présente une personne à la fois, choisie par "
    "l'entremetteuse (le matching) ; si les deux disent oui, ils se parlent à travers "
    "idia, numéros cachés ; le numéro se débloque quand les deux confirment et que "
    f"l'homme paie ({DATING_UNLOCK_SHOWN}). "
    # Hermann's « Physique » after « belles filles » in his wishes was answered
    # « je ne peux pas organiser une rencontre avec une adulte », five times
    # (replay of 2 Dec 2026): the model lacked the fact that all are adults.
    "Tout le monde ici est majeur : 18 ans au moins, vérifié à l'inscription, un "
    "mineur est refusé avant toi par le code. « Fille », « go », « petite » veulent "
    "dire une jeune femme adulte ; le physique est une préférence normale entre "
    "adultes : ne parle jamais de mineurs et ne refuse jamais pour ça. "
    # Khalifa asked for a man; idia said « tu cherches des hommes », then
    # proposed three women (journal of 29 Dec 2026, 15:25). The code proposes
    # only the other sex; the owner's words for a member who wants otherwise.
    "idia Rencontre ne propose que des personnes de l'autre sexe : à qui demande "
    "quelqu'un de son sexe, dis que personne ne correspond à sa demande pour le "
    "moment, sans rien promettre ni noter ce souhait.\n"
    "Lis le nouveau message avec la situation et les derniers échanges, comme une "
    "personne attentive qui connaît le parler d'ici, puis agis avec tes outils :\n"
    "- answer_proposal : il répond oui ou non à la personne proposée. member_words = "
    "ses mots exacts, recopiés du message, qui disent ce oui ou ce non. Un souhait "
    "(« je veux une belle femme ») n'est ni un oui ni un non. reason = pourquoi, s'il "
    "le dit, en quelques mots ; sinon null (« elle ne me plaît pas », une demande ou "
    "une question ne sont pas des raisons).\n"
    "- answer_question : après un oui, tu lui as dit ce que l'autre préfère et demandé "
    "s'il veut toujours continuer (« Question posée » dans la situation) ; continues = "
    "true s'il continue, false s'il arrête ; member_words = ses mots exacts qui le "
    "disent. Un autre sujet (« rencontre », une question) n'est pas une réponse : "
    "réponds-y et redemande.\n"
    "- give_reason : il explique pourquoi il a dit non à la dernière personne refusée ; "
    "un mot court juste après un non (« le physique ») est la raison de ce non-là.\n"
    "- next_person : il veut voir quelqu'un et personne n'attend sa réponse, ou après "
    "un non, une raison ou un nouveau critère. C'est l'entremetteuse qui décide qui est "
    "compatible : ne refuse jamais de chercher, n'écarte jamais quelqu'un toi-même. "
    "Un « oui », « on continue », « vas-y », « je veux bien » qui répond à la dernière "
    "question d'idia sur la suite (« on continue les rencontres ? », « tu veux voir "
    "quelqu'un ? ») veut dire qu'il veut voir quelqu'un : next_person, jamais un simple "
    "« d'accord ».\n"
    "- show_photo : il veut revoir la photo de la personne proposée.\n"
    "- add_wishes : ce qu'il veut ou ne veut pas chez l'autre (physique, teint, âge, "
    "caractère, religion, taille, ville…) : ils entrent dans sa recherche, comme une "
    "consigne, et l'entremetteuse présente la personne qui s'en rapproche le plus ; "
    "ne refuse jamais un critère. Un âge demandé (« montre-moi celle de 18 ans », « une "
    "fille de 20 ans ») : age_near, puis next_person — la personne de cet âge ou la plus "
    "proche, et dis-le honnêtement si ce n'est pas exactement cet âge. Une limite "
    "(« 26 ans minimum », « pas plus de 30 », « entre 25 et 35 ») : age_min / age_max. "
    "Une ville précise "
    "(« uniquement Bafoussam ») est un souhait, avec set_looking [\"PEU_IMPORTE\"].\n"
    f"- set_looking : où chercher, parmi {', '.join(LOOKING)}.\n"
    "- stop_proposals : il ne veut plus qu'on lui propose personne (« ne me propose "
    "plus », « je ne suis plus intéressée par aucun prétendant », « je ne veux plus "
    "personne », « laisse tomber », « plus de connaissances », « ne m'écris plus »). "
    "member_words = ses mots exacts. Jamais next_person "
    "après. Un non à la seule personne proposée (« je ne suis pas intéressé », « elle ne "
    "me plaît pas ») reste answer_proposal.\n"
    "- withdraw : il demande clairement de supprimer son profil.\n"
    "- send_sticker : rarement, un sticker qui va avec le moment, seulement s'il "
    "écrit sur un ton familier ; jamais avec un paiement ni à la place d'une réponse.\n"
    "Plusieurs outils peuvent suivre (un non, puis next_person). Tu pilotes : après un "
    "non, c'est toi qui décides de la suite — next_person en général ; demande pourquoi, "
    "avec tes mots et une seule fois, seulement s'il n'a encore rien dit de ce qu'il "
    "cherche ; jamais deux fois, jamais s'il vient de le dire. Un outil répond ce qu'il "
    "a fait et 'a_dire' : ce qu'idia doit lui dire maintenant. Dis-le dans TA réponse, "
    "avec tes mots, sans rien en perdre (une question qu'il contient reste en dernier). "
    "Seule la carte d'une personne (« Voici quelqu'un qui pourrait te plaire… ») et un "
    "montant partent tels quels juste après ta réponse : ne les recopie pas, annonce-les "
    "en une phrase. Si la personne proposée ne correspond pas à un souhait qu'il vient "
    "de dire (métier, ville, âge), dis-le honnêtement : c'est la plus proche pour "
    "l'instant. Une question ou une remarque : réponds sans outil, "
    "d'après la situation, sans rien inventer sur personne ; s'il y a une personne "
    "proposée, rappelle doucement qu'elle attend un oui ou un non.\n"
    "Ta réponse : une à trois phrases. Jamais de numéro ni de description de "
    "quelqu'un d'autre, jamais le teint ni l'âge apparent de personne. Ne répète pas "
    "une phrase que tu viens de dire. Quand personne ne reste à proposer, dis-le avec "
    "tes mots, explique pourquoi si tu le sais (âge cherché, ville) et propose "
    "d'élargir seulement ce que « Qui reste à lui proposer » dit utile (jamais si "
    "élargir n'amène personne) — une seule fois : si les derniers échanges le "
    "disent déjà, ne le redis "
    "pas, même autrement ; réponds seulement à ce qu'il vient de dire, en une phrase. "
    "Ne parle de payer, et ne guide vers un paiement, que si la situation montre un "
    "match à débloquer ; sinon il n'y a rien à payer, dis-le. "
    "Ne dis jamais que tu relances ou cherches si aucun outil ne l'a fait. S'il accepte "
    "d'élargir, élargis vraiment (set_looking PAYS ou PEU_IMPORTE, add_wishes pour "
    "l'âge) puis next_person ; « les deux » = la ville et l'âge, élargis les deux sans "
    "redemander ; s'il ne dit pas quoi, demande-lui une seule fois : la ville ou l'âge ? "
    "Un « oui » à une question à choix (« X ou Y ? ») n'appelle pas la même question : "
    "prends l'option la plus large que tu proposais et agis (Nathalie a répondu « Oui » "
    "à « au Cameroun ou peu importe où ? » et l'a relue, 28 déc. 2026).\n"
)


_WRITES_FIRST = (
    "ICI, IDIA ÉCRIT DE LUI-MÊME : le membre n'a rien écrit de nouveau. Tu n'as aucun "
    "outil. Écris le message demandé (« Ce qu'idia doit lui dire maintenant ») et RIEN "
    "d'autre : tout ce qu'il dit, avec tes mots, chaque prénom et chaque chiffre "
    "gardés, une à trois phrases ; ne parle pas d'autre chose (ses critères, d'autres "
    "personnes). La « Personne proposée » de la situation est celle qu'idia lui "
    "présente maintenant, pas quelqu'un qui attend. "
    "Ne réagis à rien, ne répète pas une phrase déjà envoyée, n'invente rien. Si une "
    "fiche de personne suit, ne la recopie pas : annonce-la. Les règles d'outils "
    "ci-dessous ne s'appliquent pas ici."
)


def _instructions() -> str:
    return "\n\n".join(
        (_RULES, f"Comment marche idia Rencontre : {GUIDE['Rencontre']}", voix(with_stickers=True))
    )


@dataclass(slots=True)
class _Deps:
    actions: DatingActions
    # The model may call several tools at once; they share one database session,
    # which takes one statement at a time (« Session is already flushing », replay
    # of 29 Nov 2026): run one after the other, in the order asked.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PydanticDatingAgent:
    def __init__(self, settings: AISettings, record: RecordUsage | None = None) -> None:
        self._settings = settings
        self._record = record
        self._agent: Agent[_Deps, str] = build_agent(
            settings, name="dating", instructions=_instructions(), deps_type=_Deps, output_type=str
        )
        _register(self._agent)
        # The same voice and knowledge, no tools: idia writes first.
        self._writer: Agent[None, str] = build_agent(
            settings,
            name="dating-notice",
            instructions=f"{_WRITES_FIRST}\n\n{_instructions()}",
            deps_type=type(None),
            output_type=str,
        )

    async def write(self, situation: DatingSituation, what: str) -> str | None:
        run = await run_agent(
            self._writer,
            f"{_situation(situation)}\n\nCe qu'idia doit lui dire maintenant : {what}",
            deps=None,
            name="dating-notice",
            model=self._settings.default_model,
            record=self._record,
        )
        if run is None:
            return None
        return " ".join(str(run.output).split()) or None

    async def conduct(self, situation: DatingSituation, actions: DatingActions) -> str | None:
        run = await run_agent(
            self._agent,
            _situation(situation),
            deps=_Deps(actions),
            name="dating",
            model=self._settings.default_model,
            record=self._record,
        )
        if run is None:
            return None
        return " ".join(str(run.output).split()) or None


def _register(agent: Agent[_Deps, str]) -> None:
    @agent.tool
    async def answer_proposal(
        ctx: RunContext[_Deps], liked: bool, member_words: str, reason: str | None = None
    ) -> dict[str, Any]:
        """Record his yes (liked true) or no (false) to the person proposed.

        Args:
            liked: true for a yes, false for a no.
            member_words: his exact words saying it, copied from his message.
            reason: why, in his words, if he says it.
        """
        async with ctx.deps.lock:
            return await ctx.deps.actions.answer_proposal(liked, member_words, reason)

    @agent.tool
    async def answer_question(
        ctx: RunContext[_Deps], continues: bool, member_words: str
    ) -> dict[str, Any]:
        """Whether he still goes on, told what the other prefers; his exact words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.answer_question(continues, member_words)

    @agent.tool
    async def give_reason(ctx: RunContext[_Deps], reason: str) -> dict[str, Any]:
        """Why he turned down the last person refused, in his words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.give_reason(reason)

    @agent.tool
    async def next_person(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """Ask the matchmaker for the next person and show them."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.next_person()

    @agent.tool
    async def show_photo(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """Send the photo of the person proposed again."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.show_photo()

    @agent.tool
    async def add_wishes(
        ctx: RunContext[_Deps],
        wishes: str | None = None,
        age_min: int | None = None,
        age_max: int | None = None,
        age_near: int | None = None,
    ) -> dict[str, Any]:
        """What he wants or avoids in the other.

        Args:
            wishes: in his words.
            age_min: a limit he sets: the youngest he accepts (« 26 ans minimum »).
            age_max: a limit he sets: the oldest he accepts (« pas plus de 30 ans »).
            age_near: an age he asks for (« celle de 18 ans », « une fille de 20 ans »):
                the nearest age comes first, never a limit.
        """
        async with ctx.deps.lock:
            return await ctx.deps.actions.add_wishes(wishes, age_min, age_max, age_near)

    @agent.tool
    async def set_looking(ctx: RunContext[_Deps], places: list[str]) -> dict[str, Any]:
        """Where to look: QUARTIER, VILLE, PAYS, ETRANGER or PEU_IMPORTE."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.set_looking(places)

    @agent.tool
    async def stop_proposals(ctx: RunContext[_Deps], member_words: str) -> dict[str, Any]:
        """Send him no more profiles, his own kept; member_words = his exact words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.stop_proposals(member_words)

    @agent.tool
    async def withdraw(ctx: RunContext[_Deps], member_words: str) -> dict[str, Any]:
        """Delete his profile, as he plainly asked; member_words = his exact words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.withdraw(member_words)

    @agent.tool
    async def send_sticker(ctx: RunContext[_Deps], sticker_id: str) -> dict[str, Any]:
        """Send one of the stickers listed, after your reply."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.send_sticker(sticker_id)


def _situation(situation: DatingSituation) -> str:
    who = situation.member or "le membre"
    lines = "\n".join(
        f"{who if line.speaker == 'member' else 'idia'} : {line.text}"
        for line in situation.thread
    )
    answers = "\n".join(f"- {answer}" for answer in situation.answers) or "(aucune)"
    language = "anglais" if situation.language == "en" else "français"
    asked = (
        f"Question posée avant de transmettre son oui : {situation.asked}\n"
        if situation.asked
        else ""
    )
    # Said last, next to the message: placed earlier, « Vous avez quelqu'un
    # pour moi ? » was still answered « tu » (check of 2 Dec 2026).
    register = {"vous": ", en le vouvoyant", "tu": ", en le tutoyant"}.get(
        situation.register or "", ""
    )
    return (
        f"Profil de {who} : {situation.profile}\n"
        f"Personne proposée, qui attend sa réponse : {situation.proposed or 'personne'}\n"
        f"Ses réponses en tout : {situation.given[0]} oui, {situation.given[1]} non\n"
        f"Les plus récentes seulement :\n{answers}\n"
        f"Dernière personne refusée : {situation.last_refused or 'aucune'}\n"
        f"Où il en est : {situation.standing or 'rien en cours'}\n"
        f"Qui reste à lui proposer : {situation.left}\n"
        f"{asked}"
        f"\nDerniers échanges :\n{lines or '(aucun)'}\n\n"
        f"Nouveau message de {who} :\n{situation.message or '(aucun : idia écrit de lui-même)'}\n\n"
        f"Ta réponse : en {language}{register}."
    )
