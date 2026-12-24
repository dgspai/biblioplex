"""Pure recommendations scoring: deterministic 0-100 score, sections, reasons."""

from __future__ import annotations

from typing import Any

from biblioplex.decklist.recommendations import (
    Candidate,
    rank_sections,
    score_parts,
    similar_reason,
    stat_fit,
    tags_reason,
)

DELTAS = {"ramp": 2, "card_advantage": -1, "plan": -2}
CURVE = {"1": 0, "2": -3, "3": 4, "4": 0, "5": 0, "6+": 0}


def _cand(name: str, **kw: Any) -> Candidate:
    base: dict[str, Any] = {
        "id": f"id-{name}", "name": name, "labels": [], "cmc": 4.0, "edhrec_rank": None,
        "synergy": 0.0, "likeness": 0.0, "tags": [], "seeds": [], "staple": False, "favorite": False,
    }
    base.update(kw)
    return Candidate(**base)


def _rank(cands: list[Candidate], limit: int = 5) -> list[dict[str, Any]]:
    return rank_sections(cands, DELTAS, CURVE, max_rank=1000, limit=limit)


def test_stat_fit_rewards_short_slots_and_curve_gaps() -> None:
    assert stat_fit(["card_advantage"], 2, DELTAS, CURVE) == 2
    assert stat_fit(["ramp"], 3, DELTAS, CURVE) == -2
    assert stat_fit([], 4, DELTAS, CURVE) == 0


def test_parts_are_unit_scaled_and_fixed() -> None:
    p = score_parts(_cand("x", synergy=0.5, likeness=2.0, edhrec_rank=1, labels=["plan"], cmc=2),
                    DELTAS, CURVE, max_rank=1000)
    assert p == {"synergy": 0.5, "likeness": 0.5, "fit": 1.0, "popularity": 1.0}
    neutral = score_parts(_cand("y"), DELTAS, CURVE, max_rank=1000)
    assert neutral == {"synergy": 0.0, "likeness": 0.0, "fit": 0.5, "popularity": 0.0}


def test_likeness_and_synergy_cap_at_one() -> None:
    p = score_parts(_cand("x", synergy=1.7, likeness=9.0), DELTAS, CURVE, max_rank=1000)
    assert p["synergy"] == 1.0 and p["likeness"] == 1.0


def test_score_is_weighted_sum_out_of_100() -> None:
    best = _cand("a", synergy=1.0, likeness=4.0, edhrec_rank=1, labels=["plan"], cmc=2)
    [card] = [c for s in _rank([best]) for c in s["cards"]]
    assert card["score"] == 100
    [neutral] = [c for s in _rank([_cand("n", staple=True)]) for c in s["cards"]]
    assert neutral["score"] == 15  # fit 0.5 * 30


def test_section_follows_the_stronger_signal() -> None:
    out = _rank([
        _cand("tag", synergy=0.8, likeness=1.0, tags=["typal-ninja"]),
        _cand("like", synergy=0.1, likeness=3.0, seeds=["Cultivate", "Kodama's Reach"]),
        _cand("pop", edhrec_rank=5, staple=True),
        _cand("faint", synergy=0.001, edhrec_rank=5),
        _cand("nothing", edhrec_rank=5),
    ])
    got = {s["key"]: [(c["id"], c["reason"]) for c in s["cards"]] for s in out}
    assert got == {
        "favorites": [],
        "commander": [("id-tag", "ninja"), ("id-faint", "")],
        "similar": [("id-like", "like Cultivate, Kodama's Reach")],
        "staples": [("id-pop", "")],
    }


def test_favorites_come_first_keep_their_reason_and_need_no_signal() -> None:
    out = _rank([
        _cand("fav-tag", synergy=0.8, tags=["typal-ninja"], favorite=True),
        _cand("fav-bare", favorite=True),
        _cand("tag", synergy=0.8, tags=["typal-ninja"]),
    ])
    assert [s["key"] for s in out] == ["favorites", "commander", "similar", "staples"]
    got = {s["key"]: [(c["id"], c["reason"]) for c in s["cards"]] for s in out}
    assert got["favorites"] == [("id-fav-tag", "ninja"), ("id-fav-bare", "")]
    assert got["commander"] == [("id-tag", "ninja")]


