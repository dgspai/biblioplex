"""Router tests for ``POST /decks/cuts``."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from biblioplex.config import Settings
from biblioplex.main import create_app
from biblioplex.routers.cards import get_read_engine


class _FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class _FakeConn:
    """Routes execute() by SQL substring."""

    def __init__(self, rows: list[Any], *, owned: dict[str, int], combos: list[list[str]]) -> None:
        self._rows = rows
        self._owned = owned
        self._combos = combos

    async def execute(self, stmt: Any, params: Any = None) -> _FakeResult:
        sql = str(stmt)
        if "unnest(" in sql and ":ords" in sql:
            return _FakeResult(self._rows)
        if "color_identity" in sql and "LOWER(name)" in sql:
            return _FakeResult([SimpleNamespace(color_identity=[])])
        if "FROM inventory" in sql:
            return _FakeResult(
                [SimpleNamespace(oracle_id=o, owned=n) for o, n in self._owned.items()]
            )
        if "FROM combos co" in sql:
            return _FakeResult([SimpleNamespace(card_names=c) for c in self._combos])
        if "oracle_tags" in sql:
            return _FakeResult([])
        return _FakeResult([])


class _FakeConnCtx:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _FakeConn:
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _FakeEngine:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn

    def connect(self) -> _FakeConnCtx:
        return _FakeConnCtx(self._conn)


def _settings() -> Settings:
    return Settings.model_construct(
        database_url="postgresql+psycopg://x/x",
        hf_embed_model="x",
        hf_embed_dim=384,
        hf_embed_device="cpu",
        embed_batch=256,
        bulk_source_type="default_cards",
        web_concurrency=1,
        cors_origins="*",
        log_level="INFO",
    )


@pytest.fixture
def app() -> FastAPI:
    return create_app(settings=_settings())


def _row(
    n: int,
    name: str,
    *,
    type_line: str = "Artifact Creature",
    labels: list[str] | None = None,
    produced: list[str] | None = None,
) -> Any:
    return SimpleNamespace(
        ord=n,
        input_name=name,
        similarity=None,
        id=UUID(int=n),
        oracle_id=UUID(int=1000 + n),
        name=name,
        type_line=type_line,
        layout="normal",
        card_faces=None,
        predicted_labels=labels or [],
        cmc=2,
        mana_cost="{2}",
        color_identity=[],
        legalities={"commander": "legal"},
        has_unlimited_copies=False,
        price_usd=None,
        land_profile=None,
        produced_mana=produced,
    )


DECK = """Commander
1 Karn, Legacy Reforged

Deck
5 Junk Diver
1 Command Tower
1 Walking Ballista
1 Bare Bones
"""


async def _post(app: FastAPI, conn: _FakeConn, decklist: str) -> Any:
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        return await ac.post("/decks/cuts", json={"decklist": decklist})


@pytest.mark.asyncio
async def test_cuts_empty_decklist_is_422(app: FastAPI) -> None:
    r = await _post(app, _FakeConn([], owned={}, combos=[]), "  ")
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_cuts_flags_ranks_and_skips_commander(app: FastAPI) -> None:
    rows = [
        _row(1, "Karn, Legacy Reforged", type_line="Legendary Artifact Creature"),
        _row(2, "Junk Diver"),
        _row(3, "Command Tower", type_line="Land", produced=["W", "U", "B", "R", "G"]),
        _row(4, "Walking Ballista", labels=["plan"]),
        _row(5, "Bare Bones", labels=["plan"]),
    ]
    owned = {str(UUID(int=1004)): 1, str(UUID(int=1002)): 1}
    conn = _FakeConn(rows, owned=owned, combos=[["Walking Ballista", "Karn, Legacy Reforged"]])
    r = await _post(app, conn, DECK)
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "deck_cuts"
    assert body["total"] == 9
    flags = {f["name"]: f for f in body["flags"]}
    assert flags["Junk Diver"]["cut"] == 4
    assert flags["Command Tower"]["reason"] == "no_usable_mana"
    ranked = [c["name"] for c in body["ranked"]]
    assert "Karn, Legacy Reforged" not in ranked
    assert ranked.index("Bare Bones") < ranked.index("Walking Ballista")
    bare = next(c for c in body["ranked"] if c["name"] == "Bare Bones")
    assert "not_owned" in {x["code"] for x in bare["reasons"]}
    diver = next(c for c in body["ranked"] if c["name"] == "Junk Diver")
    assert "not_owned" not in {x["code"] for x in diver["reasons"]}
