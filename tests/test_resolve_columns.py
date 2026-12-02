"""The deck-row fetch selects exactly the columns the module declares."""

from __future__ import annotations

import re

from biblioplex.decklist.resolve import _DECK_ROW_COLUMNS, _RESOLVE_AND_FETCH_SQL


def test_fetch_selects_every_declared_column() -> None:
    selected = set(
        re.findall(
            r"\bc\.(\w+)",
            _RESOLVE_AND_FETCH_SQL.split("SELECT r.ord")[1].split("FROM resolved r")[0],
        )
    )
    assert selected == set(_DECK_ROW_COLUMNS)
