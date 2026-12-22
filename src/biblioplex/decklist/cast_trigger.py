"""Which cards set off a commander's "Whenever you cast a ... spell" trigger.

Pure; rows are plain oracle text and ``(type_line, mana value)`` pairs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

CardTest = Callable[[str, float | None], bool]

_TRIGGER_RE = re.compile(
    r"whenever you cast an? ([a-z ]*?)\s*spell"
    r"(?: with (?:mana value|converted mana cost) (\d+) or (greater|less))?",
    re.I,
)
# Conditions that need more than the type line to check.
_UNSUPPORTED = {"multicolored", "colorless", "white", "blue", "black", "red", "green"}
_HISTORIC = ("legendary", "artifact", "saga")


def _kind_test(word: str) -> CardTest | None:
    if word in _UNSUPPORTED:
        return None
    if word == "historic":
        return lambda tl, _: any(h in tl.lower() for h in _HISTORIC)
    if word.startswith("non"):
        return lambda tl, _: word[3:] not in tl.lower()
    return lambda tl, _: word in tl.lower()


def kinds_test(kinds: str, bound: str | None = None, side: str | None = None) -> CardTest | None:
    """Nonland cards of any listed kind ("instant or sorcery"), within a mana value bound.

    None when a kind needs more than the type line.
    """
    words = re.split(r"[\s,]+(?:and/or|and|or)\s+|\s*,\s*", kinds.strip())
    tests = [_kind_test(w) for w in words if w]
    if None in tests:
        return None
    mv = int(bound) if bound else None

    def test(type_line: str, cmc: float | None) -> bool:
        if "land" in type_line.lower():
            return False
        if mv is not None and not ((cmc or 0) >= mv if side == "greater" else (cmc or 0) <= mv):
            return False
        return not tests or any(k(type_line, cmc) for k in tests if k)

    return test


def _one(text: str) -> CardTest | None:
    m = _TRIGGER_RE.search(text)
    return kinds_test(m[1].lower(), m[2], m[3]) if m else None


def cast_trigger(oracle_texts: Iterable[str | None]) -> CardTest | None:
    """Predicate over (type_line, mana value): true if any commander's cast trigger fires.

    None when no commander has a trigger this module can read.
    """
    tests = [t for text in oracle_texts if text and (t := _one(text))]
    if not tests:
        return None
    return lambda tl, cmc: any(t(tl, cmc) for t in tests)
