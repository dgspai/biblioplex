"""``GET /commanders/themes`` — the deck themes a commander suggests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from biblioplex.main import create_app
from biblioplex.routers.commanders import get_read_engine

from ._search_helpers import FakeConnCtx, client, settings

AMINATOU = SimpleNamespace(
    oracle_id=UUID(int=1), name="Aminatou, Veil Piercer", type_line="Legendary Creature",
    color_identity=["W", "U", "B"],
    oracle_search="Each enchantment card in your hand has miracle.",
)
TAGS = [
    SimpleNamespace(tag="surveil", weight=4.0, oids=["a", "b"]),
    SimpleNamespace(tag="mill", weight=2.0, oids=["a", "b", "c"]),
]


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows

    def one(self) -> Any:
        return self._rows[0]

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class _Conn:
    async def execute(self, stmt: Any, params: Any = None) -> _Result:
        if params and "name" in params:
            return _Result([AMINATOU] if params["name"] == AMINATOU.name else [])
        if "AS oids" in str(stmt):
            return _Result(TAGS)
        if "synergy-%" in str(stmt):
            return _Result([SimpleNamespace(keyword="miracle")])
        if "theme_pool" in str(stmt):
            return _Result([(100, 20, 1, 9, 3)])
        return _Result([(3, 1, 9), (0, 5, 20), (1, 0, 0), (2, 2, 17)])  # (idea, owned, total), any order


@pytest.fixture
async def ac() -> AsyncIterator[AsyncClient]:
    app: FastAPI = create_app(settings=settings())
    app.dependency_overrides[get_read_engine] = lambda: SimpleNamespace(
        connect=lambda: FakeConnCtx(_Conn())  # type: ignore[arg-type]
    )
    async for c in client(app):
        yield c


@pytest.mark.asyncio
async def test_themes_keep_their_order_and_drop_the_empty_ones(ac: AsyncClient) -> None:
    r = await ac.get("/commanders/themes", params={"name": AMINATOU.name})
    assert r.status_code == 200
    assert r.json()["data"] == [
        {"theme": "enchantment", "owned": 5, "total": 20},
        {"theme": "miracle", "owned": 2, "total": 17},
        {"theme": "surveil", "owned": 1, "total": 9},
    ]


@pytest.mark.asyncio
async def test_unknown_commander_is_422(ac: AsyncClient) -> None:
    r = await ac.get("/commanders/themes", params={"name": "Nobody"})
    assert r.status_code == 422
