"""/favorites: mark cards (by oracle id) as favorites, list them, unmark them."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi_mcp import FastApiMCP
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects import postgresql

from biblioplex.config import Settings
from biblioplex.dsl.compiler import compile_ast
from biblioplex.dsl.parser import parse
from biblioplex.main import create_app

_SOL = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def app() -> FastAPI:
    return create_app(settings=Settings.model_construct(
        database_url="postgresql+psycopg://placeholder/placeholder",
        hf_embed_model="sentence-transformers/all-MiniLM-L6-v2",
        hf_embed_dim=384, hf_embed_device="cpu", embed_batch=256,
        bulk_source_type="default_cards", web_concurrency=1,
        cors_origins="*", log_level="INFO",
    ))


def _engine(*results: Any) -> tuple[MagicMock, AsyncMock]:
    conn = AsyncMock()
    conn.execute.side_effect = list(results)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=None)
    engine = MagicMock()
    engine.connect.return_value = ctx
    engine.begin.return_value = ctx
    return engine, conn


def _first(row: Any) -> MagicMock:
    res = MagicMock()
    res.first.return_value = row
    return res


async def _call(app: FastAPI, method: str, path: str) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        return await c.request(method, path)


@pytest.mark.asyncio
async def test_oracle_ids_lists_every_favorite(app: FastAPI) -> None:
    rows = MagicMock()
    rows.all.return_value = [MagicMock(oracle_id=_SOL)]
    app.state.read_engine, conn = _engine(rows)
    resp = await _call(app, "GET", "/favorites/oracle-ids")
    assert resp.status_code == 200
    assert resp.json() == {"object": "list", "data": [_SOL]}
    assert "FROM favorites" in str(conn.execute.call_args.args[0])


@pytest.mark.asyncio
async def test_put_marks_a_known_card_once(app: FastAPI) -> None:
    app.state.read_engine, conn = _engine(_first(MagicMock(name_="x")), MagicMock())
    resp = await _call(app, "PUT", f"/favorites/{_SOL}")
    assert resp.status_code == 200
    assert resp.json() == {"object": "favorite", "oracle_id": _SOL, "favorite": True}
    insert = str(conn.execute.call_args_list[1].args[0])
    assert "INSERT INTO favorites" in insert and "ON CONFLICT DO NOTHING" in insert


@pytest.mark.asyncio
async def test_put_unknown_card_is_404(app: FastAPI) -> None:
    app.state.read_engine, conn = _engine(_first(None))
    resp = await _call(app, "PUT", f"/favorites/{_SOL}")
    assert resp.status_code == 404
    assert conn.execute.call_count == 1  # nothing inserted


@pytest.mark.asyncio
async def test_delete_unmarks_and_is_idempotent(app: FastAPI) -> None:
    app.state.read_engine, conn = _engine(MagicMock())
    resp = await _call(app, "DELETE", f"/favorites/{_SOL}")
    assert resp.status_code == 200
    assert resp.json() == {"object": "favorite", "oracle_id": _SOL, "favorite": False}
    assert "DELETE FROM favorites" in str(conn.execute.call_args.args[0])


@pytest.mark.asyncio
async def test_bad_oracle_id_is_rejected(app: FastAPI) -> None:
    app.state.read_engine, conn = _engine()
    resp = await _call(app, "PUT", "/favorites/not-a-uuid")
    assert resp.status_code in (400, 422)
    conn.execute.assert_not_called()


def test_favorites_are_mcp_tools(app: FastAPI) -> None:
    names = {t.name for t in FastApiMCP(app).tools}
    assert {"list_favorite_oracle_ids", "add_favorite_card", "remove_favorite_card"} <= names


def test_is_favorite_searches_the_favorites_table() -> None:
    cards = sa.Table("cards", sa.MetaData(), sa.Column("oracle_id", sa.String))
    for q in ("is:favorite", "is:fav"):
        sql = str(compile_ast(parse(q), cards).compile(dialect=postgresql.dialect()))
        assert "EXISTS" in sql and "favorites" in sql and "cards.oracle_id" in sql
    neg = str(compile_ast(parse("-is:favorite"), cards).compile(dialect=postgresql.dialect()))
    assert "NOT (EXISTS" in neg


def test_schema_creates_the_favorites_table() -> None:
    from pathlib import Path

    schema = (Path(__file__).resolve().parent.parent / "schema.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS favorites" in schema
