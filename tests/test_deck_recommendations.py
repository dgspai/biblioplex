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
    assert neutral["score"] == 10  # fit 0.5 * 20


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
        "commander": [("id-tag", "typal ninja"), ("id-faint", "")],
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
    assert got["favorites"] == [("id-fav-tag", "typal ninja"), ("id-fav-bare", "")]
    assert got["commander"] == [("id-tag", "typal ninja")]


def test_sections_sorted_by_score_then_name_and_limited() -> None:
    cands = [_cand(n, edhrec_rank=r, staple=True) for n, r in (("b", 300), ("a", 300), ("c", 1), ("d", 900))]
    [_, _, _, staples] = _rank(cands, limit=3)
    assert [c["id"] for c in staples["cards"]] == ["id-c", "id-a", "id-b"]


def test_card_carries_parts_for_agents() -> None:
    [card] = [c for s in _rank([_cand("a", edhrec_rank=1, staple=True)]) for c in s["cards"]]
    assert set(card) == {"id", "score", "score_parts", "reason"}


def test_reasons() -> None:
    assert similar_reason(["A", "B", "C", "D"]) == "like A, B +2"
    assert tags_reason(["synergy-token", "ramp"]) == "synergy token"
    assert tags_reason([]) == ""


def test_cast_trigger_boosts_matches_and_demotes_trigger_tag_only_misses() -> None:
    out = _rank([
        _cand("hit", synergy=0.1, triggers=True),
        _cand("miss", synergy=0.8, tags=["cast trigger"], triggers=False),
        _cand("miss-other", synergy=0.8, tags=["cast trigger", "typal-ninja"], triggers=False),
    ])
    got = {s["key"]: [(c["id"], c["reason"]) for c in s["cards"]] for s in out}
    assert got["commander"] == [("id-miss-other", "typal ninja"), ("id-hit", "triggers commander")]
    assert not got["similar"] and not got["staples"]
