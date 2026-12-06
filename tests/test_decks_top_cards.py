"""Router tests for ``POST /decks/top-cards``."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from biblioplex.config import Settings
from biblioplex.main import MCP_READONLY_POSTS, create_app
from biblioplex.routers.cards import get_read_engine


class _FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


def _cand(n: int, name: str, **extra: Any) -> Any:
    return SimpleNamespace(
        raw={"id": str(UUID(int=n)), "name": name}, predicted_labels=[], label_scores={}, **extra
    )


class _FakeConn:
    """Routes execute() by SQL substring and records each query's params."""

    def __init__(self, deck_rows: list[Any], ranked: dict[str, list[Any]]) -> None:
        self._deck_rows = deck_rows
        self._ranked = ranked
        self.calls: dict[str, dict[str, Any]] = {}

    async def execute(self, stmt: Any, params: Any = None) -> _FakeResult:
        sql = str(stmt)
        if "unnest(" in sql and ":ords" in sql:
            return _FakeResult(self._deck_rows)
        if "color_identity" in sql and "LOWER(name)" in sql:
            return _FakeResult([SimpleNamespace(color_identity=["R"])])
        for key, marker in (("similar", "<=>"), ("commander", "vocab"), ("staples", "edhrec_rank")):
            if marker in sql:
                self.calls[key] = params
                return _FakeResult(self._ranked.get(key, []))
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


def _row(n: int, name: str, *, type_line: str = "Creature") -> Any:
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
        predicted_labels=[],
        cmc=2,
        mana_cost="{2}",
        color_identity=["R"],
        legalities={"commander": "legal"},
        has_unlimited_copies=False,
        price_usd=None,
        land_profile=None,
        produced_mana=None,
    )


DECK_ROWS = [
    _row(1, "Krenko, Mob Boss"),
    _row(2, "Goblin Matron"),
    _row(3, "Mountain", type_line="Basic Land — Mountain"),
]
DECK = "Commander\n1 Krenko, Mob Boss\n\nDeck\n1 Goblin Matron\n10 Mountain\n1 Nonsense Card\n"


async def _post(app: FastAPI, conn: _FakeConn, body: dict[str, Any], query: str = "") -> Any:
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        return await ac.post(f"/decks/top-cards{query}", json=body)


@pytest.mark.asyncio
async def test_empty_decklist_is_422(app: FastAPI) -> None:
    r = await _post(app, _FakeConn([], {}), {"decklist": " "})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_sections_carry_reasons_and_each_card_once(app: FastAPI) -> None:
    conn = _FakeConn(
        DECK_ROWS,
        {
            "commander": [_cand(50, "Skirk Prospector", tags=["goblin synergy", "typal goblin"])],
            "similar": [
                _cand(50, "Skirk Prospector", seeds=["Goblin Matron"]),
                _cand(51, "Goblin Recruiter", seeds=["Goblin Matron", "Krenko, Mob Boss"]),
            ],
            "staples": [_cand(52, "Sol Ring")],
        },
    )
    r = await _post(app, conn, {"decklist": DECK})
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "top_cards"
    assert body["unresolved"] == ["Nonsense Card"]
    got = {s["key"]: [(c["name"], c["reason"]) for c in s["cards"]] for s in body["sections"]}
    assert got == {
        "commander": [("Skirk Prospector", "goblin synergy, typal goblin")],
        "similar": [("Goblin Recruiter", "like Goblin Matron, Krenko, Mob Boss")],
        "staples": [("Sol Ring", "")],
    }


@pytest.mark.asyncio
async def test_queries_exclude_deck_seed_spells_and_honour_owned(app: FastAPI) -> None:
    conn = _FakeConn(DECK_ROWS, {})
    r = await _post(app, conn, {"decklist": DECK, "owned": True}, "?limit=4")
    assert r.status_code == 200
    deck_oids = {str(UUID(int=1001)), str(UUID(int=1002)), str(UUID(int=1003))}
    for key in ("commander", "similar", "staples"):
        p = conn.calls[key]
        assert set(p["deck_oids"]) == deck_oids
        assert p["owned"] is True
        assert p["ci"] == ["R"]
        assert p["n"] == 12  # over-fetch so cross-section dedupe can't starve a section
    assert set(conn.calls["similar"]["seed_oids"]) == {str(UUID(int=1001)), str(UUID(int=1002))}
    assert conn.calls["commander"]["cmd"] == str(UUID(int=1001))


@pytest.mark.asyncio
async def test_no_commander_skips_commander_query(app: FastAPI) -> None:
    conn = _FakeConn(DECK_ROWS[1:], {})
    r = await _post(app, conn, {"decklist": "1 Goblin Matron\n"})
    assert r.status_code == 200
    assert "commander" not in conn.calls
    assert conn.calls["staples"]["ci"] is None
    assert r.json()["sections"][0] == {"key": "commander", "cards": []}


def test_top_cards_is_a_readonly_mcp_tool() -> None:
    assert "decklist_top_cards" in MCP_READONLY_POSTS
