"""Cut suggestions for a deck over 100: free cuts, slot surplus, ranked candidates.

Pure and DB-free like ``evaluate.py``; ``POST /decks/cuts`` gathers the inputs.
A positive score pushes a card toward the cut; reasons carry their weight.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any

from .cast_trigger import CardTest
from .legality import Violation

_COMMANDER_DECK_SIZE = 100
_FREE_CUT_REASONS = ("over_max_copies", "color_identity", "not_legal")
_SLOT_NAMES = {
    "ramp": "ramp",
    "card_advantage": "draw",
    "targeted_disrupt": "removal",
    "mass_disrupt": "wipe",
    "plan": "plan",
    "land": "land",
}

# ponytail: hand-tuned integer weights; replace with learned weights if real cut
# history ever exists to fit against.
_W_SURPLUS = 2
_W_CURVE = 1
_W_TAPPED = 1
_W_NO_ROLE = 2
_W_NOT_OWNED = 2
_W_MULTI_ROLE = -2
_W_COMBO = -5
_W_SYNERGY_CAP = 3
_W_STAPLE = -3
_W_NICHE = 1
_W_FOCUS = -3
_W_NEEDED = -2
_W_OFF_THEME = 2
_W_TRIGGER = -4
# Rank cutoffs, relative to each deck: distances differ deck to deck.
_NEAR_THEME_SHARE = 10  # nearest tenth of nonland cards is on theme
_FAR_THEME_SHARE = 3  # farthest third of plan cards is off theme
_THEME_SHIELDS = {"focus", "synergy", "staple", "combo", "trigger"}
_VS_PER_CARD = 2
# A cut reason the candidate has and the alternative lacks, worded for the alternative.
# Others (surplus, no role) describe only the candidate, so they give no edge.
_VS_CUT_EDGE = {
    "niche": "more played",
    "not_owned": "owned",
    "curve": "fits curve",
    "off_theme": "fits theme",
}
# EDHREC rank (1 = most played). Unranked counts as niche.
_STAPLE_RANK = 150
_NICHE_RANK = 10000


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
    needed_slots: set[str],
    curve_deltas: dict[str, int],
    combo_names: set[str],
    missing: set[str],
    commander_tags: dict[str, int],
    focus_tags: Collection[str],
    near: set[str],
    far: set[str],
    trigger: CardTest | None,
) -> list[dict[str, Any]]:
    key = card["name"].lower()
    labels = card["labels"]
    out: list[dict[str, Any]] = []
    for lab in labels:
        if lab in over_slots:
            out.append(
                {
                    "code": "surplus",
                    "text": f"extra {_SLOT_NAMES.get(lab, lab)}",
                    "weight": _W_SURPLUS,
                }
            )
        elif lab in needed_slots:
            out.append(
                {
                    "code": "needed",
                    "text": f"needed {_SLOT_NAMES.get(lab, lab)}",
                    "weight": _W_NEEDED,
                }
            )
    if (card.get("land_profile") or {}).get("etb") == "tapped":
        out.append({"code": "tapped", "text": "enters tapped", "weight": _W_TAPPED})
    cost = card.get("cost", card.get("cmc"))
    bucket = _curve_key(cost)
    if bucket and curve_deltas.get(bucket, 0) > 0:
        what = "MV" if cost == card.get("cmc") else "costs"
        out.append({"code": "curve", "text": f"{what} {bucket}", "weight": _W_CURVE})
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
    if trigger and trigger(card.get("type_line") or "", card.get("cmc")):
        out.append({"code": "trigger", "text": "triggers commander", "weight": _W_TRIGGER})
    if key in focus_tags or key in near:
        out.append({"code": "focus", "text": "on theme", "weight": _W_FOCUS})
    rank = card.get("edhrec_rank")
    if rank is not None and rank <= _STAPLE_RANK:
        out.append({"code": "staple", "text": "staple", "weight": _W_STAPLE})
    elif not card["is_land"] and (rank is None or rank > _NICHE_RANK):
        out.append({"code": "niche", "text": "niche", "weight": _W_NICHE})
    if key in missing:
        out.append({"code": "not_owned", "text": "not owned", "weight": _W_NOT_OWNED})
    if key in far and not _THEME_SHIELDS & {r["code"] for r in out}:
        out.append({"code": "off_theme", "text": "off theme", "weight": _W_OFF_THEME})
    return out


def _theme_sets(cards: list[dict[str, Any]], dist: dict[str, float]) -> tuple[set[str], set[str]]:
    """(near, far): nearest nonland cards to the commanders' text, farthest plan cards."""
    labels = {c["name"].lower(): c["labels"] for c in cards if not c["is_land"]}
    known = sorted((d, k) for k, d in dist.items() if k in labels)
    near = {k for _, k in known[: len(known) // _NEAR_THEME_SHARE]}
    plan = [k for _, k in reversed(known) if "plan" in labels[k]]
    far = set(plan[: len(plan) // _FAR_THEME_SHARE]) - near
    return near, far


def _why_kept(cut: dict[str, Any], keep: dict[str, Any], same_text: bool) -> str:
    """The deciding edge of ``keep`` over ``cut``, or "" when they tie on every reason."""
    if same_text:
        return "same text"
    cut_codes = {r["code"] for r in cut["reasons"]}
    keep_codes = {r["code"] for r in keep["reasons"]}
    edges = sorted(
        (r for r in keep["reasons"] if r["weight"] < 0 and r["code"] not in cut_codes),
        key=lambda r: r["weight"],
    )
    if edges:
        return str(edges[0]["text"])
    for r in sorted(cut["reasons"], key=lambda r: -r["weight"]):
        if r["code"] in _VS_CUT_EDGE and r["code"] not in keep_codes:
            return _VS_CUT_EDGE[r["code"]]
    return ""


def _attach_vs(
    ranked: list[dict[str, Any]],
    labels: dict[str, set[str]],
    similar: dict[tuple[str, str], tuple[float, bool]],
) -> None:
    """Each card's nearest stronger keeps (ranked after it) that share a role with it."""
    for i, cut in enumerate(ranked):
        a = cut["name"].lower()
        near = []
        for keep in ranked[i + 1 :]:
            b = keep["name"].lower()
            pair = similar.get((a, b) if a < b else (b, a))
            if pair and labels[a] & labels[b]:
                near.append((pair[0], keep, pair[1]))
        near.sort(key=lambda t: t[0])
        cut["vs"] = [
            {"name": k["name"], "why": _why_kept(cut, k, same)}
            for _, k, same in near[:_VS_PER_CARD]
        ]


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
    focus_tags: Collection[str] = (),
    similar: dict[tuple[str, str], tuple[float, bool]] | None = None,
    theme_dist: dict[str, float] | None = None,
    trigger: CardTest | None = None,
    land_target: int | None = None,
) -> dict[str, Any]:
    """Free cuts, every role slot, and cards ranked most-cuttable first.

    Lands join the ranking only when the deck runs more than ``land_target``.

    ``cards`` excludes the commander; ``combo_names`` / ``missing`` /
    ``commander_tags`` / ``focus_tags`` are keyed by lowered name; ``similar``
    by a sorted pair of lowered names, giving (embedding distance, same text);
    ``theme_dist`` by lowered name, giving distance to the nearest commander;
    ``trigger`` tests (type_line, mana value) against the commanders' cast triggers.
    """
    cards = [{**c, "labels": ["land"]} if c["is_land"] else c for c in cards]
    if land_target is not None:
        targets = {**targets, "land": land_target}
        counts = {**counts, "land": sum(c["qty"] for c in cards if c["is_land"])}
    over_slots = {s: counts.get(s, 0) - t for s, t in targets.items() if counts.get(s, 0) > t}
    needed_slots = set(targets) - set(over_slots)
    slots = [
        {
            "slot": s,
            "count": counts.get(s, 0),
            "target": t,
            "cards": [c["name"] for c in cards if s in c["labels"]],
        }
        for s, t in targets.items()
    ]
    near, far = _theme_sets(cards, theme_dist or {})
    ranked = []
    for c in cards:
        if c["is_land"] and "land" not in over_slots:
            continue
        reasons = _reasons(
            c,
            over_slots,
            needed_slots,
            curve_deltas,
            combo_names,
            missing,
            commander_tags,
            focus_tags,
            near,
            far,
            trigger,
        )
        ranked.append(
            {"name": c["name"], "score": sum(r["weight"] for r in reasons), "reasons": reasons}
        )
    ranked.sort(key=lambda r: (-r["score"], r["name"]))
    labels = {c["name"].lower(): set(c["labels"]) for c in cards}
    _attach_vs(ranked, labels, similar or {})
    return {
        "object": "deck_cuts",
        "total": total,
        "over": max(0, total - _COMMANDER_DECK_SIZE),
        "flags": _free_cuts(cards, violations, commander_ci),
        "slots": slots,
        "ranked": ranked,
    }
