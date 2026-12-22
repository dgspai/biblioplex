"""What a spell really costs in a deck whose commander discounts it.

Pure; reads "<kind> spells you cast cost {N} less" and Aminatou's miracle grant.
Discounts that depend on the board ("for each ...") are left at the printed cost.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from .cast_trigger import CardTest, kinds_test

SpellCost = Callable[[str, float | None, str | None], float]

_LESS_RE = re.compile(
    r"([^.\n]*?)\bspells you cast(?: with mana value (\d+) or (greater|less))?"
    r" cost \{(\d+)\} less to cast(?! for each| as long as| if )",
    re.I,
)
_MIRACLE_RE = re.compile(
    r"each (.*?) card in your hand has miracle\."
    r" its miracle cost is equal to its mana cost reduced by \{(\d+)\}",
    re.I,
)
_GENERIC_RE = re.compile(r"\{(\d+)\}")


def _discounts(text: str) -> list[tuple[CardTest, int]]:
    found = [
        (kinds_test(m[1].lower().replace("other ", ""), m[2], m[3]), int(m[4]))
        for m in _LESS_RE.finditer(text)
        if "until " not in m[1].lower()
    ]
    found += [(kinds_test(m[1].lower()), int(m[2])) for m in _MIRACLE_RE.finditer(text)]
    return [(test, n) for test, n in found if test]


def spell_cost(commander_texts: Iterable[str | None]) -> SpellCost:
    """``(type_line, mana value, mana cost) -> mana to pay``; only generic mana shrinks."""
    discounts = [d for text in commander_texts if text for d in _discounts(text)]

    def cost(type_line: str, cmc: float | None, mana_cost: str | None) -> float:
        mv = float(cmc or 0)
        off = sum(n for test, n in discounts if test(type_line, mv))
        generic = sum(int(n) for n in _GENERIC_RE.findall((mana_cost or "").split(" // ")[0]))
        return mv - min(off, generic, mv)

    return cost
