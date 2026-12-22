"""What a spell costs under the commander's own discount."""

from __future__ import annotations

import pytest

from biblioplex.decklist.commander_cost import spell_cost

AMINATOU = (
    "At the beginning of your upkeep, surveil 2.\nEach enchantment card in your hand has miracle. "
    "Its miracle cost is equal to its mana cost reduced by {4}."
)
BARAL = "Instant and sorcery spells you cast cost {1} less to cast."
UR_DRAGON = (
    "Eminence — As long as The Ur-Dragon is in the command zone or on the battlefield, "
    "other Dragon spells you cast cost {1} less to cast."
)
THRYX = "Spells you cast with mana value 5 or greater cost {1} less to cast and can't be countered."
ANIMAR = "Creature spells you cast cost {1} less to cast for each +1/+1 counter on Animar."
GRAND_ARBITER = "White spells you cast cost {1} less to cast."

CASES = [
    (AMINATOU, "Enchantment", 6, "{4}{W}{W}", 2),
    (AMINATOU, "Enchantment — Aura", 3, "{1}{U}{U}", 2),  # only generic mana shrinks
    (AMINATOU, "Artifact", 6, "{6}", 6),
    (AMINATOU, "Enchantment Land", 0, "", 0),
    (BARAL, "Sorcery", 3, "{2}{U}", 2),
    (BARAL, "Creature — Wizard", 3, "{2}{U}", 3),
    (UR_DRAGON, "Creature — Dragon", 5, "{3}{R}{R}", 4),
    (UR_DRAGON, "Creature — Elf", 5, "{3}{R}{R}", 5),
    (THRYX, "Sorcery", 5, "{3}{U}{U}", 4),
    (THRYX, "Sorcery", 4, "{2}{U}{U}", 4),
    (ANIMAR, "Creature — Elf", 4, "{3}{G}", 4),  # depends on the board
    (GRAND_ARBITER, "Sorcery", 4, "{3}{W}", 4),  # colour is not on the type line
    ("Flying", "Sorcery", 4, "{3}{W}", 4),
]


@pytest.mark.parametrize(("text", "type_line", "cmc", "mana_cost", "expected"), CASES)
def test_cost(text: str, type_line: str, cmc: float, mana_cost: str, expected: float) -> None:
    assert spell_cost([text])(type_line, cmc, mana_cost) == expected


def test_missing_data_is_the_printed_cost() -> None:
    cost = spell_cost([AMINATOU, None])
    assert cost("Enchantment", None, None) == 0
    assert cost("Enchantment", 5, None) == 5
