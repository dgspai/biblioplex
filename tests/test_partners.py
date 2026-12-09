"""Pure-fn tests for ``decklist/partners.py`` — two-commander pairing rules."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from biblioplex.decklist.partners import can_pair, pair_abilities


def _c(name: str, oracle: str, type_line: str = "Legendary Creature — Human") -> SimpleNamespace:
    return SimpleNamespace(name=name, oracle_search=oracle, type_line=type_line)


TYMNA = _c("Tymna the Weaver", "Lifelink\nPartner (You can have two commanders if both have partner.)")
THRASIOS = _c("Thrasios, Triton Hero", "{4}: Scry 1.\nPartner (You can have two commanders if both have partner.)")
PIR = _c("Pir, Imaginative Rascal", "Partner with Toothy, Imaginary Friend (When this creature enters...)\nIf one or more counters...")
TOOTHY = _c("Toothy, Imaginary Friend", "Partner with Pir, Imaginative Rascal (When this creature enters...)\nWhenever you draw...")
WILL = _c("Will the Wise", "Partner—Friends forever (You can have two commanders if both have this ability.)")
DUSTIN = _c("Dustin, Gadget Genius", "Partner—Friends forever (You can have two commanders if both have this ability.)")
ELLIE = _c("Ellie, Brick Master", "Partner—Survivors (You can have two commanders if both have this ability.)")
WILSON = _c("Wilson, Refined Grizzly", "Choose a Background (You can have a Background as a second commander.)")
NOBLE = _c("Noble Heritage", "Commander creatures you own have ...", "Legendary Enchantment — Background")
AMY = _c("Amy Pond", "Doctor's companion (You can have two commanders if the other is the Doctor.)")
DOCTOR = _c("The Tenth Doctor", "Allons-y! ...", "Legendary Creature — Time Lord Doctor")
ROSE = _c("Rose Tyler", "Doctor's companion (...)", "Legendary Creature — Human")
KRENKO = _c("Krenko, Mob Boss", "{T}: Create X 1/1 red Goblin creature tokens...")


def test_pair_ability_parses_every_variant() -> None:
    assert pair_abilities(TYMNA) == {"partner"}
    assert pair_abilities(PIR) == {"with:toothy, imaginary friend"}
    assert pair_abilities(WILL) == {"group:friends forever"}
    assert pair_abilities(WILSON) == {"background"}
    assert pair_abilities(AMY) == {"doctor's companion"}
    assert pair_abilities(KRENKO) == set()
    assert pair_abilities(DOCTOR) == set()


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (TYMNA, THRASIOS),
        (PIR, TOOTHY),
        (WILL, DUSTIN),
        (WILSON, NOBLE),
        (NOBLE, WILSON),
        (AMY, DOCTOR),
        (DOCTOR, AMY),
        (WILSON, _c("Faceless One", "", "Legendary Enchantment Creature — Background")),
    ],
)
def test_legal_pairs(a: SimpleNamespace, b: SimpleNamespace) -> None:
    assert can_pair(a, b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (TYMNA, KRENKO),
        (TYMNA, PIR),
        (PIR, THRASIOS),
        (WILL, ELLIE),
        (TYMNA, WILL),
        (WILSON, TYMNA),
        (AMY, ROSE),
        (KRENKO, NOBLE),
        (TYMNA, TYMNA),
    ],
)
def test_illegal_pairs(a: SimpleNamespace, b: SimpleNamespace) -> None:
    assert not can_pair(a, b)


def test_card_with_two_abilities_pairs_either_way() -> None:
    amy = _c("Amy Pond", "Partner with Rory Williams (...)\nDoctor's companion (...)")
    rory = _c("Rory Williams", "Partner with Amy Pond (...)\nDoctor's companion (...)")
    assert can_pair(amy, rory)
    assert can_pair(amy, DOCTOR)


def test_doctor_with_extra_creature_type_is_not_the_doctor() -> None:
    other = _c("Dalek Doctor", "", "Legendary Creature — Time Lord Doctor Dalek")
    assert not can_pair(AMY, other)
