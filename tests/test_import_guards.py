"""An import that would empty or gut a card list is refused before anything is deleted."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from biblioplex.config import Settings
from biblioplex.inventory.deckbox import ParsedDeckboxItem, is_fatal_warning, parse_deckbox_csv
from biblioplex.inventory.service import ImportShrinkError, resolve_and_sync_inventory
from biblioplex.inventory.wishlist import get_wishlist_summary, sync_wishlist
from biblioplex.main import create_app
from biblioplex.routers.cards import get_read_engine

ROOT = Path(__file__).resolve().parent.parent
SOL = {"oracle_id": "11111111-1111-1111-1111-111111111111", "name": "Sol Ring",
       "lower_name": "sol ring"}


class _Conn:
    def __init__(self, stored: int) -> None:
        self.stored = stored
        self.sql: list[str] = []

    async def execute(self, statement: Any, _params: Any = None) -> Any:
        sql = " ".join(str(statement).split())
        self.sql.append(sql)
        rows: list[Any] = []
        if "AS before" in sql:
            rows = [{"before": self.stored}]
        elif sql.startswith("SELECT oracle_id, name"):
            rows = [SOL]
        elif "owned_distinct_cards" in sql:
            rows = [{"total_cards": 1, "distinct_cards": 1, "total_value_usd": 0,
                     "last_synced_at": None, "owned_distinct_cards": 1}]
        result = AsyncMock()
        result.mappings = lambda: type(
            "M", (), {"all": lambda _: rows, "one": lambda _: rows[0]}
        )()
        return result

    def deleted(self) -> bool:
        return any(s.startswith("DELETE") for s in self.sql)


@pytest.mark.parametrize("csv", ["Count,Name,Edition\n", "Count,Name\n0,Sol Ring\n"])
def test_a_csv_without_cards_is_not_an_export(csv: str) -> None:
    items, warnings = parse_deckbox_csv(csv)
    assert items == [] and is_fatal_warning(warnings[0])


def test_an_unreadable_count_skips_the_row_and_names_the_card() -> None:
    items, warnings = parse_deckbox_csv("Count,Name\nabc,Arcane Signet\n2,Sol Ring\n")
    assert [(i.card_name, i.quantity) for i in items] == [("Sol Ring", 2)]
    assert "Arcane Signet skipped" in warnings[0] and not is_fatal_warning(warnings[0])


SYNCS = [resolve_and_sync_inventory, sync_wishlist]


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", SYNCS)
async def test_a_replace_that_drops_most_cards_is_refused_untouched(
    sync: Callable[..., Any],
) -> None:
    conn = _Conn(stored=100)
    with pytest.raises(ImportShrinkError) as err:
        await sync(conn, [ParsedDeckboxItem("Sol Ring", 49)], allow_shrink=False)
    assert (err.value.before, err.value.after) == (100, 49)
    assert not conn.deleted()


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", SYNCS)
@pytest.mark.parametrize(
    ("qty", "kw"),
    [(50, {"allow_shrink": False}), (1, {"allow_shrink": True}),
     (1, {"allow_shrink": False, "mode": "merge"})],
)
async def test_other_imports_go_ahead(
    sync: Callable[..., Any], qty: int, kw: dict[str, Any]
) -> None:
    conn = _Conn(stored=100)
    await sync(conn, [ParsedDeckboxItem("Sol Ring", qty)], **kw)
    assert conn.deleted()


@pytest.mark.asyncio
async def test_wishlist_totals_do_not_multiply_by_owned_printings() -> None:
    conn = _Conn(stored=0)
    await get_wishlist_summary(conn)
    assert "JOIN inventory" not in conn.sql[0] and "FROM inventory" in conn.sql[0]


@pytest.fixture
def app() -> FastAPI:
    return create_app(settings=Settings(
        database_url_read="postgresql+psycopg://x/x", database_url_write="postgresql+psycopg://x/x",
    ))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "target"),
    [("/inventory/sync/upload", "inventory.resolve_and_sync_inventory"),
     ("/wishlist/sync/upload", "wishlist.sync_wishlist")],
)
async def test_the_refusal_is_a_409_with_both_counts(app: FastAPI, path: str, target: str) -> None:
    ctx = AsyncMock()
    engine = type("E", (), {"begin": lambda _: ctx})()
    app.dependency_overrides[get_read_engine] = lambda: engine
    with patch(f"biblioplex.routers.{target}", side_effect=ImportShrinkError(3946, 841)) as sync:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(path, files={"file": ("a.csv", "Count,Name\n1,Sol Ring\n")})
    assert resp.status_code == 409
    body = resp.json()
    assert (body["code"], body["before"], body["after"]) == ("would_shrink", 3946, 841)
    assert sync.call_args.kwargs["allow_shrink"] is False


@pytest.mark.parametrize(("yes", "sent"), [(True, [False, True]), (False, [False])])
def test_the_page_asks_once_then_repeats_the_import(
    tmp_path: Path, yes: bool, sent: list[bool]
) -> None:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    src = (ROOT / "web" / "js" / "50-inventory.js").read_text()
    start = src.index("async function _importCsv(")
    script = tmp_path / "t.js"
    script.write_text(
        src[start : src.index("\n}\n", start) + 3]
        + f"const sent = [], asked = []; const window = {{ confirm: (m) => (asked.push(m), {json.dumps(yes)}) }};\n"
        "const send = async (ok) => { sent.push(ok); return { json: async () =>"
        " (ok ? { total_cards: 841 } : { code: 'would_shrink', before: 3946, after: 841 }) }; };\n"
        "_importCsv(send).then((r) => console.log(JSON.stringify([sent, asked, r && r.body])));"
    )
    out = json.loads(subprocess.run([node, str(script)], capture_output=True, text=True, check=True).stdout)
    assert out[0] == sent
    assert out[1] == ["Replace 3,946 cards with 841?"]
    assert out[2] == ({"total_cards": 841} if yes else None)
