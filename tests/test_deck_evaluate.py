"""Unit tests for the pure deck-evaluation tips engine.

``evaluate_deck`` takes a ``/decks/analyze`` payload and derives a
summary + guide-driven improvement tips (edh-guide.md). Pure function,
no DB — the HTTP wiring at ``GET /decks/:id/evaluate`` is tested
separately once it composes the analyze pipeline.
"""

from __future__ import annotations

import pytest

from biblioplex.decklist.evaluate import evaluate_deck, flex_targets, role_targets


def _analysis(
    *,
    counts: dict[str, int],
    curve: dict[str, int],
    coverage_pct: float | None = None,
    cards: list[dict] | None = None,
    missing_cards: list[dict] | None = None,
) -> dict:
    """Build a minimal analyze-shaped payload for the engine."""
    targets = {
        "ramp": 12,
        "card_advantage": 12,
        "targeted_disrupt": 12,
        "mass_disrupt": 6,
        "plan": 30,
    }
    deltas = {lab: counts.get(lab, 0) - t for lab, t in targets.items()}
    curve_targets = {"1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6+": 5}
    a6 = curve.get("6", 0) + curve.get("7+", 0)
    curve_deltas = {
        k: (a6 if k == "6+" else curve.get(k, 0)) - t
        for k, t in curve_targets.items()
    }
    return {
        "object": "deck_analysis",
        "counts": counts,
        "targets": targets,
        "deltas": deltas,
        "curve": curve,
        "curve_targets": curve_targets,
        "curve_deltas": curve_deltas,
        "pips": {},
        "cards": cards or [],
        "unresolved": [],
        "inventory_summary": (
            {"coverage_pct": coverage_pct} if coverage_pct is not None else None
        ),
        "missing_cards": missing_cards or [],
    }


def _codes(result: dict) -> set[str]:
    return {t["code"] for t in result["tips"]}


def test_healthy_template_deck_has_no_slot_or_land_tips() -> None:
    """A deck that hits every target and 38 lands raises no warnings."""
    counts = {
        "ramp": 12,
        "card_advantage": 12,
        "targeted_disrupt": 12,
        "mass_disrupt": 6,
        "plan": 30,
        "land": 38,
    }
    # 62 nonland spells laid out exactly on the bell, peak at MV2.
    curve = {"0": 0, "1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6": 3, "7+": 2}
    res = evaluate_deck(_analysis(counts=counts, curve=curve))
    assert res["object"] == "deck_evaluation"
    assert res["summary"]["total_cards"] == 100
    assert res["summary"]["lands"] == 38
    assert res["summary"]["curve_peak"] == "2"
    # No under-target, no bad land count, peak already at 2.
    warn_codes = {t["code"] for t in res["tips"] if t["severity"] == "warn"}
    assert warn_codes == set()


def test_underfilled_slots_and_low_lands_produce_tips() -> None:
    counts = {
        "ramp": 2,
        "card_advantage": 0,
        "targeted_disrupt": 1,
        "mass_disrupt": 0,
        "plan": 30,
        "land": 33,
    }
    curve = {"0": 0, "1": 1, "2": 2, "3": 0, "4": 0, "5": 0, "6": 0, "7+": 0}
    res = evaluate_deck(_analysis(counts=counts, curve=curve))
    codes = _codes(res)
    assert "low_lands" in codes
    assert "under_ramp" in codes
    assert "under_card_advantage" in codes
    assert "under_targeted_disrupt" in codes
    assert "under_mass_disrupt" in codes
    # The ramp tip names the concrete gap (need 10 more: 2 -> 12).
    ramp_tip = next(t for t in res["tips"] if t["code"] == "under_ramp")
    assert "10" in ramp_tip["message"]


def test_five_drop_allergy_and_off_peak_curve() -> None:
    counts = {
        "ramp": 12,
        "card_advantage": 12,
        "targeted_disrupt": 12,
        "mass_disrupt": 6,
        "plan": 30,
        "land": 38,
    }
    # Peak sits at MV5, and MV5 is over its guide cap of 5.
    curve = {"0": 0, "1": 2, "2": 3, "3": 4, "4": 5, "5": 20, "6": 3, "7+": 2}
    res = evaluate_deck(_analysis(counts=counts, curve=curve))
    codes = _codes(res)
    assert "five_drop_allergy" in codes
    assert "curve_off_peak" in codes
    assert res["summary"]["curve_peak"] == "5"


def test_overlap_counts_multilabel_cards_qty_weighted() -> None:
    counts = {
        "ramp": 12,
        "card_advantage": 12,
        "targeted_disrupt": 12,
        "mass_disrupt": 6,
        "plan": 30,
        "land": 38,
    }
    curve = {"0": 0, "1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6": 3, "7+": 2}
    cards = [
        {"id": "1", "name": "Dual Hat", "qty": 2, "predicted_labels": ["ramp", "card_advantage"]},
        {"id": "2", "name": "Single", "qty": 1, "predicted_labels": ["plan"]},
        {"id": "3", "name": "Bare", "qty": 1, "predicted_labels": []},
    ]
    res = evaluate_deck(_analysis(counts=counts, curve=curve, cards=cards))
    assert res["summary"]["overlap"] == 2  # only the dual, qty-weighted
    assert "overlap" in _codes(res)


