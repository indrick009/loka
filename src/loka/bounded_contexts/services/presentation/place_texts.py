"""What idia says about places without a model (decision of 4 Dec 2026, step 5).

A last resort: the list of places found is exact copy; the rest is content
for the voice, in the member's register.
"""

from __future__ import annotations

from loka.bounded_contexts.services.domain.places import FoundPlace


def _fr(language: str) -> bool:
    return not language.startswith("en")


def found(places: list[FoundPlace], language: str) -> str:
    lines = []
    for index, item in enumerate(places, start=1):
        place = item.place
        where = place.neighbourhood or place.city
        mark = f" — {item.rating}/5 ({item.reviews} avis)" if item.rating is not None else ""
        said = f"\n   « {item.said[0]} »" if item.said else ""
        lines.append(f"{index}. *{place.name}* — {place.kind}, {where}{mark}{said}")
    if _fr(language):
        head = "Voici ce que les membres d'idia ont partagé :"
        tail = "Après ta visite, raconte-moi comment c'était : ça aide le suivant."
    else:
        head = "Here is what idia members shared:"
        tail = "After your visit, tell me how it was: it helps the next person."
    return f"{head}\n" + "\n".join(lines) + f"\n\n{tail}"


def nothing_yet(city: str, language: str) -> str:
    if _fr(language):
        return (
            f"Je n'ai encore aucun lieu de ce genre à {city} dans ma base. Si tu en "
            "connais un ou en découvres un, raconte-moi ton expérience et envoie sa "
            "localisation : ça aidera le suivant."
        )
    return (
        f"I have no place like that in {city} in my base yet. If you know or find "
        "one, tell me about it and send its location: it will help the next person."
    )


def ask_city_or_need(language: str) -> str:
    if _fr(language):
        return "Dis-moi quel genre de lieu tu cherches, et dans quelle ville."
    return "Tell me what kind of place you are looking for, and in which city."
