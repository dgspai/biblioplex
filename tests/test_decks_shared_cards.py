"""``GET /decks/{id}/shared-cards`` — cards with too few copies for every deck that runs them."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from biblioplex.decks import service as deck_service

DECK = "11111111-1111-1111-1111-111111111111"


def _conn(rows: list[dict]) -> AsyncMock:
    res = MagicMock()
    res.mappings.return_value.all.return_value = rows
    conn = AsyncMock()
    conn.execute.return_value = res
    return conn


@pytest.mark.asyncio
async def test_each_card_names_the_other_decks_and_the_copies_owned() -> None:
    conn = _conn([
        {"oracle_id": "o1", "name": "Skullclamp", "owned": 1, "deck_id": "k", "deck_name": "Krenko"},
        {"oracle_id": "o1", "name": "Skullclamp", "owned": 1, "deck_id": "t", "deck_name": "Tivit"},
        {"oracle_id": "o2", "name": "Watery Grave", "owned": 1, "deck_id": "t", "deck_name": "Tivit"},
    ])
    out = await deck_service.shared_cards(conn, DECK)
    assert out["data"] == [
        {"oracle_id": "o1", "name": "Skullclamp", "owned": 1,
         "decks": [{"id": "k", "name": "Krenko"}, {"id": "t", "name": "Tivit"}]},
        {"oracle_id": "o2", "name": "Watery Grave", "owned": 1,
         "decks": [{"id": "t", "name": "Tivit"}]},
    ]
    sql, params = conn.execute.call_args.args
    assert params == {"deck_id": DECK}
    assert "basic %land%" in str(sql).lower() and "sideboard" in str(sql)
    assert "pool_versions" in str(sql)  # two decks of one pool share their cards on purpose
