"""Router tests for ``POST /decks/recommendations``."""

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

    def one(self) -> Any:
        return self._rows[0]

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


def _slim(n: int, name: str, rank: int | None = None, favorite: bool = False) -> Any:
    return SimpleNamespace(id=UUID(int=n), oracle_id=UUID(int=1000 + n), name=name,
                           type_line="Artifact", mana_cost="{3}", predicted_labels=[], cmc=3.0, edhrec_rank=rank, staple=rank is not None,
                           favorite=favorite, game_changer=False, theme_0=name == "Sol Ring", oracle_search="",
                           produced_mana=None)


SLIM = [_slim(50, "Skirk Prospector"), _slim(51, "Goblin Recruiter"), _slim(52, "Sol Ring", 1),
        _slim(53, "Lightning Greaves", favorite=True)]
SYNERGY = [
    SimpleNamespace(tag="goblin synergy", weight=4.0, oids=[str(UUID(int=1050))]),
    SimpleNamespace(tag="other", weight=1.0, oids=[str(UUID(int=9))]),
]
LIKE = [SimpleNamespace(id=UUID(int=51), sim=3.2, seeds=["Goblin Matron", "Krenko, Mob Boss"])]


class _FakeConn:
    """Routes execute() by SQL substring; records each SQL string it saw."""

    def __init__(self, deck_rows: list[Any]) -> None:
        self._deck_rows = deck_rows
        self._finish = [SimpleNamespace(oracle_id=UUID(int=1051), n=2)]
        self.sql: dict[str, str] = {}
        self.carriers = 5  # of a 100-card pool, per theme
        self.changers = 3  # game changers already in the deck

    async def execute(self, stmt: Any, params: Any = None) -> _FakeResult:
        sql = str(stmt)
        if "unnest(" in sql and ":ords" in sql:
            return _FakeResult(self._deck_rows)
        if "color_identity" in sql and "LOWER(name)" in sql:
            return _FakeResult([SimpleNamespace(oracle_id=UUID(int=1001), color_identity=["R"])])
        if "theme_pool" in sql:
            return _FakeResult([(100, *[self.carriers] * sql.count("FILTER"))])
        if "cards.raw ->>" in sql and "predicted_labels" not in sql:
            return _FakeResult([(f"Changer {i}",) for i in range(self.changers)])
        routes = (
            ("slim", "cards.cmc", SLIM),
            ("synergy", "AS oids", SYNERGY),
            ("finish", "FROM combos", self._finish),
            ("like", "<=>", LIKE),
            ("max_rank", "max(edhrec_rank)", [SimpleNamespace(m=1000)]),
            ("raw", "cards.raw", [
                SimpleNamespace(id=r.id, raw={"id": str(r.id), "name": r.name},
                                predicted_labels=[], label_scores={}) for r in SLIM]),
        )
        for key, marker, rows in routes:
            if marker in sql:
                self.sql[key] = sql
                return _FakeResult(rows)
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


async def _post(app: FastAPI, conn: _FakeConn, body: dict[str, Any]) -> Any:
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        return await ac.post("/decks/recommendations", json=body)


@pytest.mark.asyncio
async def test_empty_decklist_is_422(app: FastAPI) -> None:
    r = await _post(app, _FakeConn([]), {"decklist": " "})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_bad_query_is_422(app: FastAPI) -> None:
    r = await _post(app, _FakeConn(DECK_ROWS), {"decklist": DECK, "q": "t:("})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_sections_carry_full_card_score_and_reason(app: FastAPI) -> None:
    r = await _post(app, _FakeConn(DECK_ROWS), {"decklist": DECK, "bracket": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "recommendations"
    assert body["unresolved"] == ["Nonsense Card"]
    got = {s["key"]: [(c["name"], c["reason"]) for c in s["cards"]] for s in body["sections"]}
    assert got == {
        "favorites": [("Lightning Greaves", "")],
        "commander": [("Skirk Prospector", "goblin synergy")],
        "similar": [("Goblin Recruiter", "like Goblin Matron, Krenko, Mob Boss")],
        "staples": [("Sol Ring", "")],
    }
    skirk = body["sections"][1]["cards"][0]
    assert skirk["score_parts"]["synergy"] == 0.8
    assert 0 <= skirk["score"] <= 100


@pytest.mark.asyncio
async def test_default_query_is_legal_nonland_in_colours(app: FastAPI) -> None:
    conn = _FakeConn(DECK_ROWS)
    await _post(app, conn, {"decklist": DECK})
    slim = conn.sql["slim"]
    assert "legalities" in slim and "color_identity <@" in slim and "NOT coalesce(lower(cards.type_search) LIKE" in slim
    assert "FROM favorites" in slim  # favorites join the pool, still under the filter


@pytest.mark.asyncio
async def test_given_query_replaces_the_default(app: FastAPI) -> None:
    conn = _FakeConn(DECK_ROWS)
    r = await _post(app, conn, {"decklist": DECK, "q": "t:land"})
    assert r.status_code == 200
    slim = conn.sql["slim"]
    assert "NOT coalesce(lower(cards.type_search) LIKE" not in slim and "color_identity <@" not in slim


@pytest.mark.asyncio
async def test_no_commander_skips_synergy(app: FastAPI) -> None:
    conn = _FakeConn(DECK_ROWS[1:])
    r = await _post(app, conn, {"decklist": "1 Goblin Matron\n"})
    assert r.status_code == 200
    assert "synergy" not in conn.sql


@pytest.mark.asyncio
async def test_themes_and_combo_finishers_reach_the_score(app: FastAPI) -> None:
    conn = _FakeConn(DECK_ROWS)
    r = await _post(app, conn, {"decklist": DECK, "focus": ["synergy-treasure"]})
    cards = {c["name"]: c for c in r.json()["sections"][1]["cards"]}
    assert cards["Sol Ring"]["reason"] == "synergy treasure"
    assert cards["Goblin Recruiter"]["reason"] == "completes 2 combos"
    conn.carriers = 95  # a theme most of the pool carries lifts nothing
    r = await _post(app, conn, {"decklist": DECK, "focus": ["synergy-treasure"]})
    assert "synergy treasure" not in {c["reason"] for s in r.json()["sections"] for c in s["cards"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(("bracket", "asked"), [(None, True), (4, True), (3, False), (1, False)])
async def test_combo_finishers_need_a_combo_bracket(
    app: FastAPI, bracket: int | None, asked: bool
) -> None:
    conn = _FakeConn(DECK_ROWS)
    r = await _post(app, conn, {"decklist": DECK, "bracket": bracket})
    assert r.status_code == 200
    assert ("finish" in conn.sql) is asked


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("bracket", "held", "offered"),
    [(3, 3, False), (3, 2, True), (2, 0, False), (4, 3, True), (None, 9, True)],
)
async def test_game_changers_stop_at_the_bracket(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch, bracket: int | None, held: int, offered: bool
) -> None:
    monkeypatch.setattr(SLIM[0], "game_changer", True)
    conn = _FakeConn(DECK_ROWS)
    conn.changers = held
    r = await _post(app, conn, {"decklist": DECK, "bracket": bracket})
    names = {c["name"] for s in r.json()["sections"] for c in s["cards"]}
    assert ("Skirk Prospector" in names) is offered and "Sol Ring" in names


def test_recommendations_is_a_readonly_mcp_tool() -> None:
    assert "decklist_recommendations" in MCP_READONLY_POSTS
