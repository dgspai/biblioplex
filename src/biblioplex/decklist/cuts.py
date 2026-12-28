"""Cut suggestions for a deck over 100: free cuts, slot surplus, ranked candidates.

Pure and DB-free like ``evaluate.py``; ``POST /decks/cuts`` gathers the inputs.
A positive score pushes a card toward the cut; reasons carry their weight.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

from .cast_trigger import CardTest
from .dead_cards import DEAD_TEXT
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
_SURPLUS_STEP = 4  # a role this many cards past its target weighs one more, up to _W_SURPLUS_MAX
_W_SURPLUS_MAX = 5
_W_PAST_BRACKET = 10  # nothing else keeps a deck out of its bracket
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
_W_LIFT = -10  # per point of synergy boost: landfall -4, feeding it -3, other triggers -3 and -2
# Rank cutoffs, relative to each deck: distances differ deck to deck.
_NEAR_THEME_SHARE = 10  # nearest tenth of nonland cards is on theme
_FAR_THEME_SHARE = 3  # farthest third of plan cards is off theme
_THEME_SHIELDS = {"focus", "synergy", "staple", "combo", "trigger", "feeds"}
_VS_PER_CARD = 2
_KIN = 3  # deck-mates a card is judged by
_Similar = Mapping[tuple[str, str], tuple[float, bool]]
# A cut reason the candidate has and the alternative lacks, worded for the alternative.
# Others (surplus, no role) describe only the candidate, so they give no edge.
_VS_CUT_EDGE = {
    "niche": "more played",
    "not_owned": "owned",
    "curve": "fits curve",
    "off_theme": "fits theme",
}
_UNRANKED = 10**9
# EDHREC rank (1 = most played). Unranked counts as niche.
_STAPLE_RANK = 150
_NICHE_RANK = 10000


def _curve_key(cmc: float | None) -> str | None:
    mv = int(cmc or 0)
    if mv <= 0:
        return None
    return "6+" if mv >= 6 else str(mv)


def _surplus_weight(count: int, target: float) -> int:
    """0 at or under target; more the further past it, so a lopsided role is cut first."""
    if count <= target:
        return 0
    return min(_W_SURPLUS_MAX, _W_SURPLUS + int(count - target) // _SURPLUS_STEP)


def _free_cuts(
    cards: list[dict[str, Any]],
    violations: Iterable[Violation],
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
    flagged = {f["name"] for f in flags}
    flags += [
        {"name": c["name"], "reason": dead, "detail": DEAD_TEXT[dead], "cut": c["qty"]}
        for c in cards
        if (dead := c.get("dead")) and c["name"] not in flagged
    ]
    return flags


def _reasons(
    card: dict[str, Any],
    over_slots: Mapping[str, int],
    needed_slots: set[str],
    curve_deltas: dict[str, int],
    combo_names: set[str],
    missing: set[str],
    commander_tags: dict[str, int],
    focus_tags: Collection[str],
    near: set[str],
    far: set[str],
    trigger: CardTest | None,
    lifts: Mapping[str, tuple[float, str]],
    past_bracket: Collection[str],
) -> list[dict[str, Any]]:
    key = card["name"].lower()
    labels = card["labels"]
    out: list[dict[str, Any]] = []
    if card["name"] in past_bracket:
        out.append({"code": "bracket", "text": "past bracket", "weight": _W_PAST_BRACKET})
    for lab in labels:
        if lab in over_slots:
            out.append(
                {
                    "code": "surplus",
                    "text": f"extra {_SLOT_NAMES.get(lab, lab)}",
                    "weight": over_slots[lab],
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
    on_theme = key in focus_tags or key in near
    if key in lifts:
        boost, why = lifts[key]
        # A theme often names the same thing, so the two count once.
        weight = min(round(_W_LIFT * boost), _W_FOCUS if on_theme else 0)
        out.append({"code": "feeds", "text": why, "weight": weight})
    elif on_theme:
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


def _theme_sets(
    cards: list[dict[str, Any]], dist: dict[str, float], similar: _Similar
) -> tuple[set[str], set[str]]:
    """(near, far): cards nearest the commanders' text; plan cards far from it and the deck."""
    labels = {c["name"].lower(): c["labels"] for c in cards if not c["is_land"]}
    known = sorted((d, k) for k, d in dist.items() if k in labels)
    near = {k for _, k in known[: len(known) // _NEAR_THEME_SHARE]}
    plan = [k for _, k in reversed(known) if "plan" in labels[k]]
    far = set(plan[: len(plan) // _FAR_THEME_SHARE]) - near
    return near, far - _deck_like(similar)


def _deck_like(similar: _Similar) -> set[str]:
    """The half of the deck nearest its own closest deck-mates."""
    dists: dict[str, list[float]] = {}
    for pair, (dist, _) in similar.items():
        for name in pair:
            dists.setdefault(name, []).append(dist)
    kin = {name: sum(nearest) for name, ds in dists.items() for nearest in [sorted(ds)[:_KIN]]}
    return set(sorted(kin, key=lambda n: (kin[n], n))[: len(kin) // 2])


def _why_kept(cut: dict[str, Any], keep: dict[str, Any], same_text: bool) -> str:
    """The deciding edge of ``keep`` over ``cut``, or "" when they tie on every reason."""
    if same_text:
        return "same text"
    cut_codes = {r["code"] for r in cut["reasons"]}
    keep_codes = {r["code"] for r in keep["reasons"]}
    extra = {r["text"].removeprefix("extra ") for r in cut["reasons"] if r["code"] == "surplus"}
    edges = sorted(
        (
            r for r in keep["reasons"]
            if r["weight"] < 0 and r["code"] not in cut_codes
            and r["text"].removeprefix("needed ") not in extra
        ),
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
    similar: _Similar,
    cut_count: int,
) -> None:
    """Each card's nearest stronger keeps that share a role with it; the top ``cut_count`` go."""
    for i, cut in enumerate(ranked):
        a = cut["name"].lower()
        near = []
        for keep in ranked[max(i + 1, cut_count) :]:
            b = keep["name"].lower()
            pair = similar.get((a, b) if a < b else (b, a))
            if pair and labels[a] & labels[b]:
                near.append((pair[0], keep, pair[1]))
        near.sort(key=lambda t: t[0])
        cut["vs"] = [
            {"name": k["name"], "why": _why_kept(cut, k, same)}
            for _, k, same in near[:_VS_PER_CARD]
        ]


def _play_cuts(
    cards: list[dict[str, Any]],
    flags: list[dict[str, Any]],
    over: int,
    counts: dict[str, int],
    curve_deltas: dict[str, int],
    targets: Mapping[str, int],
    rank: Callable[..., list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Rank, cut the free cuts, then cut from the top down to 100, ranking again
    whenever a role or mana value becomes less of a surplus. A role is cut below its
    target only when no other card is left to cut."""
    counts, curve = dict(counts), dict(curve_deltas)
    by_name = {c["name"]: c for c in cards}

    def cut(card: dict[str, Any], n: int) -> bool:
        """Take ``n`` copies out; True when that changes how the rest are judged."""
        ended = False
        for lab in card["labels"]:
            if lab in counts:
                was, counts[lab] = counts[lab], counts[lab] - n
                target = targets.get(lab, 0)
                ended |= _surplus_weight(was, target) != _surplus_weight(counts[lab], target)
        bucket = None if card["is_land"] else _curve_key(card.get("cost", card.get("cmc")))
        if bucket in curve:
            was = curve[bucket] > 0
            curve[bucket] -= n
            ended |= was and curve[bucket] <= 0
        return ended

    def spare(name: str) -> bool:
        labels = by_name[name]["labels"]
        return all(counts[lab] > targets.get(lab, 0) for lab in labels if lab in counts)

    free = {f["name"] for f in flags}
    for f in flags:
        if f["name"] in by_name:
            cut(by_name[f["name"]], f["cut"])
    left = over - sum(f["cut"] for f in flags)
    picked: list[dict[str, Any]] = []
    pool = cards
    ranked = rank(pool, counts, curve)
    while left > 0:
        left_in = [r for r in ranked if r["name"] not in free]
        if not left_in:
            break
        top = next((r for r in left_in if spare(r["name"])), left_in[0])
        picked.append(top)
        left -= 1
        ranked.remove(top)
        if cut(by_name[top["name"]], 1):
            gone = {r["name"] for r in picked}
            ranked = rank([c for c in pool if c["name"] not in gone], counts, curve)
    return picked + ranked


def suggest_cuts(
    *,
    cards: list[dict[str, Any]],
    counts: dict[str, int],
    targets: dict[str, int],
    curve_deltas: dict[str, int],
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
    lifts: Mapping[str, tuple[float, str]] | None = None,
    game_changers: Collection[str] = (),
    past_bracket: int = 0,
) -> dict[str, Any]:
    """Free cuts, every role slot, and cards ranked most-cuttable first.

    Lands rank with the rest past ``land_target``; at or under it they come last.

    ``cards`` excludes the commander; ``combo_names`` / ``missing`` /
    ``commander_tags`` / ``focus_tags`` are keyed by lowered name; ``similar``
    by a sorted pair of lowered names, giving (embedding distance, same text);
    ``theme_dist`` by lowered name, giving distance to the nearest commander;
    ``trigger`` tests (type_line, mana value) against the commanders' cast triggers;
    ``lifts`` by lowered name, giving (synergy boost, reason) for feeding a trigger;
    ``past_bracket`` of the ``game_changers`` have to go, the weakest ones first.

    The ranking plays the cuts out: a role or mana value stops counting as surplus
    once enough of it is cut, so "cut the top N" never digs into a role it filled.
    """
    cards = [{**c, "labels": ["land"]} if c["is_land"] else c for c in cards]
    if land_target is not None:
        targets = {**targets, "land": land_target}
        counts = {**counts, "land": sum(c["qty"] for c in cards if c["is_land"])}
    slots = [
        {
            "slot": s,
            "count": counts.get(s, 0),
            "target": t,
            "cards": [c["name"] for c in cards if s in c["labels"]],
        }
        for s, t in targets.items()
    ]
    near, far = _theme_sets(cards, theme_dist or {}, similar or {})
    flags = _free_cuts(cards, violations)
    over = max(0, total - _COMMANDER_DECK_SIZE)

    lands_over = counts.get("land", 0) > targets.get("land", math.inf)

    played = {c["name"]: c["edhrec_rank"] for c in cards if c.get("edhrec_rank") is not None}

    too_strong: set[str] = set()

    def rank(
        pool: list[dict[str, Any]], counts: dict[str, int], curve: dict[str, int]
    ) -> list[dict[str, Any]]:
        surplus = {s: w for s, t in targets.items() if (w := _surplus_weight(counts.get(s, 0), t))}
        needed = {s for s, t in targets.items() if counts.get(s, 0) <= t}
        rows = [
            {"name": c["name"], "score": sum(r["weight"] for r in reasons), "reasons": reasons}
            for c in pool
            for reasons in [
                _reasons(
                    c, surplus, needed, curve, combo_names, missing,
                    commander_tags, focus_tags, near, far, trigger, lifts or {}, too_strong,
                )
            ]
        ]
        return sorted(
            rows, key=lambda r: (-r["score"], -played.get(r["name"], _UNRANKED), r["name"])
        )

    def rows(
        pool: list[dict[str, Any]], counts: dict[str, int], curve: dict[str, int]
    ) -> list[dict[str, Any]]:
        return rank([c for c in pool if lands_over or not c["is_land"]], counts, curve)

    if past_bracket:
        changers = [c for c in cards if c["name"] in game_changers]
        weakest = rank(changers, counts, curve_deltas)[:past_bracket]
        too_strong |= {r["name"] for r in weakest}
    ranked = _play_cuts(cards, flags, over, counts, curve_deltas, targets, rows)
    if land_target is not None and not lands_over:
        ranked += rank([c for c in cards if c["is_land"]], counts, curve_deltas)
    labels = {c["name"].lower(): set(c["labels"]) for c in cards}
    _attach_vs(ranked, labels, similar or {}, max(0, over - sum(f["cut"] for f in flags)))
    return {
        "object": "deck_cuts",
        "total": total,
        "over": over,
        "flags": flags,
        "slots": slots,
        "ranked": ranked,
    }