def test_no_overlap_tip_when_no_multilabel() -> None:
    counts = {
        "ramp": 12, "card_advantage": 12, "targeted_disrupt": 12,
        "mass_disrupt": 6, "plan": 30, "land": 38,
    }
    curve = {"0": 0, "1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6": 3, "7+": 2}
    cards = [{"id": "1", "name": "Single", "qty": 1, "predicted_labels": ["ramp"]}]
    res = evaluate_deck(_analysis(counts=counts, curve=curve, cards=cards))
    assert res["summary"]["overlap"] == 0
    assert "overlap" not in _codes(res)


def test_coverage_tip_when_inventory_partial() -> None:
    counts = {
        "ramp": 12,
        "card_advantage": 12,
        "targeted_disrupt": 12,
        "mass_disrupt": 6,
        "plan": 30,
        "land": 38,
    }
    curve = {"0": 0, "1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6": 3, "7+": 2}
    res = evaluate_deck(_analysis(counts=counts, curve=curve, coverage_pct=72.0))
    assert "partial_ownership" in _codes(res)
    assert res["summary"]["coverage_pct"] == 72.0


def _missing(name: str, qty: int = 1) -> dict:
    return {"name": name, "qty_missing": qty}


def _ownership_message(missing: list[dict]) -> str:
    counts = {"ramp": 12, "card_advantage": 12, "targeted_disrupt": 12,
              "mass_disrupt": 6, "plan": 30, "land": 38}
    curve = {"1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6": 5}
    res = evaluate_deck(
        _analysis(counts=counts, curve=curve, coverage_pct=89.0, missing_cards=missing)
    )
    return next(t["message"] for t in res["tips"] if t["code"] == "partial_ownership")


def test_coverage_tip_names_the_missing_cards() -> None:
    msg = _ownership_message([_missing("Sol Ring"), _missing("Island", 2)])
    assert msg == "You own 89% of this deck. Missing: Sol Ring, 2 Island."


def test_coverage_tip_caps_the_list() -> None:
    msg = _ownership_message([_missing(f"Card {i}") for i in range(13)])
    assert msg.endswith("Card 9, +3 more.")
    assert "Card 10" not in msg


def test_land_target_follows_curve_and_commander_mv() -> None:
    from biblioplex.decklist.evaluate import land_target

    low = {"1": 20, "2": 30, "3": 10}  # avg < 2.5
    mid = {"2": 20, "3": 20, "4": 10}  # 2.5..3.5
    high = {"4": 20, "5": 20, "7+": 10}  # > 3.5
    assert land_target(low) == 34
    assert land_target(mid) == 37
    assert land_target(high) == 39
    assert land_target(low, commander_cmc=5) == 40
    assert land_target({}) == 37


def test_ramp_past_the_template_trims_a_big_commanders_lands() -> None:
    from biblioplex.decklist.evaluate import land_target

    mid = {"2": 20, "3": 20, "4": 10}
    targets = [land_target(mid, commander_cmc=6, ramp=r) for r in (0, 12, 13, 14, 16, 20, 40)]
    assert targets == [40, 40, 40, 39, 38, 36, 36]
    assert land_target(mid, commander_cmc=3, ramp=30) == 37  # cheap commanders follow the curve


def test_land_tip_uses_payload_land_target_and_mdfc() -> None:
    counts = {"ramp": 12, "card_advantage": 12, "targeted_disrupt": 12,
              "mass_disrupt": 6, "plan": 30, "land": 34}
    curve = {"0": 0, "1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6": 3, "7+": 2}
    a = _analysis(counts=counts, curve=curve)
    a["land_target"] = 34
    assert "low_lands" not in _codes(evaluate_deck(a))
    a["land_target"] = 35
    a["lands"] = {"mdfc": 1.48}  # two untapped MDFCs ≈ 1.5 lands
    assert "low_lands" not in _codes(evaluate_deck(a))
    a["land_target"] = 38
    tip = next(t for t in evaluate_deck(a)["tips"] if t["code"] == "low_lands")
    assert tip["message"] == "Only 34 lands. Aim for 38."
    assert "mandate" not in tip["message"]


def test_role_targets_plan_is_the_remainder() -> None:
    t = role_targets(37)
    assert t["plan"] == 99 - 37 - 42
    assert sum(t.values()) + 37 == 99


def test_role_targets_two_commanders_and_floor() -> None:
    assert role_targets(37, commanders=2)["plan"] == 98 - 37 - 42
    assert role_targets(60)["plan"] == 0


def test_on_theme_cards_may_take_a_role_past_its_target() -> None:
    targets = {"ramp": 12, "plan": 20, "mass_disrupt": 6}
    # 23 ramp, 20 on theme: no surplus; plan keeps what it has.
    out, flexed = flex_targets(targets, {"ramp": 23, "plan": 19}, {"ramp": 20, "plan": 9})
    assert out == {"ramp": 23, "plan": 19, "mass_disrupt": 6} and flexed == {"ramp"}
    # Only 4 on theme: the other 7 are still too many.
    out, _ = flex_targets(targets, {"ramp": 23, "plan": 5}, {"ramp": 4})
    assert out["ramp"] == 16 and out["plan"] == 16
    assert flex_targets(targets, {"ramp": 9}, {"ramp": 9}) == (targets, set())


@pytest.mark.parametrize(("searchers", "basics", "warned"), [(25, 16, True), (16, 16, False)])
def test_too_few_basics_for_the_cards_that_search_for_them(
    searchers: int, basics: int, warned: bool
) -> None:
    lands = {"basic_searchers": searchers, "categories": {"basic": basics}}
    tips = {t["code"]: t["message"] for t in evaluate_deck({"lands": lands})["tips"]}
    assert ("few_basics" in tips) is warned
    if warned:
        assert tips["few_basics"] == "25 cards search for basics; the deck has 16."
