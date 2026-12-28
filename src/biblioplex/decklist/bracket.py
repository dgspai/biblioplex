"""WOTC Commander bracket estimate: a small ladder over signal counts.

A rough heuristic, not a ruling; signals and thresholds are described in
``docs/deck-bracket.md``. ``POST /decks/bracket`` counts the signals.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

SIGNALS = ("game_changers", "fast_mana", "mld", "tutors", "extra_turns")
_NOUNS = {
    "combos": "combo",
    "game_changers": "game changer",
    "mld": "mass land denial card",
    "fast_mana": "fast mana card",
    "tutors": "tutor",
    "extra_turns": "extra turn card",
}
# (bracket, {signal: minimum}, all must hold?) - first match wins.
_LADDER: tuple[tuple[int, dict[str, int], bool], ...] = (
    (5, {"combos": 1, "fast_mana": 3}, True),
    (4, {"combos": 1, "game_changers": 4, "mld": 1}, False),
    (3, {"game_changers": 1, "fast_mana": 2, "tutors": 3, "extra_turns": 1}, False),
    (2, {"tutors": 1, "fast_mana": 1}, False),
)


def game_changer_limit(target: int | None) -> int | None:
    """How many game changers a deck may run and stay in its target bracket; None for any."""
    if target is None:
        return None
    over = [least["game_changers"] for rung, least, _ in _LADDER
            if rung > target and "game_changers" in least]
    return min(over) - 1 if over else None


@dataclass(frozen=True)
class BracketEstimate:
    bracket: int
    signals: dict[str, int]
    notes: list[str] = field(default_factory=list)


def estimate_bracket(
    counts: Mapping[str, int], combos: int, *, combos_enabled: bool = True
) -> BracketEstimate:
    """The first ladder rung the deck reaches, with the signals that put it there."""
    signals = {**{s: counts.get(s, 0) for s in SIGNALS}, "combos": combos}
    bracket, notes = 1, []
    for rung, minimums, need_all in _LADDER:
        met = [s for s, least in minimums.items() if signals[s] >= least]
        if len(met) == len(minimums) if need_all else met:
            bracket = rung
            notes = [f"{signals[s]} {_NOUNS[s]}{'' if signals[s] == 1 else 's'}" for s in met]
            break
    if not combos_enabled and bracket <= 3:
        notes.append(
            "combos signal disabled — set COMBOS_SOURCE_URL to enable bracket 4/5 detection"
        )
    return BracketEstimate(bracket=bracket, signals=signals, notes=notes)
