"""Cards that do nothing in a deck: mana they cannot make, lands they cannot find, colours they cannot discount."""

from __future__ import annotations

import pytest

from biblioplex.decklist.dead_cards import DEAD_TEXT, dead_code, discounts_other_colors

ANY = ["B", "G", "R", "U", "W"]
IDENTITY = "{T}: Add one mana of any color in your commander's color identity."
BASIC = "Search your library for a basic land card, put it onto the battlefield tapped, then shuffle."
DELTA = "Search your library for an Island or Swamp card, put it onto the battlefield, then shuffle."


def _code(text: str, ci: list[str] | None, type_line: str = "Land", **kw: object) -> str:
    args: dict[str, object] = {"produced": None, "labels": [], "has_wastes": False, **kw}
    return dead_code(type_line, text, ci=ci, **args)  # type: ignore[arg-type]


def test_identity_mana_is_nothing_for_a_colourless_commander() -> None:
    assert _code(IDENTITY, [], produced=ANY) == "no_usable_mana"
    assert _code(IDENTITY, [], "Artifact", produced=ANY, labels=["ramp"]) == "no_usable_mana"
    assert _code(IDENTITY, ["G"], produced=ANY) == ""
    assert _code("{T}: Add {C}.\n{1}, " + IDENTITY, [], produced=[*ANY, "C"]) == ""


@pytest.mark.parametrize("text", [
    "{T}: Add one mana of any color among legendary creatures and planeswalkers you control.",
    "{T}: Choose a color. Add an amount of mana of that color equal to your devotion to that color.",
    "{T}: Choose a color of a card in your graveyard. Add one mana of that color.",
    "{T}: Add one mana of any of the exiled card's colors.",
    "{T}, Mill a card: For each colored mana symbol in the milled card's mana cost, add one mana of that color.",
])
def test_mana_read_off_your_own_colours_needs_a_colour(text: str) -> None:
    assert _code(text, [], "Artifact", produced=ANY, labels=["ramp"]) == "no_usable_mana"
    assert _code(text, ["G"], "Artifact", produced=ANY, labels=["ramp"]) == ""


# Urborg and Yavimaya fit a colourless deck and give its Wastes a colour.
@pytest.mark.parametrize("text", [
    "{T}: Add one mana of any color that a land an opponent controls could produce.",
    "{T}: Add one mana of any color that a basic land you control could produce.",
    "{T}: Add X mana in any combination of colors, where X is the number of basic land types among lands you control.",
    "Whenever a basic land is tapped for mana of the chosen color, its controller adds an additional one mana.",
])
def test_mana_read_off_lands_is_kept(text: str) -> None:
    assert _code(text, [], "Artifact", produced=ANY, labels=["ramp"]) == ""


def test_any_colour_pays_generic_costs() -> None:
    assert _code("{T}: Add one mana of any color.", [], produced=ANY) == ""


def test_a_basic_search_needs_a_basic_the_deck_can_run() -> None:
    assert _code(BASIC, []) == "no_land_to_find"
    assert _code(BASIC, [], has_wastes=True) == ""
    assert _code(BASIC, ["G"]) == ""


def test_a_typed_search_needs_one_of_its_colours() -> None:
    assert _code(DELTA, []) == _code(DELTA, ["G"]) == "no_land_to_find"
    assert _code(DELTA, ["G", "U"]) == ""
    assert _code("Search your library for a basic Forest, Plains, or Island card", ["B"]) == "no_land_to_find"


@pytest.mark.parametrize(("text", "kw"), [
    ("{T}: Add {C}.\n" + BASIC, {"produced": ["C"]}),
    ("Search your library for a basic land card or Cave card, reveal it.", {}),
    ("That player may search their library for a basic land card.", {}),
    (BASIC, {"type_line": "Artifact Creature", "labels": ["ramp"]}),
    (BASIC, {"type_line": "Artifact — Equipment", "labels": ["ramp"]}),
    (BASIC, {"type_line": "Artifact", "labels": ["ramp", "targeted_disrupt"]}),
])
def test_a_card_with_another_job_is_not_dead(text: str, kw: dict[str, object]) -> None:
    assert _code(text, [], **kw) == ""


def test_a_ramp_spell_that_only_searches_is_dead() -> None:
    assert _code(BASIC, [], "Artifact", labels=["ramp"]) == "no_land_to_find"


def test_a_discount_on_a_colour_the_deck_lacks_is_nothing() -> None:
    jet = "Black spells you cast cost {1} less to cast."
    assert _code(jet, ["G", "W"], "Artifact", labels=["ramp"]) == "no_spell_to_discount"
    assert _code(jet, [], "Artifact", labels=["ramp"]) == "no_spell_to_discount"
    assert _code(jet, ["B", "G"], "Artifact", labels=["ramp"]) == ""


@pytest.mark.parametrize("text", [
    "Black creature spells you cast cost {1} less to cast.\nWhenever you cast a creature spell, you gain 1 life.",
    "Flying\nBlack spells you cast cost {1} less to cast.",
    "Artifact spells you cast cost {1} less to cast.",
])
def test_a_discount_with_another_job_or_no_colour_is_kept(text: str) -> None:
    assert _code(text, ["G"], "Artifact", labels=["ramp"]) == ""


def test_unknown_commander_judges_nothing_and_every_code_has_words() -> None:
    assert _code(IDENTITY, None, produced=ANY) == ""
    assert set(DEAD_TEXT) == {"no_usable_mana", "no_land_to_find", "no_spell_to_discount"}


VERGE = "{T}: Add {C}.\n{2}, {T}, Sacrifice this land: Search your library for a Forest card and a Plains card."


def test_a_colourless_land_whose_search_finds_nothing_is_dead() -> None:
    assert _code(VERGE, ["U", "B"], produced=["C"]) == "no_land_to_find"
    assert _code(VERGE, ["G"], produced=["C"]) == ""
    assert _code("{T}: Add {C}. " + BASIC, ["U"], produced=["C"]) == ""
    assert _code("{T}: Add {C}.", ["U"], produced=["C"]) == ""


@pytest.mark.parametrize(("text", "ci", "other"), [
    ("Black creature spells you cast cost {1} less to cast.\nWhenever you cast a creature spell,", ["U", "R"], True),
    ("Black creature spells you cast cost {1} less to cast.", ["B"], False),
    ("Blue spells and red spells you cast cost {1} less to cast.", ["B", "R"], False),
    ("Blue spells and red spells you cast cost {1} less to cast.", ["B"], True),
    ("Black spells you cast cost {B} more to cast.", ["R"], False),
    ("Artifact spells you cast cost {1} less to cast.", ["R"], False),
    ("Black creature spells you cast cost {1} less to cast.", None, False),
])
def test_a_discount_for_other_colours_is_no_ramp(text: str, ci: list[str] | None, other: bool) -> None:
    assert discounts_other_colors(text, ci) is other
