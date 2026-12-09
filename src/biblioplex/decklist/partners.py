"""Two-commander pairing rules (CR 702.124, Choose a Background, Doctor's companion).

Rows are duck-typed: ``name``, ``type_line``, ``oracle_search``.
"""

from __future__ import annotations

import re
from typing import Any

_ABILITY_RE = re.compile(
    r"^(?:partner with (?P<with>[^(\n]+?)|partner—(?P<group>[^(\n]+?)"
    r"|(?P<kw>partner|choose a background|doctor's companion))\s*(?:\(|$)",
    re.I | re.M,
)
_BACKGROUND_RE = re.compile(r"^legendary enchantment\b.*— .*\bbackground\b", re.I)
_DOCTOR_RE = re.compile(r"^legendary creature — time lord doctor$", re.I)


def pair_abilities(row: Any) -> set[str]:
    """`partner` / `with:<name>` / `group:<name>` / `background` / `doctor's companion`."""
    out = set()
    for m in _ABILITY_RE.finditer(getattr(row, "oracle_search", None) or ""):
        if m["with"]:
            out.add("with:" + m["with"].strip().lower())
        elif m["group"]:
            out.add("group:" + m["group"].strip().lower())
        else:
            out.add(m["kw"].lower().removeprefix("choose a "))
    return out


def _one_way(a: Any, b: Any) -> bool:
    type_b = (getattr(b, "type_line", None) or "").strip()
    abilities_b = pair_abilities(b)
    for ability in pair_abilities(a):
        if ability == "background":
            ok = bool(_BACKGROUND_RE.match(type_b))
        elif ability == "doctor's companion":
            ok = bool(_DOCTOR_RE.match(type_b))
        elif ability.startswith("with:"):
            ok = ability[5:] == b.name.lower()
        else:
            ok = ability in abilities_b
        if ok:
            return True
    return False


def can_pair(a: Any, b: Any) -> bool:
    """True when `a` and `b` may be a deck's two commanders."""
    return a.name.lower() != b.name.lower() and (_one_way(a, b) or _one_way(b, a))
