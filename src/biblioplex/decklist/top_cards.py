"""Top cards for a deck: three ranked sections, each card listed once.

Pure; ``POST /decks/top-cards`` runs the queries and hands rows here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .cuts import _curve_key

Ranked = Sequence[tuple[dict[str, Any], str]]


def similar_reason(seed_names: Sequence[str]) -> str:
    head = ", ".join(seed_names[:2])
    more = len(seed_names) - 2
    return f"like {head}" + (f" +{more}" if more > 0 else "")


def tags_reason(tags_rarest_first: Sequence[str]) -> str:
    return tags_rarest_first[0].replace("-", " ") if tags_rarest_first else ""


def stat_fit(
    card: Mapping[str, Any], deltas: Mapping[str, int], curve_deltas: Mapping[str, int]
) -> int:
    """+1 per short slot or curve bucket the card fills, -1 per surplus it adds to."""
    keys = [deltas.get(label, 0) for label in card.get("predicted_labels") or []]
    bucket = _curve_key(card.get("cmc"))
    if bucket is not None:
        keys.append(curve_deltas.get(bucket, 0))
    return sum((d < 0) - (d > 0) for d in keys)


def by_fit(ranked: Ranked, deltas: Mapping[str, int], curve_deltas: Mapping[str, int]) -> Ranked:
    # ponytail: fit only reorders the over-fetched pool, so a weak-synergy card
    # never outranks the query's top picks by more than the pool size.
    return sorted(ranked, key=lambda pair: -stat_fit(pair[0], deltas, curve_deltas))


def assemble_sections(
    *, commander: Ranked, similar: Ranked, staples: Ranked, limit: int
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    sections = []
    for key, ranked in (("commander", commander), ("similar", similar), ("staples", staples)):
        cards: list[dict[str, Any]] = []
        for card, reason in ranked:
            if len(cards) == limit:
                break
            if card["id"] in seen:
                continue
            seen.add(card["id"])
            cards.append({**card, "reason": reason})
        sections.append({"key": key, "cards": cards})
    return sections
