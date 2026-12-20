"""Recommendations for a deck: a deterministic 0-100 score, grouped into three sections.

Pure; ``POST /decks/recommendations`` gathers candidates and hands them here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from .cuts import _curve_key

# ponytail: hand-set weights (sum 100); tune against real builds if they mislead.
WEIGHTS = {"synergy": 35, "likeness": 30, "fit": 20, "popularity": 15}
TRIGGER_BOOST = 0.3  # synergy added for a card that sets off the commander's cast trigger
LIKENESS_FULL = 4.0  # summed similarity to deck spells that counts as a full match
FIT_SPAN = 2  # stat_fit clamps to [-2, 2]


@dataclass(frozen=True)
class Candidate:
    id: str
    name: str
    labels: Sequence[str]
    cmc: float | None
    edhrec_rank: int | None
    synergy: float  # shared-tag weight relative to the commander's own
    likeness: float  # summed similarity to the deck's spells
    tags: Sequence[str] = field(default_factory=list)  # shared tags, rarest first
    seeds: Sequence[str] = field(default_factory=list)  # deck spells it is near, nearest first
    staple: bool = False  # among the best EDHREC ranks that match the filter
    favorite: bool = False  # marked by the user; filed first whatever its signals
    triggers: bool | None = None  # sets off the commander's cast trigger; None: it has none


def similar_reason(seed_names: Sequence[str]) -> str:
    head = ", ".join(seed_names[:2])
    more = len(seed_names) - 2
    return f"like {head}" + (f" +{more}" if more > 0 else "")


def tags_reason(tags_rarest_first: Sequence[str]) -> str:
    return tags_rarest_first[0].replace("-", " ") if tags_rarest_first else ""


def _with_trigger(c: Candidate) -> Candidate:
    """Boost a card that triggers the commander; a cast-trigger tag alone earns a miss nothing."""
    if c.triggers:
        return replace(c, synergy=c.synergy + TRIGGER_BOOST)
    if c.triggers is None:
        return c
    tags = [t for t in c.tags if "cast trigger" not in t]
    return replace(c, tags=tags, synergy=c.synergy if tags else 0.0)


def stat_fit(
    labels: Sequence[str],
    cmc: float | None,
    deltas: Mapping[str, int],
    curve_deltas: Mapping[str, int],
) -> int:
    """+1 per short slot or curve bucket the card fills, -1 per surplus it adds to."""
    keys = [deltas.get(label, 0) for label in labels]
    bucket = _curve_key(cmc)
    if bucket is not None:
        keys.append(curve_deltas.get(bucket, 0))
    return sum((d < 0) - (d > 0) for d in keys)


def score_parts(
    c: Candidate, deltas: Mapping[str, int], curve_deltas: Mapping[str, int], max_rank: int
) -> dict[str, float]:
    fit = max(-FIT_SPAN, min(FIT_SPAN, stat_fit(c.labels, c.cmc, deltas, curve_deltas)))
    pop = 1 - (c.edhrec_rank - 1) / max_rank if c.edhrec_rank and max_rank else 0.0
    return {
        "synergy": round(min(1.0, c.synergy), 2),
        "likeness": round(min(1.0, c.likeness / LIKENESS_FULL), 2),
        "fit": round((fit + FIT_SPAN) / (2 * FIT_SPAN), 2),
        "popularity": round(max(0.0, pop), 2),
    }


def rank_sections(
    candidates: Sequence[Candidate],
    deltas: Mapping[str, int],
    curve_deltas: Mapping[str, int],
    *,
    max_rank: int,
    limit: int,
) -> list[dict[str, Any]]:
    """Score every candidate, file it under its stronger signal, best first.

    Favorites lead, whatever their signals; otherwise a card with no synergy
    or likeness shows only if it is a staple."""
    buckets: dict[str, list[tuple[int, str, dict[str, Any]]]] = {
        "favorites": [], "commander": [], "similar": [], "staples": []
    }
    for c in map(_with_trigger, candidates):
        parts = score_parts(c, deltas, curve_deltas, max_rank)
        score = round(sum(WEIGHTS[k] * v for k, v in parts.items()))
        if c.synergy and c.synergy >= c.likeness / LIKENESS_FULL:
            fallback = "triggers commander" if c.triggers else ""
            key, reason = "commander", tags_reason(c.tags) or fallback
        elif c.likeness:
            key, reason = "similar", similar_reason(c.seeds)
        elif c.staple or c.favorite:
            key, reason = "staples", ""
        else:
            continue
        if c.favorite:
            key = "favorites"
        card = {"id": c.id, "score": score, "score_parts": parts, "reason": reason}
        buckets[key].append((-score, c.name, card))
    return [
        {"key": key, "cards": [row[2] for row in sorted(rows, key=lambda r: r[:2])[:limit]]}
        for key, rows in buckets.items()
    ]
