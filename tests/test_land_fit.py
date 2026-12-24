"""How well a land serves a deck: the colours it makes there, then how it enters."""

from __future__ import annotations

from biblioplex.decklist.land_fit import land_synergy

UB = ["U", "B"]
ANY = ["B", "C", "G", "R", "U", "W"]
CHOSEN = ("As this land enters, choose a creature type.\n{T}: Add {C}.\n{T}: Add one mana of any "
          "color. Spend this mana only to cast a creature spell of the chosen type.")
PYLONS = "When this land enters, surveil 1.\n{T}: Add {C}.\n{1}, {T}: Add one mana of any color."
DELTA = "{T}, Pay 1 life, Sacrifice this land: Search your library for an Island or Swamp card."
WILDS = "{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped."


def _syn(text: str = "", produced: list[str] | None = None, etb: str = "untapped",
         ci: list[str] | None = UB, extra: float = 0.0, typal: bool = False,
         has_wastes: bool = False) -> float:
    return land_synergy(text, etb, produced, ci, extra=extra, typal=typal, has_wastes=has_wastes)


def test_colours_come_first_then_speed_then_extras() -> None:
    dual, tapped_dual = _syn(produced=UB, etb="conditional"), _syn(produced=UB, etb="tapped")
    basic, colorless = _syn(produced=["U"]), _syn(produced=["C"])
    assert dual > tapped_dual > basic > _syn(PYLONS, ANY, extra=0.45) - 0.1 > colorless
    assert dual > _syn(PYLONS, ANY, extra=1.0)


def test_a_fetch_is_worth_the_colours_it_can_find() -> None:
    assert _syn(DELTA) == _syn(produced=UB)
    assert _syn(DELTA, ci=["R", "G"]) < _syn(produced=["R"], ci=["R", "G"])
    assert _syn(WILDS) == _syn(produced=UB, etb="tapped")


def test_restricted_mana_counts_in_full_only_for_a_creature_type_deck() -> None:
    assert _syn(CHOSEN, ANY) < _syn(produced=UB)
    assert _syn(CHOSEN, ANY, typal=True) == _syn(produced=UB)


def test_no_colours_to_serve_leaves_speed_and_extras() -> None:
    assert _syn(produced=["C"], ci=[]) > _syn(produced=["C"], ci=[], etb="tapped")
    assert 0 <= _syn(produced=ANY, ci=None) <= 1


def test_a_colourless_deck_pays_best_with_colourless_mana() -> None:
    waste, rainbow, maze = _syn(produced=["C"], ci=[]), _syn(produced=ANY[:1] + ["G"], ci=[]), _syn(ci=[])
    assert waste > rainbow > maze


def test_a_land_whose_search_finds_nothing_ranks_below_a_plain_one() -> None:
    panorama = "{T}: Add {C}.\n{1}, {T}, Sacrifice this land: Search your library for a basic Forest card."
    assert _syn(panorama, ["C"], ci=[]) < _syn(produced=["C"], ci=[])
    basic = "{T}: Add {C}.\n{2}, {T}, Sacrifice this land: Search your library for up to two basic land cards."
    assert _syn(basic, ["C"], ci=[]) < _syn(produced=["C"], ci=[])
    assert _syn(basic, ["C"], ci=[], has_wastes=True) == _syn(produced=["C"], ci=[])
