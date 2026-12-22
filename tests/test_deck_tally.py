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
