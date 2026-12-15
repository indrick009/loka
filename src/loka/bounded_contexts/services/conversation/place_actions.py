"""The places agent's tool: search idia's own base, report facts (step 5).

What it found is all idia may propose; when nothing matches, it says so
honestly and invites the member to share a place he knows (step 6 records it).
"""

from __future__ import annotations

from typing import Any

from loka.bounded_contexts.services.domain.place_store import PlacesStore
from loka.bounded_contexts.services.domain.places import FoundPlace, words_of
from loka.shared.domain.knowledge import market

# Places proposed at most in one answer.
SHOWN = 3
INVITE = (
    "invite-le, en une phrase, à revenir te raconter son expérience d'un lieu qu'il "
    "connaît ou va découvrir, avec sa localisation si possible, pour aider le suivant"
)
INVITE_AFTER = (
    "invite-le, en une phrase, à revenir te raconter son expérience après sa visite, "
    "pour aider le suivant"
)


class PlaceActions:
    def __init__(self, store: PlacesStore, *, known_city: str | None) -> None:
        self._store = store
        self._known_city = known_city
        self.found: list[FoundPlace] | None = None
        self.city: str | None = None
        self.done: list[str] = []
        self.refused: list[str] = []
        # The message is for another service: the pipeline reads it again.
        self.handed_back = False

    async def other_service(self) -> dict[str, Any]:
        self.handed_back = True
        self.done.append("other_service")
        return {"fait": True, "ce_qui_est_fait": "message rendu à idia", "a_dire": "rien"}

    async def search(self, what: list[str], city: str | None) -> dict[str, Any]:
        words = words_of(" ".join(what or []))
        if not words:
            return self._refuse("ce qu'il cherche n'est pas dit : demande-le-lui")
        if city and city.strip():
            resolved = market.resolve_city(city)
            if resolved is None:
                # Never another city in its place: he asked for this one.
                return self._refuse(f"« {city} » n'est pas une ville que je connais")
        else:
            resolved = self._known_city
        if resolved is None:
            return self._refuse("ville inconnue : demande-lui dans quelle ville")
        self.city = resolved
        self.found = await self._store.search_places(city=resolved, words=words, limit=SHOWN)
        self.done.append("search")
        if not self.found:
            return {
                "fait": True,
                "trouvés": [],
                "a_dire": (
                    f"dis honnêtement que tu n'as encore aucun lieu de ce genre à {resolved} "
                    "dans ta base ; ne cite AUCUN lieu de ta mémoire ; " + INVITE
                ),
            }
        return {
            "fait": True,
            "trouvés": [describe(found) for found in self.found],
            "a_dire": (
                "propose ces lieux, seulement ceux-là, avec ce qu'en disent les membres, "
                "sans rien inventer (ni prix, ni horaires, ni adresse qui n'est pas là) ; "
                + INVITE_AFTER
            ),
        }

    def _refuse(self, why: str) -> dict[str, Any]:
        self.refused.append("search")
        return {"fait": False, "pourquoi": why}


def describe(found: FoundPlace) -> str:
    """A place as the agent is told it: facts, never a sentence."""
    place = found.place
    where = f"{place.neighbourhood}, {place.city}" if place.neighbourhood else place.city
    mark = (
        f"note {found.rating}/5 sur {found.reviews} avis"
        if found.rating is not None
        else f"{found.reviews} avis" if found.reviews else "aucun avis encore"
    )
    said = " ; ".join(f"« {text} »" for text in found.said)
    about = f" ; {place.about}" if place.about else ""
    return f"{place.name} ({place.kind}, {where}){about} ; {mark}" + (
        f" ; les membres disent : {said}" if said else ""
    )
