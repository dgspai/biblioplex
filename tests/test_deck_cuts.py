"""Pure cut-suggestion engine: free cuts, slot surplus, ranked candidates."""

from __future__ import annotations

from typing import Any

from biblioplex.decklist.cuts import suggest_cuts
from biblioplex.decklist.legality import Violation

TARGETS = {"ramp": 12, "card_advantage": 12, "targeted_disrupt": 12, "mass_disrupt": 6, "plan": 30}
CURVE_OK = {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6+": 0}


def _card(name: str, labels: list[str] | None = None, cmc: float = 2, **kw: Any) -> dict[str, Any]:
    return {
        "name": name,
        "qty": 1,
        "labels": labels or [],
        "is_land": False,
        "cmc": cmc,
        "produced_mana": None,
        **kw,
    }


def _run(cards: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "cards": cards,
        "counts": {},
        "targets": TARGETS,
        "curve_deltas": CURVE_OK,
        "violations": [],
        "combo_names": set(),
        "missing": set(),
        "commander_tags": {},
        "total": 101,
    }
    args.update(kw)
    return suggest_cuts(**args)


def _score(result: dict[str, Any], name: str) -> int:
    return next(r["score"] for r in result["ranked"] if r["name"] == name)


def test_over_counts_cards_past_100() -> None:
    assert _run([], total=119)["over"] == 19
    assert _run([], total=97)["over"] == 0


def test_extra_copies_are_free_cuts() -> None:
    v = Violation(card="Junk Diver", reason="over_max_copies", detail="5 copies")
    out = _run([_card("Junk Diver", qty=5)], violations=[v])
    assert out["flags"] == [
        {"name": "Junk Diver", "reason": "over_max_copies", "detail": "5 copies", "cut": 4}
    ]


def test_colour_identity_break_is_a_free_cut() -> None:
    v = Violation(card="Lightning Bolt", reason="color_identity", detail="R not in C")
    out = _run([_card("Lightning Bolt")], violations=[v])
    assert [f["reason"] for f in out["flags"]] == ["color_identity"]
    assert out["flags"][0]["cut"] == 1


def test_deck_size_violation_is_not_a_flag() -> None:
    v = Violation(card="<deck>", reason="deck_size", detail="118 cards")
    assert _run([], violations=[v])["flags"] == []


def test_land_making_no_usable_mana_is_flagged() -> None:
    out = _run([_card("Command Tower", is_land=True, dead="no_usable_mana"),
                _card("Glimmervoid", is_land=True, dead="")])
    assert out["flags"] == [{
        "name": "Command Tower", "reason": "no_usable_mana",
        "detail": "makes no mana here", "cut": 1,
    }]


def test_slots_list_every_target_role_with_their_cards() -> None:
    cards = [
        _card("Sol Ring", ["ramp"]),
        _card("Mind Stone", ["ramp"]),
        _card("Top", ["card_advantage"]),
        _card("Wincon", ["plan"]),
    ]
    out = _run(cards, counts={"ramp": 14, "card_advantage": 5, "plan": 29})
    by_slot = {s["slot"]: s for s in out["slots"]}
    assert list(by_slot) == list(TARGETS)
    assert by_slot["ramp"] == {
        "slot": "ramp", "count": 14, "target": 12, "cards": ["Sol Ring", "Mind Stone"]
    }
    assert by_slot["plan"] == {"slot": "plan", "count": 29, "target": 30, "cards": ["Wincon"]}
    assert by_slot["mass_disrupt"]["count"] == 0


def test_lands_are_not_ranked() -> None:
    out = _run([_card("Wastes", is_land=True, produced_mana=["C"]), _card("Sol Ring", ["ramp"])])
    assert [r["name"] for r in out["ranked"]] == ["Sol Ring"]


def test_lands_join_the_ranking_only_past_the_land_target() -> None:
    lands = [
        _card("Guildgate", is_land=True, produced_mana=["C"], land_profile={"etb": "tapped"}),
        _card("Wastes", is_land=True, qty=2, produced_mana=["C"], land_profile={"etb": "untapped"}),
    ]
    out = _run(lands, land_target=2)
    assert [r["name"] for r in out["ranked"]] == ["Guildgate", "Wastes"]
    assert [r["text"] for r in out["ranked"][0]["reasons"]] == ["extra land", "enters tapped"]
    assert out["slots"][-1] == {
        "slot": "land", "count": 3, "target": 2, "cards": ["Guildgate", "Wastes"]
    }


def test_surplus_slot_pushes_toward_cut() -> None:
    cards = [_card("A", ["ramp"]), _card("B", ["card_advantage"])]
    out = _run(cards, counts={"ramp": 15, "card_advantage": 12})
    assert _score(out, "A") > _score(out, "B")


def test_high_curve_bucket_over_target_pushes_toward_cut() -> None:
    cards = [_card("Big", ["plan"], cmc=7), _card("Small", ["plan"], cmc=2)]
    out = _run(cards, curve_deltas={**CURVE_OK, "6+": 3})
    assert _score(out, "Big") > _score(out, "Small")


def test_combo_piece_is_protected() -> None:
    cards = [_card("Ballista", ["plan"]), _card("Other", ["plan"])]
    out = _run(cards, combo_names={"ballista"})
    assert _score(out, "Ballista") < _score(out, "Other")


def test_multi_role_card_is_protected() -> None:
    cards = [_card("Both", ["ramp", "card_advantage"]), _card("One", ["ramp"])]
    assert _score(_run(cards), "Both") < _score(_run(cards), "One")


def test_not_owned_pushes_toward_cut() -> None:
    cards = [_card("Owned", ["plan"]), _card("Proxy", ["plan"])]
    out = _run(cards, missing={"proxy"})
    assert _score(out, "Proxy") > _score(out, "Owned")


def test_commander_synergy_protects() -> None:
    cards = [_card("Fits", ["plan"]), _card("Loose", ["plan"])]
    out = _run(cards, commander_tags={"fits": 3})
    assert _score(out, "Fits") < _score(out, "Loose")


def test_ranked_sorts_highest_score_first_with_reasons() -> None:
    cards = [_card("Keep", ["ramp", "card_advantage"]), _card("Cut", [], cmc=7)]
    out = _run(cards, missing={"cut"}, curve_deltas={**CURVE_OK, "6+": 2})
    first = out["ranked"][0]
    assert first["name"] == "Cut"
    codes = {r["code"] for r in first["reasons"]}
    assert {"no_role", "curve", "not_owned"} <= codes
    assert all(r["text"] for r in first["reasons"])


def test_staple_resists_the_cut_and_niche_leans_in() -> None:
    cards = [
        _card("Sol Ring", ["ramp"], edhrec_rank=1),
        _card("Middling", ["ramp"], edhrec_rank=5000),
        _card("Obscure", ["ramp"], edhrec_rank=20000),
        _card("Unranked", ["ramp"], edhrec_rank=None),
    ]
    out = _run(cards, counts={"ramp": 14})
    order = [r["name"] for r in out["ranked"]]
    assert order[-1] == "Sol Ring"
    assert order.index("Obscure") < order.index("Middling")
    assert _score(out, "Unranked") == _score(out, "Obscure")
    sol = next(r for r in out["ranked"] if r["name"] == "Sol Ring")
    assert any(r["code"] == "staple" and r["weight"] < 0 for r in sol["reasons"])


def test_focus_theme_protects() -> None:
    cards = [_card("On Theme", ["plan"]), _card("Off Theme", ["plan"])]
    out = _run(cards, focus_tags={"on theme": 1})
    assert _score(out, "On Theme") < _score(out, "Off Theme")
    on = next(r for r in out["ranked"] if r["name"] == "On Theme")
    assert any(r["code"] == "focus" and r["text"] == "on theme" for r in on["reasons"])


def _reason(result: dict[str, Any], name: str, code: str) -> dict[str, Any] | None:
    row = next(r for r in result["ranked"] if r["name"] == name)
    return next((x for x in row["reasons"] if x["code"] == code), None)


def test_role_at_or_under_target_resists_the_cut() -> None:
    counts = {"plan": 29, "ramp": 23, "mass_disrupt": 6}
    out = _run(
        [_card("Payoff", ["plan"]), _card("Rock", ["ramp"]), _card("Wipe", ["mass_disrupt"])],
        counts=counts,
    )
    needed = _reason(out, "Payoff", "needed")
    assert needed is not None and needed["text"] == "needed plan" and needed["weight"] < 0
    assert _reason(out, "Wipe", "needed") is not None  # at target: a cut leaves it short
    assert _reason(out, "Rock", "needed") is None


def _pair(a: str, b: str) -> tuple[str, str]:
    x, y = sorted((a.lower(), b.lower()))
    return (x, y)


RAMP = {"ramp": 20}


def test_vs_names_the_two_nearest_stronger_keeps_in_the_same_role() -> None:
    cards = [
        _card("Cycle", ["ramp"], edhrec_rank=20000),
        _card("Harrow", ["ramp"], edhrec_rank=100),
        _card("Lore", ["ramp"], edhrec_rank=100),
        _card("Far", ["ramp"], edhrec_rank=100),
        _card("Counter", ["targeted_disrupt"], edhrec_rank=100),
    ]
    similar = {
        _pair("Cycle", "Harrow"): (0.2, False),
        _pair("Cycle", "Lore"): (0.1, False),
        _pair("Cycle", "Far"): (0.5, False),
        _pair("Cycle", "Counter"): (0.05, False),  # nearest, but another role
    }
    out = _run(cards, counts=RAMP, similar=similar)
    cycle = next(r for r in out["ranked"] if r["name"] == "Cycle")
    assert [v["name"] for v in cycle["vs"]] == ["Lore", "Harrow"]
    harrow = next(r for r in out["ranked"] if r["name"] == "Harrow")
    assert all(v["name"] != "Cycle" for v in harrow["vs"])  # only stronger keeps


def test_vs_says_why_the_alternative_stays() -> None:
    cards = [
        _card("Roiling", ["ramp"], edhrec_rank=20000),
        _card("Cycle", ["ramp"], edhrec_rank=20000, cmc=1),
        _card("Harrow", ["ramp"], edhrec_rank=100),
        _card("Pilgrim", ["ramp"], edhrec_rank=5000),
    ]
    similar = {
        _pair("Roiling", "Cycle"): (0.09, True),
        _pair("Roiling", "Harrow"): (0.2, False),
        _pair("Roiling", "Pilgrim"): (0.3, False),
    }
    out = _run(cards, counts=RAMP, similar=similar, curve_deltas={**CURVE_OK, "2": 1})
    why = {v["name"]: v["why"] for v in next(r for r in out["ranked"] if r["name"] == "Roiling")["vs"]}
    assert why["Cycle"] == "same text"
    assert why["Harrow"] == "staple"  # a keep reason the cut card lacks
    pilgrim_out = _run(cards, counts=RAMP, similar={_pair("Roiling", "Pilgrim"): (0.3, False)})
    roiling = next(r for r in pilgrim_out["ranked"] if r["name"] == "Roiling")
    assert roiling["vs"] == [{"name": "Pilgrim", "why": "more played"}]  # a cut reason it lacks


def test_vs_is_empty_without_similarity() -> None:
    out = _run([_card("A", ["ramp"], edhrec_rank=20000), _card("B", ["ramp"], edhrec_rank=100)])
    assert all(r["vs"] == [] for r in out["ranked"])


def test_vs_pairs_a_reprint_even_when_both_score_the_same() -> None:
    cards = [_card("Cycle", ["ramp"]), _card("Roiling", ["ramp"])]
    out = _run(cards, counts=RAMP, similar={_pair("Cycle", "Roiling"): (0.09, True)})
    first, second = out["ranked"]
    assert first["vs"] == [{"name": second["name"], "why": "same text"}]
    assert second["vs"] == []


def _codes(result: dict[str, Any], name: str) -> list[str]:
    row = next(r for r in result["ranked"] if r["name"] == name)
    return [x["code"] for x in row["reasons"]]


def _theme_deck() -> tuple[list[dict[str, Any]], dict[str, float]]:
    # Ten cards: the nearest tenth (1) is on theme; the farthest third of the
    # six plan cards (2) is off theme.
    cards = [_card("Near", ["ramp"])]
    cards += [_card(f"Plan {i}", ["plan"]) for i in range(6)]
    cards += [_card("Rock", ["ramp"]), _card("Rift", ["targeted_disrupt"]), _card("Tutor", ["plan"])]
    dist = {"near": 0.3, "rock": 0.9, "rift": 0.95, "tutor": 0.1 + 0.85}
    dist |= {f"plan {i}": 0.5 + i * 0.05 for i in range(6)}
    return cards, dist


def test_cards_close_to_the_commanders_text_are_on_theme() -> None:
    cards, dist = _theme_deck()
    out = _run(cards, theme_dist=dist)
    assert _codes(out, "Near").count("focus") == 1
    both = _run(cards, theme_dist=dist, focus_tags={"near": 1})
    assert _codes(both, "Near").count("focus") == 1  # one "on theme" chip, not two


def test_far_plan_cards_are_off_theme_but_role_cards_and_staples_are_not() -> None:
    cards, dist = _theme_deck()
    out = _run(cards, theme_dist=dist)
    off = {r["name"] for r in out["ranked"] if "off_theme" in _codes(out, r["name"])}
    assert off == {"Tutor", "Plan 5"}  # the farthest third of the seven plan cards
    reason = next(x for x in out["ranked"] if x["name"] == "Tutor")["reasons"]
    assert {"code": "off_theme", "text": "off theme", "weight": 2} in reason
    staple = [c if c["name"] != "Tutor" else {**c, "edhrec_rank": 5} for c in cards]
    out = _run(staple, theme_dist=dist)
    assert "off_theme" not in _codes(out, "Tutor")
    assert {r["name"] for r in out["ranked"] if "off_theme" in _codes(out, r["name"])} == {
        "Plan 5"
    }


def test_no_theme_reasons_without_distances() -> None:
    cards, _ = _theme_deck()
    out = _run(cards)
    assert not any(
        c in ("focus", "off_theme") for r in out["ranked"] for c in _codes(out, r["name"])
    )


def test_vs_reads_fits_theme_when_the_cut_is_off_theme() -> None:
    cards, dist = _theme_deck()
    similar = {_pair("Tutor", "Plan 0"): (0.2, False)}
    out = _run(cards, theme_dist=dist, similar=similar)
    tutor = next(r for r in out["ranked"] if r["name"] == "Tutor")
    assert tutor["vs"] == [{"name": "Plan 0", "why": "fits theme"}]


def test_vs_never_names_the_cuts_own_surplus_as_the_keeps_edge() -> None:
    # Narset (extra ramp, needed plan, 2 roles) ties Strionic (needed plan); the
    # only difference is Narset's surplus, which says nothing about Strionic.
    cards = [_card("Narset", ["ramp", "plan"]), _card("Strionic", ["plan"])]
    counts = {"ramp": 14, "plan": 10}
    out = _run(cards, counts=counts, similar={_pair("Narset", "Strionic"): (0.2, False)})
    narset, strionic = out["ranked"]
    assert narset["name"] == "Narset" and narset["score"] == strionic["score"]
    assert narset["vs"] == [{"name": "Strionic", "why": ""}]


def test_cards_that_trigger_the_commander_outrank_ones_that_do_not() -> None:
    from biblioplex.decklist.cast_trigger import cast_trigger

    text = "Whenever you cast a noncreature spell with mana value 3 or greater, deals 2."
    cards = [
        _card("Deep Analysis", ["card_advantage"], cmc=4, type_line="Sorcery"),
        _card("Night's Whisper", ["card_advantage"], cmc=2, type_line="Sorcery"),
    ]
    plain = _run(cards, curve_deltas={**CURVE_OK, "4": 1})
    assert plain["ranked"][0]["name"] == "Deep Analysis"
    res = _run(
        cards,
        curve_deltas={**CURVE_OK, "4": 1},
        trigger=cast_trigger([text]),
        similar={("deep analysis", "night's whisper"): (0.1, False)},
    )
    assert [r["name"] for r in res["ranked"]] == ["Night's Whisper", "Deep Analysis"]
    assert res["ranked"][0]["vs"][0]["why"] == "triggers commander"


def test_a_discounted_card_is_judged_at_its_real_cost() -> None:
    cards = [_card("Shrine", cmc=6, cost=2.0), _card("Bear", cmc=2)]
    out = _run(cards, curve_deltas={"2": 2, "6+": 3})
    assert _reason(out, "Shrine", "curve") == {"code": "curve", "text": "costs 2", "weight": 1}
    assert _reason(out, "Bear", "curve") == {"code": "curve", "text": "MV 2", "weight": 1}


def _names(result: dict[str, Any], n: int) -> list[str]:
    return [r["name"] for r in result["ranked"][:n]]


def test_cutting_the_top_never_digs_into_a_role_it_filled() -> None:
    """Removal 13/12 and plan 24/20: the top 5 took five removal cards and ended at 8/12."""
    removal = [_card(f"Removal {i:02}", ["targeted_disrupt"]) for i in range(13)]
    plan = [_card(f"Wincon {i:02}", ["plan"]) for i in range(24)]
    out = _run(
        [*removal, *plan], counts={"targeted_disrupt": 13, "plan": 24},
        targets={"targeted_disrupt": 12, "plan": 20}, total=105,
    )
    top = _names(out, 5)
    assert sum(n.startswith("Removal") for n in top) == 1
    assert len(out["ranked"]) == 37


def test_free_cuts_use_up_the_surplus_first() -> None:
    cards = [_card(f"Removal {i:02}", ["targeted_disrupt"]) for i in range(13)]
    v = Violation(card="Removal 00", reason="color_identity", detail="x")
    out = _run(cards, counts={"targeted_disrupt": 13}, violations=[v], total=102)
    row = next(r for r in out["ranked"] if r["name"] == "Removal 05")
    assert not [r for r in row["reasons"] if r["code"] == "surplus"]


def test_a_surplus_curve_bucket_stops_counting_once_cut() -> None:
    cards = [_card("A", ["plan"], cmc=5), _card("B", ["plan"], cmc=5)]
    out = _run(cards, counts={"plan": 2}, curve_deltas={**CURVE_OK, "5": 1})
    assert _reason(out, "A", "curve") and not _reason(out, "B", "curve")


def test_cards_that_feed_the_commander_are_kept_longer() -> None:
    cards = [_card("Harrow", ["ramp"]), _card("Rock", ["ramp"])]
    out = _run(cards, counts={"ramp": 13}, lifts={"harrow": (0.4, "feeds landfall")})
    assert _names(out, 2) == ["Rock", "Harrow"]
    assert _reason(out, "Harrow", "feeds") == {
        "code": "feeds", "text": "feeds landfall", "weight": -4,
    }


def test_theme_cards_past_a_role_target_are_surplus_yet_cut_last() -> None:
    cards = [_card("Dork", ["ramp"]), _card("Rock", ["ramp"])]
    out = _run(cards, counts={"ramp": 14}, focus_tags={"dork"})
    assert _names(out, 2) == ["Rock", "Dork"]
    assert _reason(out, "Dork", "surplus") and _reason(out, "Dork", "focus")


def test_a_tie_cuts_the_less_played_card_first() -> None:
    cards = [_card("Aaa Popular", ["plan"], edhrec_rank=300), _card("Mmm Unranked", ["plan"], edhrec_rank=None),
             _card("Zzz Obscure", ["plan"], edhrec_rank=9000)]
    names = [r["name"] for r in _run(cards)["ranked"]]
    assert names.index("Zzz Obscure") < names.index("Aaa Popular")


def test_vs_names_only_cards_the_same_cuts_keep() -> None:
    names = ["Aaa", "Bbb", "Ccc"]
    cards = [_card(n, ["plan"], edhrec_rank=r) for n, r in zip(names, (9000, 8000, 7000), strict=True)]
    pairs = {_pair(a, b): (0.1, False) for a, b in (("Aaa", "Bbb"), ("Aaa", "Ccc"), ("Bbb", "Ccc"))}
    ranked = _run(cards, total=102, similar=pairs)["ranked"]
    assert [[v["name"] for v in r["vs"]] for r in ranked] == [["Ccc"], ["Ccc"], []]


def test_vs_never_calls_a_role_needed_that_the_cut_is_extra_in() -> None:
    cards = [_card("Out", ["plan"], cmc=4), _card("In", ["plan"], cmc=2)]
    out = _run(cards, counts={"plan": 31}, curve_deltas={**CURVE_OK, "4": 1},
               similar={_pair("Out", "In"): (0.1, False)})
    assert _reason(out, "Out", "surplus") and _reason(out, "In", "needed")
    assert out["ranked"][0]["vs"] == [{"name": "In", "why": "fits curve"}]


def test_a_card_like_the_rest_of_the_deck_is_not_off_theme() -> None:
    cards, dist = _theme_deck()
    names = [c["name"] for c in cards]
    near = {"Tutor", "Plan 0", "Plan 1", "Plan 2"}
    pairs = {_pair(a, b): (0.1 if {a, b} <= near else 0.8, False)
             for i, a in enumerate(names) for b in names[i + 1:]}
    out = _run(cards, theme_dist=dist, similar=pairs)
    assert "off_theme" not in _codes(out, "Tutor") and "off_theme" in _codes(out, "Plan 5")


def test_lands_at_target_are_offered_last_and_never_picked() -> None:
    lands = [_card(f"Land {i}", is_land=True) for i in range(2)]
    out = _run([*lands, _card("Rock", ["ramp"])], land_target=2)
    assert [r["name"] for r in out["ranked"]] == ["Rock", "Land 0", "Land 1"]


def test_a_role_far_past_its_target_is_cut_before_a_small_surplus() -> None:
    draws = [_card(f"Draw {i}", ["card_advantage"]) for i in range(25)]
    ramps = [_card(f"Ramp {i}", ["ramp"]) for i in range(13)]
    out = _run(
        [*draws, *ramps], total=108, counts={"card_advantage": 25, "ramp": 13},
        focus_tags={c["name"].lower() for c in draws},
    )
    assert [r["name"][:4] for r in out["ranked"][:8]].count("Draw") >= 4


def test_game_changers_past_the_bracket_lead_the_cuts() -> None:
    cards = [
        _card("Strong", ["ramp"], edhrec_rank=5), _card("Weak", ["ramp"]), _card("Filler"),
    ]
    out = _run(cards, game_changers=["Strong", "Weak"], past_bracket=1, focus_tags={"strong"})
    assert out["ranked"][0]["name"] == "Weak"
    assert "past bracket" in [r["text"] for r in out["ranked"][0]["reasons"]]
    strong = next(r for r in out["ranked"] if r["name"] == "Strong")
    assert "bracket" not in {r["code"] for r in strong["reasons"]}
