"""Cards that work with a commander's trigger without sharing a tag with it. Pure.

A landfall commander shares "landfall" with other payoffs, never with the ramp
spells that set it off. Cards that copy a trigger share nothing at all.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Feeder:
    reason: str
    boost: float  # synergy added to a card that feeds the trigger
    tags: tuple[str, ...]  # a card with any of these feeds it


# ponytail: hand-picked pairs; add one when a commander's advice proves blind to its fuel.
_BY_TRIGGER = {
    "landfall": Feeder(
        "feeds landfall", 0.4, ("land-ramp", "extra-land", "tutor-land-to-battlefield", "fetchland")
    ),
    "lifegain-matters": Feeder("feeds lifegain", 0.25, ("repeatable-lifegain",)),
    "sacrifice-matters": Feeder("feeds sacrifice", 0.25, ("repeatable-sacrifice-outlet",)),
    "synergy-token-creature": Feeder("feeds tokens", 0.25, ("repeatable-creature-tokens",)),
    "self-discard-matters": Feeder("feeds discard", 0.25, ("discard-outlet",)),
    "cards-in-graveyard-matter": Feeder("feeds graveyard", 0.25, ("mill-self",)),
}

COPY_BOOST = 0.25
COPY_REASON = "copies its trigger"
# Only copiers with no condition on the source; the rest help some commanders and not others.
COPIES_TRIGGER_RE = (
    r"copy target (activated or )?triggered ability you control(?! from)|"
    r"triggered ability of (a permanent|a legendary creature|another creature) you control"
    r"( of the chosen type)? triggers"
)
_REPEATS_RE = re.compile(r"\b(whenever|at the beginning of)\b", re.I)


def feeders_for(commander_tags: Collection[str]) -> list[Feeder]:
    """What feeds these commanders' triggers, strongest first."""
    return sorted(
        (f for tag, f in _BY_TRIGGER.items() if tag in commander_tags), key=lambda f: -f.boost
    )


def has_repeating_trigger(oracle_texts: Iterable[str | None]) -> bool:
    return any(text and _REPEATS_RE.search(text) for text in oracle_texts)