def test_sections_sorted_by_score_then_name_and_limited() -> None:
    cands = [_cand(n, edhrec_rank=r, staple=True) for n, r in (("b", 300), ("a", 300), ("c", 1), ("d", 900))]
    [_, _, _, staples] = _rank(cands, limit=3)
    assert [c["id"] for c in staples["cards"]] == ["id-c", "id-a", "id-b"]


def test_card_carries_parts_for_agents() -> None:
    [card] = [c for s in _rank([_cand("a", edhrec_rank=1, staple=True)]) for c in s["cards"]]
    assert set(card) == {"id", "score", "score_parts", "reason"}


def test_popularity_separates_the_top_ranks() -> None:
    pop = [
        score_parts(_cand("x", edhrec_rank=r), DELTAS, CURVE, max_rank=30000)["popularity"]
        for r in (1, 10, 100, 1000, 30000)
    ]
    assert pop[0] == 1.0 and pop[-1] == 0.0
    assert all(a - b > 0.1 for a, b in zip(pop, pop[1:], strict=False))


def test_equal_scores_break_on_edhrec_rank_not_the_alphabet() -> None:
    out = _rank([_cand("Arcane", staple=True), _cand("Sol", edhrec_rank=999, staple=True)])
    assert [c["id"] for c in out[3]["cards"]] == ["id-Sol", "id-Arcane"]


def test_a_near_copy_for_a_full_role_loses_to_a_card_for_a_short_one() -> None:
    copy = _cand("copy", labels=["card_advantage"], likeness=4.0)
    deltas = {"card_advantage": 2, "plan": -5}
    plan = _cand("plan", labels=["plan"], likeness=1.6)
    out = rank_sections([copy, plan], deltas, CURVE, max_rank=1000, limit=5)
    assert [c["id"] for c in out[2]["cards"]] == ["id-plan", "id-copy"]


def test_deck_themes_lift_a_card_and_name_the_reason() -> None:
    out = _rank([_cand("theme", themes=["synergy-treasure"]), _cand("tag", synergy=0.2, tags=["x"])])
    [first, _] = out[1]["cards"]
    assert (first["id"], first["reason"]) == ("id-theme", "synergy treasure")


def test_combo_finishers_lead_with_the_combo_as_reason() -> None:
    out = _rank([_cand("Sieve", synergy=0.2, tags=["x"], combos=2), _cand("one", combos=1)])
    assert [c["reason"] for c in out[1]["cards"]] == ["completes 2 combos", "completes a combo"]


def test_reasons() -> None:
    assert similar_reason(["A", "B", "C", "D"]) == "like A, B +2"
    assert tags_reason(["synergy-token", "ramp"]) == "synergy token"
    assert tags_reason([]) == ""


def test_cast_trigger_boosts_matches_and_demotes_trigger_tag_only_misses() -> None:
    out = _rank([
        _cand("hit", synergy=0.1, triggers=True),
        _cand("miss", synergy=0.8, tags=["cast-trigger"], triggers=False),
        _cand("miss-other", synergy=0.8, tags=["cast-trigger", "typal-ninja"], triggers=False),
    ])
    got = {s["key"]: [(c["id"], c["reason"]) for c in s["cards"]] for s in out}
    assert got["commander"] == [("id-miss-other", "ninja"), ("id-hit", "triggers commander")]
    assert not got["similar"] and not got["staples"]


def test_a_dead_card_scores_zero_and_says_why() -> None:
    out = _rank([
        _cand("signet", synergy=1.0, edhrec_rank=1, tags=["mana"], dead="makes no mana here"),
        _cand("weak", synergy=0.01),
    ])
    cards = next(s["cards"] for s in out if s["key"] == "commander")
    assert [(c["id"], c["reason"]) for c in cards] == [
        ("id-weak", ""), ("id-signet", "makes no mana here"),
    ]
    assert cards[1]["score"] == 0


def test_a_card_type_is_never_the_reason() -> None:
    [card] = [c for s in _rank([_cand("x", themes=["artifact"], tags=["cost-reducer"])]) for c in s["cards"]]
    assert card["reason"] == "cost reducer"
    assert tags_reason(["artifact"]) == ""


def test_a_creature_type_reason_is_just_the_type() -> None:
    assert tags_reason(["typal-zombie"]) == "zombie"
