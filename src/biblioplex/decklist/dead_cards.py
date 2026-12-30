"""Cards that do nothing in a deck: the one rule suggestions and Cut share. Pure."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence

DEAD_TEXT = {
    "no_usable_mana": "makes no mana here",
    "no_land_to_find": "finds no land here",
    "no_spell_to_discount": "discounts nothing here",
}

# Mana read off the deck's own colours: a colourless deck has none to read.
_OWN_COLOR_MANA_RE = re.compile(
    r"in your commander's color identity|among legendary creatures and planeswalkers you control"
    r"|devotion to that color|color of a card in your graveyard|for each colored mana symbol"
    r"|any of the exiled card's colors",
    re.I,
)
_SEARCH_RE = re.compile(r"search your library for ([^.]*?\bcards?\b(?: or [^.,]*\bcard\b)?)", re.I)
_BASIC_RE = re.compile(r"(?:an?|up to \w+|\w+) basic land cards?", re.I)
_DISCOUNT_RE = re.compile(
    r"(white|blue|black|red|green) spells you cast cost \{\d\} less to cast\.", re.I
)
_ANY_DISCOUNT_RE = re.compile(
    r"((?:\b(?:white|blue|black|red|green) (?:\w+ )?spells(?: and )?)+) you cast cost \{\d\} less",
    re.I,
)
_COLOR_OF_NAME = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G"}
_COLOR_OF_TYPE = {"plains": "W", "island": "U", "swamp": "B", "mountain": "R", "forest": "G"}
# A body or an equipment still does its job when the search finds nothing.
_OTHER_JOB_RE = re.compile(r"\b(creature|equipment|vehicle)\b", re.I)


def _type_colors(target: str) -> set[str]:
    return {c for word, c in _COLOR_OF_TYPE.items() if re.search(rf"\b{word}\b", target, re.I)}


def land_search_colors(text: str) -> set[str]:
    """Colours of the lands this text can search for; a plain basic can be any of them."""
    targets = _SEARCH_RE.findall(text)
    if any(_BASIC_RE.fullmatch(t) for t in targets):
        return set(_COLOR_OF_TYPE.values())
    return {c for t in targets for c in _type_colors(t)}


def _finds_a_land(target: str, ci: Collection[str], has_wastes: bool) -> bool:
    if _BASIC_RE.fullmatch(target):
        return bool(ci) or has_wastes
    colors = _type_colors(target)
    return not colors or bool(colors & set(ci))


def finds_nothing(text: str, ci: Collection[str], has_wastes: bool) -> bool:
    """The text searches for lands, and this deck can run none of them."""
    targets = _SEARCH_RE.findall(text)
    return bool(targets) and not any(_finds_a_land(t, ci, has_wastes) for t in targets)


def discounts_other_colors(text: str, ci: Collection[str] | None) -> bool:
    """Every spell this card makes cheaper has a colour the deck cannot play."""
    found = [w.lower() for m in _ANY_DISCOUNT_RE.findall(text) for w in m.split()]
    colors = {_COLOR_OF_NAME[w] for w in found if w in _COLOR_OF_NAME}
    return ci is not None and bool(colors) and not colors & set(ci)


def dead_code(
    type_line: str,
    text: str,
    *,
    produced: Sequence[str] | None,
    labels: Sequence[str],
    ci: Collection[str] | None,
    has_wastes: bool,
) -> str:
    """A ``DEAD_TEXT`` key, or "" for a card that works. ``ci`` None: no commander to judge by."""
    if ci is None:
        return ""
    if not ci and produced and "C" not in produced and _OWN_COLOR_MANA_RE.search(text):
        return "no_usable_mana"
    discount = _DISCOUNT_RE.fullmatch(text.strip())
    if discount and _COLOR_OF_NAME[discount[1].lower()] not in ci:
        return "no_spell_to_discount"
    only_ramp = list(labels) == ["ramp"] and not _OTHER_JOB_RE.search(type_line)
    colored = set(produced or ()) - {"C"}
    pays = colored or (produced and not ("Land" in type_line and ci))
    if pays or not ("Land" in type_line or only_ramp):
        return ""
    return "no_land_to_find" if finds_nothing(text, ci, has_wastes) else ""
