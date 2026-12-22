"""Tests for ``POST /decks/bracket`` (D14.4).

Router-side integration on top of the pure-fn
:mod:`biblioplex.decklist.bracket` module (unit-tested separately in
``tests/test_bracket.py``). Verifies request validation, the two-shot
resolve → combos-count SQL sequence, and the payload envelope.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from biblioplex.config import Settings
from biblioplex.decklist.bracket import SIGNALS
from biblioplex.main import create_app
from biblioplex.routers.cards import get_read_engine
from biblioplex.routers.decks._common import DECKLIST_MAX_LEN
from biblioplex.routers.decks.bracket import _SIGNALS_SQL


class _FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class _FakeConn:
    """Routes execute() by SQL substring; ``signal_counts`` seeds hits per signal."""

    def __init__(
        self,
        *,
        resolve_rows: list[Any] | None = None,
        combo_count: int = 0,
        signal_counts: dict[str, int] | None = None,
    ) -> None:
        self._resolve = resolve_rows or []
        self._count = combo_count
        self._signal_rows = [
            SimpleNamespace(oracle_id=r.oracle_id, signal=sig)
            for sig in SIGNALS
            for r in self._resolve[: (signal_counts or {}).get(sig, 0)]
        ]
        self._combo_rows = [
            SimpleNamespace(
                combo_id=f"c{i}", requires=[], prereqs=None, results=["Infinite mana"],
                card_names=[r.name for r in self._resolve],
            )
            for i in range(combo_count)
        ]

    async def execute(self, stmt: Any, params: Any = None) -> _FakeResult:
        sql = str(stmt)
        if "unnest(" in sql and ":ords" in sql:
            return _FakeResult(self._resolve)
        if "oracle_tags" in sql:
            return _FakeResult(self._signal_rows)
        if "FROM combos" in sql:
            return _FakeResult(self._combo_rows)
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


def _resolve_row(name: str, oracle_id: str) -> Any:
    return SimpleNamespace(
        ord=0,
        input_name=name,
        id=UUID("00000000-0000-0000-0000-000000000001"),
        oracle_id=UUID(oracle_id),
        name=name,
        type_line="Artifact",
        layout="normal",
        card_faces=None,
        predicted_labels=[],
        cmc=2,
        mana_cost="{2}",
        color_identity=[],
    )


@pytest.mark.asyncio
async def test_returns_bracket_envelope(app: FastAPI) -> None:
    """Bracket-1 deck (no signals, no combos) → bracket=1."""
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Forest", "aaaaaaaa-0000-0000-0000-000000000001"),
        ],
        combo_count=0,
    )
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post("/decks/bracket", json={"decklist": "1 Forest"})
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "deck_bracket"
    assert body["bracket"] == 1
    assert "signals" in body
    assert body["signals"]["combos"] == 0
    assert body["unresolved"] == []


@pytest.mark.asyncio
async def test_combo_present_pushes_to_bracket_4(app: FastAPI) -> None:
    """One ingested combo present → bracket=4 floor."""
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Sol Ring", "aaaaaaaa-0000-0000-0000-000000000002"),
        ],
        combo_count=1,
    )
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post("/decks/bracket", json={"decklist": "1 Sol Ring"})
    assert r.status_code == 200
    body = r.json()
    assert body["bracket"] == 4
    assert body["signals"]["combos"] == 1


@pytest.mark.asyncio
async def test_cedh_signals_push_to_bracket_5(app: FastAPI) -> None:
    """Combo + heavy fast mana → bracket=5."""
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Sol Ring", "aaaaaaaa-0000-0000-0000-000000000001"),
            _resolve_row("Mana Crypt", "aaaaaaaa-0000-0000-0000-000000000002"),
            _resolve_row("Chrome Mox", "aaaaaaaa-0000-0000-0000-000000000003"),
        ],
        combo_count=1,
        signal_counts={"fast_mana": 3},
    )
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post(
            "/decks/bracket",
            json={"decklist": "1 Sol Ring\n1 Mana Crypt\n1 Chrome Mox"},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["bracket"] == 5


@pytest.mark.asyncio
async def test_game_changer_names_surfaced(app: FastAPI) -> None:
    """Response carries which game-changer cards matched."""
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Rhystic Study", "aaaaaaaa-0000-0000-0000-000000000001"),
        ],
        signal_counts={"game_changers": 1},
    )
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post(
            "/decks/bracket", json={"decklist": "1 Rhystic Study"}
        )
    assert r.status_code == 200
    body = r.json()
    assert "Rhystic Study" in body["game_changers"]


@pytest.mark.asyncio
async def test_empty_decklist_422(app: FastAPI) -> None:
    conn = _FakeConn()
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post("/decks/bracket", json={"decklist": ""})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_decklist_too_long_422(app: FastAPI) -> None:
    conn = _FakeConn()
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post(
            "/decks/bracket", json={"decklist": "A\n" * DECKLIST_MAX_LEN}
        )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_router_appends_combos_disabled_note_when_url_empty() -> None:
    """D15.18: COMBOS_SOURCE_URL="" (explicitly disabled) → disabled note on ≤3."""
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Sol Ring", "aaaaaaaa-0000-0000-0000-000000000001"),
        ],
        combo_count=0,
    )
    app = create_app(
        settings=_settings().model_copy(update={"combos_source_url": ""})
    )
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post("/decks/bracket", json={"decklist": "1 Sol Ring"})
    assert r.status_code == 200
    notes = r.json()["notes"]
    assert any("combos signal disabled" in n for n in notes)


@pytest.mark.asyncio
async def test_router_omits_combos_disabled_note_when_url_set() -> None:
    """D15.18: COMBOS_SOURCE_URL non-empty → no disabled note appended."""
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Sol Ring", "aaaaaaaa-0000-0000-0000-000000000001"),
        ],
        combo_count=0,
    )
    settings = _settings()
    settings.combos_source_url = "https://spellbook.example.com/api"
    app = create_app(settings=settings)
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post("/decks/bracket", json={"decklist": "1 Sol Ring"})
    assert r.status_code == 200
    notes = r.json()["notes"]
    assert not any("combos signal disabled" in n for n in notes)


def test_signals_come_from_card_data_not_name_lists() -> None:
    assert "game_changer" in _SIGNALS_SQL
    assert "'mass-land-denial'" in _SIGNALS_SQL  # `mass-land-destruction` tags nothing
    # Fetchlands, Path to Exile and Cultivate carry `tutor` too; land search isn't a tutor here.
    assert "'tutor'" in _SIGNALS_SQL and "'tutor-land'" in _SIGNALS_SQL
    assert "'fast-mana'" not in _SIGNALS_SQL and "Sol Ring" in _SIGNALS_SQL


@pytest.mark.asyncio
async def test_empty_deck_skips_signal_sql(app: FastAPI) -> None:
    """When the resolve step returns 0 rows, skip both combos + tag SQL."""
    executed: list[str] = []

    class _CapturingConn(_FakeConn):
        async def execute(self, stmt: Any, params: Any = None) -> Any:
            executed.append(str(stmt))
            return await super().execute(stmt, params)

    conn = _CapturingConn(resolve_rows=[], combo_count=0)
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post(
            "/decks/bracket", json={"decklist": "1 Nonexistent Card"}
        )
    assert r.status_code == 200
    # Tag SQL and combos SQL should NOT have fired — empty deck short-circuits.
    assert not any("oracle_tags" in sql for sql in executed)
    assert not any("FROM combos" in sql for sql in executed)


@pytest.mark.asyncio
async def test_unresolved_surface_in_response(app: FastAPI) -> None:
    """Names that miss both resolve passes surface in `unresolved`."""
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Sol Ring", "aaaaaaaa-0000-0000-0000-000000000001"),
        ],
        combo_count=0,
    )
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post(
            "/decks/bracket",
            json={"decklist": "1 Sol Ring\n1 Nonexistent Card"},
        )
    assert r.status_code == 200
    body = r.json()
    assert "Nonexistent Card" in body["unresolved"]


@pytest.mark.asyncio
async def test_response_lists_the_cards_behind_each_signal(app: FastAPI) -> None:
    conn = _FakeConn(
        resolve_rows=[
            _resolve_row("Demonic Tutor", "aaaaaaaa-0000-0000-0000-000000000001"),
            _resolve_row("Rhystic Study", "aaaaaaaa-0000-0000-0000-000000000002"),
        ],
        signal_counts={"tutors": 1, "extra_turns": 2, "game_changers": 2},
    )
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        r = await ac.post("/decks/bracket", json={"decklist": "1 Demonic Tutor\n1 Rhystic Study"})
    body = r.json()
    assert body["cards"]["tutors"] == ["Demonic Tutor"]
    assert len(body["cards"]["extra_turns"]) == body["signals"]["extra_turns"] == 2
    assert body["cards"]["fast_mana"] == body["cards"]["mld"] == []
    assert body["cards"]["game_changers"] == body["game_changers"]
    assert "Rhystic Study" in body["cards"]["game_changers"]


@pytest.mark.asyncio
async def test_combos_list_flags_unchecked_templates_but_still_counts_them(app: FastAPI) -> None:
    conn = _FakeConn(
        resolve_rows=[_resolve_row("Sol Ring", "aaaaaaaa-0000-0000-0000-000000000001")],
        combo_count=1,
    )
    conn._combo_rows[0].prereqs = "You have a way to give Aetherflux Reservoir lifelink."
    conn._combo_rows[0].requires = [
        {"name": "Lifelink", "query": None, "quantity": 1, "checked": False}
    ]
    app.dependency_overrides[get_read_engine] = lambda: _FakeEngine(conn)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        r = await ac.post("/decks/bracket", json={"decklist": "1 Sol Ring"})
    body = r.json()
    assert body["signals"]["combos"] == 1
    assert body["combos"] == [{
        "id": "c0", "cards": ["Sol Ring"], "produces": ["Infinite mana"],
        "prereqs": "You have a way to give Aetherflux Reservoir lifelink.", "unchecked": True,
    }]
