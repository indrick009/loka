"""How members here speak, and the stickers idia may answer with.

Both files are kept by the product owner and grow as conversations teach new
words (decision of 29 Nov 2026): ``data/cameroon_expressions.json`` is a guide
for the model, never a keyword list — the context decides (« les gos » are
girls, not « aller »); ``data/stickers.json`` the admin's stickers, each with
when it fits.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

_DATA = Path(__file__).with_name("data")


def _load(name: str) -> dict[str, Any]:
    try:
        loaded: dict[str, Any] = json.loads((_DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded


@cache
def expressions_guide() -> str:
    """One line per expression, « terme : sens », duplicates once."""
    seen: dict[str, str] = {}
    for category in _load("cameroon_expressions.json").get("categories", []):
        for item in category.get("expressions", []):
            term, meaning = str(item.get("term", "")).strip(), str(item.get("meaning", ""))
            if term and term.lower() not in seen:
                seen[term.lower()] = f"{term} : {meaning}"
    return "\n".join(seen.values())


@cache
def stickers() -> dict[str, str]:
    """Sticker id → when it fits."""
    return {
        str(item["id"]): f"{item.get('meaning', '')} — {item.get('use_when', '')}"
        for item in _load("stickers.json").get("stickers", [])
        if item.get("id")
    }


STICKER_PREFIX = "stickers/admin/"
