"""Every deck endpoint must reach the same role targets for the same deck."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from biblioplex.decklist.parser import DeckEntry
from biblioplex.decklist.resolve import ResolvedDeckRow
from biblioplex.routers.decks._common import _tally


def _row(n: int, name: str, cmc: float) -> ResolvedDeckRow:
    row: Any = SimpleNamespace(
        id=n, name=name, cmc=cmc, type_line="Creature", layout="normal", card_faces=None,
        predicted_labels=[], mana_cost="{2}", land_profile=None,
    )
    return ResolvedDeckRow(input_name=name, row=row)


def test_targets_follow_the_commanders_found_in_the_deck() -> None:
    names = {"Tivit": 6, "Cheap": 2, "Bear": 2}
    rows = [_row(i, n, c) for i, (n, c) in enumerate(names.items())]
    main = [DeckEntry(qty=1, name=n) for n in names]

    alone = _tally(main, rows, [], main[:1])
    assert (alone.land_target, alone.targets["plan"]) == (40, 17)
    pair = _tally(main, rows, [], main[:2])
    assert (pair.land_target, pair.targets["plan"]) == (40, 16)  # the bigger commander counts
    assert _tally(main, rows, []).land_target == 37


def test_the_curve_counts_what_a_spell_costs_with_this_commander() -> None:
    rows = [_row(1, "Aminatou", 4), _row(2, "Omniscience", 10), _row(3, "Bear", 2)]
    rows[0].row.oracle_search = (
        "Each enchantment card in your hand has miracle. "
        "Its miracle cost is equal to its mana cost reduced by {4}."
    )
    rows[1].row.type_line, rows[1].row.mana_cost = "Enchantment", "{7}{U}{U}{U}"
    main = [DeckEntry(qty=1, name=r.input_name) for r in rows]
    curve = _tally(main, rows, [], main[:1]).curve
    assert (curve["6"], curve["7+"]) == (1, 0)
    assert _tally(main, rows, []).curve["7+"] == 1


def test_the_land_target_follows_printed_costs() -> None:
    rows = [_row(1, "Aminatou", 4), _row(2, "Shrine", 5)]
    rows[0].row.oracle_search = "Enchantment spells you cast cost {4} less to cast."
    rows[1].row.type_line, rows[1].row.mana_cost = "Enchantment", "{4}{W}"
    main = [DeckEntry(qty=1, name="Aminatou"), DeckEntry(qty=40, name="Shrine")]
    t = _tally(main, rows, [], main[:1])
    assert t.curve["1"] == 40 and t.land_target == 39
