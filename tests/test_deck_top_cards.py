"""Pure top-cards section assembly: order, dedupe, reasons, limit."""

from __future__ import annotations

from biblioplex.decklist.top_cards import (
    assemble_sections,
    by_fit,
    similar_reason,
    stat_fit,
    tags_reason,
)


def _c(i: int) -> dict[str, str]:
    return {"id": f"id-{i}", "name": f"Card {i}"}


def test_sections_keep_fixed_order_even_when_empty() -> None:
    out = assemble_sections(commander=[], similar=[], staples=[], limit=5)
    assert [s["key"] for s in out] == ["commander", "similar", "staples"]
    assert all(s["cards"] == [] for s in out)


def test_card_appears_only_in_first_section_that_lists_it() -> None:
    out = assemble_sections(
        commander=[(_c(1), "a")],
        similar=[(_c(1), "b"), (_c(2), "c")],
        staples=[(_c(2), ""), (_c(3), "")],
        limit=5,
    )
    ids = {s["key"]: [c["id"] for c in s["cards"]] for s in out}
    assert ids == {"commander": ["id-1"], "similar": ["id-2"], "staples": ["id-3"]}


def test_limit_counts_after_dedupe() -> None:
    out = assemble_sections(
        commander=[(_c(1), "")],
        similar=[(_c(1), ""), (_c(2), ""), (_c(3), "")],
        staples=[],
        limit=2,
    )
    assert [c["id"] for c in out[1]["cards"]] == ["id-2", "id-3"]


def test_reason_rides_on_the_card() -> None:
    out = assemble_sections(commander=[(_c(1), "tokens")], similar=[], staples=[], limit=5)
    assert out[0]["cards"][0] == {"id": "id-1", "name": "Card 1", "reason": "tokens"}


def test_similar_reason_names_two_then_counts_the_rest() -> None:
    assert similar_reason(["Cultivate"]) == "like Cultivate"
    assert similar_reason(["Cultivate", "Kodama's Reach"]) == "like Cultivate, Kodama's Reach"
    assert similar_reason(["A", "B", "C", "D"]) == "like A, B +2"


def test_tags_reason_humanises_the_two_rarest_tags() -> None:
    assert tags_reason(["synergy-token", "sacrifice-outlet", "ramp"]) == "synergy token, sacrifice outlet"
    assert tags_reason([]) == ""


DELTAS = {"ramp": 2, "card_advantage": -1, "plan": -2}
CURVE = {"1": 0, "2": -3, "3": 4, "4": 0, "5": 0, "6+": 0}


def _spell(name: str, labels: list[str], cmc: float) -> dict[str, object]:
    return {"id": name, "name": name, "predicted_labels": labels, "cmc": cmc}


def test_stat_fit_rewards_short_slots_and_curve_gaps() -> None:
    assert stat_fit(_spell("a", ["card_advantage"], 2), DELTAS, CURVE) == 2
    assert stat_fit(_spell("b", ["ramp"], 3), DELTAS, CURVE) == -2
    assert stat_fit(_spell("c", [], 4), DELTAS, CURVE) == 0
    assert stat_fit(_spell("d", ["ramp", "card_advantage"], 0), DELTAS, CURVE) == 0


def test_by_fit_reorders_stably_within_the_pool() -> None:
    ranked = [
        (_spell("ramp3", ["ramp"], 3), ""),
        (_spell("plain4", [], 4), ""),
        (_spell("draw2", ["card_advantage"], 2), ""),
        (_spell("plain4b", [], 4), ""),
    ]
    got = [c["name"] for c, _ in by_fit(ranked, DELTAS, CURVE)]
    assert got == ["draw2", "plain4", "plain4b", "ramp3"]
