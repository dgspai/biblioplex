"""``GET /commanders/partners`` — cards that may share the command zone with `name`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from biblioplex.main import create_app
from biblioplex.routers.commanders import get_read_engine

from ._search_helpers import FakeConnCtx, client, settings


def _card(name: str, oracle: str, type_line: str = "Legendary Creature — Human") -> dict[str, Any]:
    return {
        "raw": {"object": "card", "name": name, "type_line": type_line, "color_identity": ["W"]},
        "name": name,
        "type_line": type_line,
        "oracle_search": oracle,
    }


TYMNA = _card("Tymna the Weaver", "Partner (...)")
THRASIOS = _card("Thrasios, Triton Hero", "Partner (...)")
WILSON = _card("Wilson, Refined Grizzly", "Choose a Background (...)")
NOBLE = _card("Noble Heritage", "", "Legendary Enchantment — Background")
KRENKO = _card("Krenko, Mob Boss", "{T}: Create goblins.")
POOL = [TYMNA, THRASIOS, WILSON, NOBLE]


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> _Result:
        return self

    def all(self) -> list[dict[str, Any]]:
        return self._rows

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class _Conn:
    async def execute(self, stmt: Any, params: Any = None) -> _Result:
        if params and "name" in params:
            hit = [c for c in [*POOL, KRENKO] if c["name"].lower() == params["name"].lower()]
            return _Result(hit)
        return _Result(POOL)


class _Engine:
    def connect(self) -> FakeConnCtx:
        return FakeConnCtx(_Conn())  # type: ignore[arg-type]


@pytest.fixture
def app() -> FastAPI:
    app = create_app(settings=settings())
    app.dependency_overrides[get_read_engine] = lambda: _Engine()
    return app


@pytest.fixture
async def ac(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async for c in client(app):
        yield c


async def _names(ac: AsyncClient, name: str) -> list[str]:
    r = await ac.get("/commanders/partners", params={"name": name, "fields": "name"})
    assert r.status_code == 200, r.text
    return [c["name"] for c in r.json()["data"]]


@pytest.mark.asyncio
async def test_partner_lists_other_partners(ac: AsyncClient) -> None:
    assert await _names(ac, "Tymna the Weaver") == ["Thrasios, Triton Hero"]


@pytest.mark.asyncio
async def test_background_pairs_both_ways(ac: AsyncClient) -> None:
    assert await _names(ac, "wilson, refined grizzly") == ["Noble Heritage"]
    assert await _names(ac, "Noble Heritage") == ["Wilson, Refined Grizzly"]


@pytest.mark.asyncio
async def test_unpairable_commander_has_no_partners(ac: AsyncClient) -> None:
    assert await _names(ac, "Krenko, Mob Boss") == []


@pytest.mark.asyncio
async def test_unknown_name_is_404(ac: AsyncClient) -> None:
    r = await ac.get("/commanders/partners", params={"name": "Nobody"})
    assert r.status_code == 404
