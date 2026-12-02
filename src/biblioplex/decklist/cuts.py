"""Cut suggestions for a deck over 100: free cuts, slot surplus, ranked candidates.

Pure and DB-free like ``evaluate.py``; ``POST /decks/cuts`` gathers the inputs.
A positive score pushes a card toward the cut; reasons carry their weight.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .legality import Violation

_COMMANDER_DECK_SIZE = 100
_FREE_CUT_REASONS = ("over_max_copies", "color_identity", "not_legal")
_SLOT_NAMES = {
    "ramp": "ramp",
    "card_advantage": "draw",
    "targeted_disrupt": "removal",
    "mass_disrupt": "wipe",
    "plan": "plan",
}

# ponytail: hand-tuned integer weights; replace with learned weights if real cut
# history ever exists to fit against.
_W_SURPLUS = 2
_W_CURVE = 1
_W_NO_ROLE = 2
_W_NOT_OWNED = 2
_W_MULTI_ROLE = -2
_W_COMBO = -5
_W_SYNERGY_CAP = 3


def _curve_key(cmc: float | None) -> str | None:
    mv = int(cmc or 0)
    if mv <= 0:
        return None
    return "6+" if mv >= 6 else str(mv)


def _free_cuts(
    cards: list[dict[str, Any]],
    violations: Iterable[Violation],
    commander_ci: list[str] | None,
) -> list[dict[str, Any]]:
    qty = {c["name"].lower(): c["qty"] for c in cards}
    flags = [
        {
            "name": v.card,
            "reason": v.reason,
            "detail": v.detail,
            "cut": qty.get(v.card.lower(), 1) - 1
            if v.reason == "over_max_copies"
            else qty.get(v.card.lower(), 1),
        }
        for v in violations
        if v.reason in _FREE_CUT_REASONS
    ]
    if commander_ci is not None:
        usable = set(commander_ci) | {"C"}
        for c in cards:
            made = set(c.get("produced_mana") or [])
            if c["is_land"] and made and not made & usable:
                flags.append(
                    {
                        "name": c["name"],
                        "reason": "no_usable_mana",
                        "detail": "makes no mana your commander allows",
                        "cut": c["qty"],
                    }
                )
    return flags


def _reasons(
    card: dict[str, Any],
    over_slots: dict[str, int],
    curve_deltas: dict[str, int],
    combo_names: set[str],
    missing: set[str],
    commander_tags: dict[str, int],
) -> list[dict[str, Any]]:
    key = card["name"].lower()
    labels = card["labels"]
    out: list[dict[str, Any]] = []
    for lab in labels:
        if lab in over_slots:
            out.append(
                {
                    "code": "surplus",
                    "text": f"{_SLOT_NAMES.get(lab, lab)} +{over_slots[lab]}",
                    "weight": _W_SURPLUS,
                }
            )
    bucket = _curve_key(card.get("cmc"))
    if bucket and curve_deltas.get(bucket, 0) > 0:
        out.append(
            {"code": "curve", "text": f"MV {bucket} +{curve_deltas[bucket]}", "weight": _W_CURVE}
        )
    if not labels:
        out.append({"code": "no_role", "text": "no role", "weight": _W_NO_ROLE})
    elif len(labels) >= 2:
        out.append({"code": "multi_role", "text": f"{len(labels)} roles", "weight": _W_MULTI_ROLE})
    if key in combo_names:
        out.append({"code": "combo", "text": "combo piece", "weight": _W_COMBO})
    shared = commander_tags.get(key, 0)
    if shared:
        out.append(
            {"code": "synergy", "text": "fits commander", "weight": -min(shared, _W_SYNERGY_CAP)}
        )
    if key in missing:
        out.append({"code": "not_owned", "text": "not owned", "weight": _W_NOT_OWNED})
    return out


def suggest_cuts(
    *,
    cards: list[dict[str, Any]],
    counts: dict[str, int],
    targets: dict[str, int],
    curve_deltas: dict[str, int],
    commander_ci: list[str] | None,
    violations: Iterable[Violation],
    combo_names: set[str],
    missing: set[str],
    commander_tags: dict[str, int],
    total: int,
) -> dict[str, Any]:
    """Free cuts, slots over target, and nonland cards ranked most-cuttable first.

    ``cards`` excludes the commander; ``combo_names`` / ``missing`` /
    ``commander_tags`` are keyed by lowered name.
    """
    over_slots = {s: counts.get(s, 0) - t for s, t in targets.items() if counts.get(s, 0) > t}
    surplus = [
        {
            "slot": s,
            "count": counts[s],
            "target": targets[s],
            "cards": [c["name"] for c in cards if not c["is_land"] and s in c["labels"]],
        }
        for s in over_slots
    ]
    ranked = []
    for c in cards:
        if c["is_land"]:
            continue
        reasons = _reasons(c, over_slots, curve_deltas, combo_names, missing, commander_tags)
        ranked.append(
            {"name": c["name"], "score": sum(r["weight"] for r in reasons), "reasons": reasons}
        )
    ranked.sort(key=lambda r: (-r["score"], r["name"]))
    return {
        "object": "deck_cuts",
        "total": total,
        "over": max(0, total - _COMMANDER_DECK_SIZE),
        "flags": _free_cuts(cards, violations, commander_ci),
        "surplus": surplus,
        "ranked": ranked,
    }
