"""The bracket ladder: signal counts in, a 1-5 estimate with reasons out."""

from __future__ import annotations

import pytest

from biblioplex.decklist.bracket import SIGNALS, estimate_bracket, game_changer_limit


@pytest.mark.parametrize(
    ("counts", "combos", "bracket"),
    [
        ({}, 0, 1),
        ({"tutors": 1}, 0, 2),
        ({"fast_mana": 1}, 0, 2),
        ({"game_changers": 1}, 0, 3),
        ({"extra_turns": 1}, 0, 3),
        ({"fast_mana": 2}, 0, 3),
        ({"tutors": 3}, 0, 3),
        ({"game_changers": 3}, 0, 3),
        ({"game_changers": 4}, 0, 4),
        ({"mld": 1}, 0, 4),
        ({}, 1, 4),
        ({"fast_mana": 2}, 9, 4),  # combos alone never make a deck cEDH
        ({"fast_mana": 3}, 0, 3),
        ({"fast_mana": 3}, 1, 5),
    ],
)
def test_ladder(counts: dict[str, int], combos: int, bracket: int) -> None:
    assert estimate_bracket(counts, combos).bracket == bracket


def test_every_signal_is_reported_even_at_zero() -> None:
    e = estimate_bracket({"tutors": 2}, 0)
    assert e.signals == {**dict.fromkeys(SIGNALS, 0), "tutors": 2, "combos": 0}


def test_notes_name_what_set_the_bracket() -> None:
    assert estimate_bracket({"game_changers": 4, "mld": 1}, 2).notes == [
        "2 combos", "4 game changers", "1 mass land denial card",
    ]
    assert estimate_bracket({"fast_mana": 3}, 1).notes == ["1 combo", "3 fast mana cards"]
    assert estimate_bracket({}, 0).notes == []


@pytest.mark.parametrize(
    ("counts", "enabled", "noted"),
    [({"fast_mana": 1}, False, True), ({"mld": 1}, False, False), ({"fast_mana": 1}, True, False)],
)
def test_low_brackets_say_when_combos_are_not_ingested(
    counts: dict[str, int], enabled: bool, noted: bool
) -> None:
    notes = estimate_bracket(counts, 0, combos_enabled=enabled).notes
    assert any("combos signal disabled" in n for n in notes) is noted


def test_game_changer_limit_follows_the_ladder() -> None:
    assert [game_changer_limit(b) for b in (None, 1, 2, 3, 4, 5)] == [None, 0, 0, 3, None, None]
