"""Cards that work with a commander's trigger without sharing a tag with it. Pure.

A landfall commander shares "landfall" with other payoffs, never with the ramp
spells that set it off. Cards that copy a trigger share nothing at all.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Lift:
    boost: float  # synergy added to a card carrying any of ``tags``
    reason: str
    tags: tuple[str, ...]


# ponytail: hand-picked pairs; add one when a commander's advice proves blind to its fuel.
_FEEDS = {
    "landfall": (
        "landfall", 0.3, ("land-ramp", "extra-land", "tutor-land-to-battlefield", "fetchland")
    ),
    "lifegain-matters": ("lifegain", 0.2, ("repeatable-lifegain",)),
    "sacrifice-matters": ("sacrifice", 0.2, ("repeatable-sacrifice-outlet",)),
    "synergy-token-creature": ("tokens", 0.2, ("repeatable-creature-tokens",)),
    "self-discard-matters": ("discard", 0.2, ("discard-outlet",)),
    "cards-in-graveyard-matter": ("graveyard", 0.2, ("mill-self",)),
    "reanimate-creature": ("reanimation", 0.2, ("tutor-to-graveyard",)),
}
_PAYOFF_EXTRA = 0.1  # a card with the same trigger beats one that only feeds it

COPY_BOOST = 0.2
COPY_REASON = "copies its trigger"
# Only copiers with no condition on the source; the rest help some commanders and not others.
COPIES_TRIGGER_RE = (
    r"copy target (activated or )?triggered ability you control(?! from)|"
    r"triggered ability of (a permanent|a legendary creature|another creature) you control"
    r"( of the chosen type)? triggers"
)
_REPEATS_RE = re.compile(r"\b(whenever|at the beginning of)\b", re.I)


def lifts_for(commander_tags: Collection[str]) -> list[Lift]:
    """Cards sharing these commanders' triggers, then cards feeding them, strongest first."""
    out = []
    for tag, (name, boost, feeders) in _FEEDS.items():
        if tag in commander_tags:
            out += [
                Lift(round(boost + _PAYOFF_EXTRA, 2), name, (tag,)),
                Lift(boost, f"feeds {name}", feeders),
            ]
    return sorted(out, key=lambda x: -x.boost)


def has_repeating_trigger(oracle_texts: Iterable[str | None]) -> bool:
    return any(text and _REPEATS_RE.search(text) for text in oracle_texts)
