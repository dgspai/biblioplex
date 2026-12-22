"""Card rows carry the cheapest printing's price, not the stored printing's."""

from __future__ import annotations

from sqlalchemy.dialects import postgresql

from biblioplex.dsl.cards_table import CARD_PAYLOAD
from biblioplex.routers.cards import _COLLECTION_SQL
from tests.web_assets import app_js


def test_payload_adds_the_cheapest_price() -> None:
    sql = str(CARD_PAYLOAD.compile(dialect=postgresql.dialect()))
    assert "cards.raw ||" in sql and "cards.price_usd" in sql
    assert "'price_usd', price_usd" in str(_COLLECTION_SQL)


def test_lists_show_it() -> None:
    js = app_js()
    build = js[js.index("const _BUILD_LIST_PROJ") :]
    assert "price_usd" in build[: build.index(";")]
    assert "usd: c.price_usd" in build and "c.prices" not in build
