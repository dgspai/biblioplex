"""Commander cast-trigger parsing: oracle text -> predicate over (type_line, mana value)."""

from __future__ import annotations

import pytest

from biblioplex.decklist.cast_trigger import cast_trigger

YSHTOLA = (
    "Whenever you cast a noncreature spell with mana value 3 or greater, Y'shtola deals "
    "2 damage to each opponent and you gain 2 life."
)
INSTANT_SORCERY = "Whenever you cast an instant or sorcery spell, copy it."
LESS = "Whenever you cast a spell with mana value 2 or less, draw a card."

CASES = [
    (YSHTOLA, "Sorcery", 3, True),
    (YSHTOLA, "Sorcery", 2, False),
    (YSHTOLA, "Artifact", 4, True),
    (YSHTOLA, "Creature — Elf", 5, False),
    (YSHTOLA, "Land", 3, False),
    (INSTANT_SORCERY, "Instant", 1, True),
    (INSTANT_SORCERY, "Sorcery", 6, True),
    (INSTANT_SORCERY, "Enchantment", 2, False),
    (LESS, "Creature — Elf", 2, True),
    (LESS, "Creature — Elf", 3, False),
    ("Whenever you cast an enchantment spell, draw.", "Enchantment — Aura", 3, True),
    ("Whenever you cast a historic spell, scry 1.", "Legendary Creature", 3, True),
    ("Whenever you cast a historic spell, scry 1.", "Sorcery", 3, False),
]


@pytest.mark.parametrize(("text", "type_line", "cmc", "expected"), CASES)
def test_predicate(text: str, type_line: str, cmc: float, expected: bool) -> None:
    test = cast_trigger([text])
    assert test is not None
    assert test(type_line, cmc) is expected


def test_no_trigger_is_none() -> None:
    assert cast_trigger(["Flying", None, ""]) is None
    assert cast_trigger(["Whenever you cast a multicolored spell, draw."]) is None


def test_partners_union() -> None:
    test = cast_trigger([YSHTOLA, INSTANT_SORCERY])
    assert test is not None
    assert test("Instant", 1) and test("Artifact", 3) and not test("Creature", 2)
