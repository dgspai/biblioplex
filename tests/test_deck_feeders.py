"""Cards that set off or copy a commander's trigger get credit, landfall the most."""

from __future__ import annotations

import re

import pytest

from biblioplex.decklist.feeders import (
    COPIES_TRIGGER_RE,
    COPY_BOOST,
    has_repeating_trigger,
    lifts_for,
)
from biblioplex.decklist.recommendations import Candidate, rank_sections


def test_landfall_leads_then_its_feeders_then_other_triggers() -> None:
    out = lifts_for({"lifegain-matters", "landfall", "ramp"})
    boost = {x.reason: x.boost for x in out}
    assert boost["landfall"] > boost["feeds landfall"] >= boost["lifegain"]
    assert boost["lifegain"] > boost["feeds lifegain"] >= COPY_BOOST
    assert out[0].reason == "landfall" and list(boost.values()) == sorted(boost.values())[::-1]
    assert lifts_for({"ramp"}) == []


@pytest.mark.parametrize(("text", "copies"), [
    ("{2}, {T}: Copy target triggered ability you control.", True),
    ("Copy target activated or triggered ability you control.", True),
    ("Copy target activated or triggered ability you control from an enchantment source.", False),
    ("If a triggered ability of another creature you control of the chosen type triggers, it", True),
    ("If a triggered ability of a creature you control with power 2 or less triggers, that", False),
    ("If a creature dying causes a triggered ability of a permanent you control to trigger", False),
])
def test_only_copiers_without_conditions_count(text: str, copies: bool) -> None:
    assert bool(re.search(COPIES_TRIGGER_RE, text, re.I)) is copies


def test_a_one_time_trigger_is_not_worth_copying() -> None:
    assert has_repeating_trigger([None, "Whenever a land enters, draw."])
    assert not has_repeating_trigger(["When this creature enters, draw a card."])


def test_a_feeder_is_filed_for_the_commander_and_says_why() -> None:
    def card(name: str, **kw: object) -> Candidate:
        return Candidate(id=name, name=name, labels=["ramp"], cmc=3, edhrec_rank=50, synergy=0.0,
                         likeness=0.0, staple=True, **kw)  # type: ignore[arg-type]

    out = rank_sections(
        [card("Harrow", lift=0.4, lift_reason="feeds landfall"), card("Rock")],
        {}, {}, max_rank=1000, limit=5,
    )
    by_key = {s["key"]: s["cards"] for s in out}
    assert by_key["commander"][0]["reason"] == "feeds landfall"
    assert by_key["commander"][0]["score"] > by_key["staples"][0]["score"]


def test_a_reanimator_is_fed_by_cards_that_fill_the_graveyard_by_name() -> None:
    feeds = next(x for x in lifts_for({"reanimate-creature"}) if x.reason == "feeds reanimation")
    assert feeds.tags == ("tutor-to-graveyard",)
