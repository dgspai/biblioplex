"""Deck-evaluation tips engine — pure function over a ``/decks/analyze``
payload.

Turns the numeric analysis (slot deltas, curve deltas, land count,
ownership) into a human summary plus a list of guide-driven improvement
tips (``docs/edh-guide.md``). Deterministic and DB-free so it is trivial
to test and reusable by both ``GET /decks/:id/evaluate`` and the builder
wizard's turn-7 step.

Each tip is ``{code, severity, message}``. ``code`` is a stable slug for
clients to pattern-match / sort on; ``severity`` is ``warn`` (a template
gap the guide treats as non-negotiable — lands and the four functional
slots) or ``info`` (curve shaping, plan headroom, ownership).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from biblioplex.classify.rules import TARGETS

# Human labels for the four functional slots whose under-target is a hard
# warning. ``plan`` is the "meat" — light on plan is worth noting but never
# a warning, so it sits out of this map.
_COMMANDER_DECK_SIZE = 100
_SLOT_LABELS: dict[str, str] = {
    "ramp": "ramp",
    "card_advantage": "card advantage",
    "targeted_disrupt": "targeted disruption",
    "mass_disrupt": "mass disruption",
}


_SETTLED_DECK = 20  # nonland cards before the average MV says anything


def land_target(curve: dict[str, int], commander_cmc: float = 0, ramp: int = 0) -> int:
    """Avg nonland MV <2.5 → 34 lands, ≤3.5 → 37, else 39; 37 until the deck takes shape.

    A 5+ MV commander → 40, less one per two ramp cards past the target, down to 36.
    """
    if commander_cmc >= 5:
        return max(36, 40 - max(0, ramp - TARGETS["ramp"]) // 2)
    n = sum(curve.values())
    avg = sum(q * int(mv.rstrip("+")) for mv, q in curve.items()) / n if n >= _SETTLED_DECK else 3
    return 34 if avg < 2.5 else 37 if avg <= 3.5 else 39


def role_targets(lands: int, commanders: int = 1) -> dict[str, int]:
    """TARGETS with ``plan`` as what the lands and the other four roles leave of the deck."""
    fixed = {k: v for k, v in TARGETS.items() if k != "plan"}
    return {**fixed, "plan": max(0, 100 - commanders - lands - sum(fixed.values()))}


def flex_targets(
    targets: Mapping[str, int], counts: Mapping[str, int], themed: Mapping[str, int]
) -> tuple[dict[str, int], set[str]]:
    """Let on-theme cards take a role past its target, out of the room kept for ``plan``.

    ``themed`` counts each role's cards on a deck theme. Returns the new targets
    and the roles that moved; landfall ramp past 12 is the plan, not a surplus.
    """
    out = dict(targets)
    flexed: set[str] = set()
    room = 0
    for role, target in targets.items():
        extra = min(counts.get(role, 0) - target, themed.get(role, 0))
        if role != "plan" and extra > 0:
            out[role] += extra
            flexed.add(role)
            room += extra
    if room and "plan" in out:
        plan = out["plan"]
        out["plan"] = max(plan - room, min(plan, counts.get("plan", 0)))
    return out, flexed


def _curve_peak(curve: dict[str, int]) -> str | None:
    """Bucket carrying the most nonland spells; ties break to lower MV.

    ``None`` when the deck has no nonland cards yet (an empty build).
    """
    order = ("0", "1", "2", "3", "4", "5", "6", "7+")  # ascending MV
    best: str | None = None
    best_n = -1
    for bucket in order:
        n = curve.get(bucket, 0)
        if n > best_n:
            best_n, best = n, bucket
    return best if best_n > 0 else None


_MISSING_SHOWN = 10


def _missing_suffix(missing: list[dict[str, Any]]) -> str:
    if not missing:
        return ""
    names = [
        m["name"] if m["qty_missing"] == 1 else f"{m['qty_missing']} {m['name']}"
        for m in missing[:_MISSING_SHOWN]
    ]
    if len(missing) > _MISSING_SHOWN:
        names.append(f"+{len(missing) - _MISSING_SHOWN} more")
    return f" Missing: {', '.join(names)}."


def evaluate_deck(analysis: dict[str, Any]) -> dict[str, Any]:
    """Summarise + grade an analyze payload against the guide template."""
    counts: dict[str, int] = analysis.get("counts", {})
    targets: dict[str, int] = analysis.get("targets", {})
    deltas: dict[str, int] = analysis.get("deltas", {})
    curve: dict[str, int] = analysis.get("curve", {})
    curve_deltas: dict[str, int] = analysis.get("curve_deltas", {})
    inv = analysis.get("inventory_summary") or {}

    cards: list[dict[str, Any]] = analysis.get("cards", [])

    lands = counts.get("land", 0)
    nonland = sum(curve.values())
    total = nonland + lands
    coverage_pct = inv.get("coverage_pct")
    peak = _curve_peak(curve)
    # Overlap — cards serving 2+ functional slots (§3 "serve multiple
    # masters"), qty-weighted.
    overlap = sum(
        c.get("qty", 1) for c in cards if len(c.get("predicted_labels") or []) >= 2
    )

    summary = {
        "total_cards": total,
        "lands": lands,
        "nonland": nonland,
        "curve_peak": peak,
        "coverage_pct": coverage_pct,
        "overlap": overlap,
        "slots": {
            lab: {
                "count": counts.get(lab, 0),
                "target": tgt,
                "delta": deltas.get(lab, counts.get(lab, 0) - tgt),
            }
            for lab, tgt in targets.items()
        },
    }

    tips: list[dict[str, Any]] = []

    # Deck size — a Commander deck is 100 (commander counted in the body,
    # D19.10). Off-100 is a real build error, not a shaping note.
    if total and total != _COMMANDER_DECK_SIZE:
        tips.append(
            {
                "code": "wrong_size",
                "severity": "warn",
                "message": (
                    f"Deck has {total} cards; a Commander deck is "
                    f"{_COMMANDER_DECK_SIZE} (commander included)."
                ),
            }
        )

    target = analysis.get("land_target") or land_target(curve)
    have = lands + (analysis.get("lands") or {}).get("mdfc", 0)
    if have < target:
        tips.append(
            {
                "code": "low_lands",
                "severity": "warn",
                "message": f"Only {lands} lands. Aim for {target}.",
            }
        )
    elif have > target + 3:
        tips.append(
            {
                "code": "high_lands",
                "severity": "info",
                "message": f"{lands} lands. Aim for {target}.",
            }
        )

    lands_info = analysis.get("lands") or {}
    searchers = lands_info.get("basic_searchers", 0)
    basics = (lands_info.get("categories") or {}).get("basic", 0)
    if searchers > basics:
        tips.append(
            {
                "code": "few_basics",
                "severity": "info",
                "message": f"{searchers} cards search for basics; the deck has {basics}.",
            }
        )

    # Functional slots — under-target is a warning (§4 vegetables).
    for lab, human in _SLOT_LABELS.items():
        delta = deltas.get(lab, 0)
        if delta < 0:
            tips.append(
                {
                    "code": f"under_{lab}",
                    "severity": "warn",
                    "message": (
                        f"Add {-delta} more {human}: "
                        f"{counts.get(lab, 0)}/{targets.get(lab, 0)}."
                    ),
                }
            )

    # Plan (the meat) — light is worth noting, never a warning.
    if deltas.get("plan", 0) < 0:
        tips.append(
            {
                "code": "light_plan",
                "severity": "info",
                "message": (
                    f"Plan is light: {counts.get('plan', 0)}/"
                    f"{targets.get('plan', 0)} synergy/payoff pieces."
                ),
            }
        )

    # Curve shaping (§6). Peak should sit at MV2; MV5 over its cap is the
    # guide's "5-drop allergy".
    if peak is not None and peak != "2":
        tips.append(
            {
                "code": "curve_off_peak",
                "severity": "info",
                "message": (
                    f"Curve peaks at MV{peak}; the guide wants the peak "
                    "at MV2."
                ),
            }
        )
    if curve_deltas.get("5", 0) > 0:
        tips.append(
            {
                "code": "five_drop_allergy",
                "severity": "info",
                "message": (
                    f"{curve.get('5', 0)} five-drops — the guide flags a "
                    "'5-drop allergy'; a 5 must win the turn it lands."
                ),
            }
        )

    # Overlap — cards pulling double duty are the guide's prize (§3).
    if overlap > 0:
        tips.append(
            {
                "code": "overlap",
                "severity": "info",
                "message": (
                    f"{overlap} card{' serves' if overlap == 1 else 's serve'} 2+ "
                    "roles (overlap) — the guide prizes cards that serve "
                    "multiple masters."
                ),
            }
        )

    # Ownership — only when an inventory is synced.
    if coverage_pct is not None and coverage_pct < 100:
        tips.append(
            {
                "code": "partial_ownership",
                "severity": "info",
                "message": f"You own {coverage_pct:.0f}% of this deck."
                + _missing_suffix(analysis.get("missing_cards") or []),
            }
        )

    return {"object": "deck_evaluation", "summary": summary, "tips": tips}
