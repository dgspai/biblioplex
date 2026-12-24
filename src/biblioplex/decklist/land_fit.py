"""How well a land serves a deck, on the same 0-1 scale as a spell's synergy. Pure."""

from __future__ import annotations

import re
from collections.abc import Collection

from .dead_cards import land_search_colors

_COLORS = 0.6
_SPEED = 0.2
_EXTRA = 0.2  # themes and shared tags, which are all a spell is judged on
_ETB = {"untapped": 1.0, "conditional": 0.75, "tapped": 0.0}
_FINDS_TAPPED_RE = re.compile(r"onto the battlefield tapped", re.I)
_PAID_COLOR_RE = re.compile(r"\{\d\}, \{T\}[^:\n]*: Add one mana of any", re.I)
_RESTRICTED_RE = re.compile(r"spend this mana only", re.I)
_HALF = 0.5


def land_synergy(
    text: str,
    etb: str,
    produced: Collection[str] | None,
    ci: Collection[str] | None,
    *,
    extra: float,
    typal: bool,
) -> float:
    """Colours of the deck it makes, then how it enters, then ``extra`` (a spell's synergy).

    ``typal`` says the deck is built on a creature type, so mana for only that type is real mana.
    """
    want = set("WUBRG" if ci is None else ci)
    speed = _ETB[etb]
    makes = set(produced or ())
    if not makes and (found := land_search_colors(text)):
        makes = found
        speed = 0.0 if _FINDS_TAPPED_RE.search(text) else speed
    colors = len(makes & want) / len(want) if want else 1.0
    of_type = typal and "chosen type" in text
    if _PAID_COLOR_RE.search(text) or (_RESTRICTED_RE.search(text) and not of_type):
        colors *= _HALF
    return _COLORS * colors + _SPEED * speed + _EXTRA * min(1.0, extra)
