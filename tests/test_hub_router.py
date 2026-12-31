"""/hub: drafts, Done, colours, Switch and deck deletion, over an in-memory store."""

from __future__ import annotations

import copy
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi_mcp import FastApiMCP
from httpx import ASGITransport, AsyncClient

from biblioplex.config import Settings
from biblioplex.decks import service as deck_service
from biblioplex.hub import store
from biblioplex.main import create_app

A, B, C = (str(uuid.UUID(int=n)) for n in (1, 2, 3))

# name -> (oracle_id, type_line, colour identity, owned)
CATALOGUE = {
    name: (str(uuid.UUID(int=100 + n)), type_line, colours, owned)
    for n, (name, type_line, colours, owned) in enumerate([
        ("Sol Ring", "Artifact", [], 1),
        ("Tivit", "Legendary Creature — Sphinx", ["W", "U", "B"], 1),
        ("Aminatou", "Legendary Creature — Wizard", ["W", "U", "B"], 1),
        ("Rift", "Instant", ["U"], 1),
        ("Snow-Covered Island", "Basic Snow Land — Island", ["U"], 20),
        ("Negate", "Instant", ["U"], 1),
    ])
}
SOL = CATALOGUE["Sol Ring"][0]


class FakeStore:
    def __init__(self) -> None:
        self.pool: dict[str, Any] | None = None
        self.defaults: list[dict[str, str]] | None = None
        self.versions: dict[int, dict[str, Any]] = {}
        self.draft: dict[str, Any] | None = None
        self.ready: dict[str, dict[str, Any]] = {}
        self.decks: dict[str, dict[str, Any]] = {}
        self.writes: list[str] = []
        self.printings: dict[str, list[dict[str, Any]]] = {}

    def add_deck(self, deck_id: str, name: str, decklist: str, **meta: Any) -> None:
        self.decks[deck_id] = {
            "name": name, "format": "commander", "commander": None,
            "version": 1, "lists": {1: decklist}, **meta,
        }

    async def lock(self, conn: Any) -> None:
        pass

    async def get_pool(self, conn: Any) -> Any:
        return copy.deepcopy(self.pool)

    async def create_pool(self, conn: Any, name: str, colours: Any) -> Any:
        self.writes.append("create_pool")
        self.pool = {"id": str(uuid.UUID(int=9)), "name": name, "colours": colours}
        return copy.deepcopy(self.pool)

    async def set_pool_colours(self, conn: Any, pool_id: str, colours: Any) -> None:
        assert self.pool
        self.pool["colours"] = colours

    async def get_default_colours(self, conn: Any) -> Any:
        return self.defaults

    async def set_default_colours(self, conn: Any, colours: Any) -> None:
        self.defaults = colours

    async def latest_version(self, conn: Any, pool_id: str) -> Any:
        number = max(self.versions, default=0)
        empty = {"decks": [], "copies": []}
        return number, copy.deepcopy(self.versions.get(number, empty))

    async def insert_version(self, conn: Any, pool_id: str, version: int, state: Any) -> bool:
        if version in self.versions:
            return False
        self.writes.append("insert_version")
        self.versions[version] = copy.deepcopy(state)
        return True

    async def update_state(self, conn: Any, pool_id: str, version: int, state: Any) -> None:
        self.versions[version] = copy.deepcopy(state)

    async def owned_printings(self, conn: Any, oracle_ids: list[str]) -> Any:
        return {o: copy.deepcopy(self.printings[o]) for o in oracle_ids if o in self.printings}

    async def version_state(self, conn: Any, pool_id: str, version: int) -> Any:
        return copy.deepcopy(self.versions.get(version, {"decks": [], "copies": []}))

    async def delete_version(self, conn: Any, pool_id: str, version: int) -> None:
        del self.versions[version]

    async def deck_cards(self, conn: Any) -> Any:
        out = []
        for deck_id, d in self.decks.items():
            _, rows = await self.card_rows(conn, deck_id, d["version"])
            out += [{**r, "deck_id": deck_id, "deck": d["name"], "format": d["format"],
                     "commander": d["commander"]} for r in rows]
        return out

    async def get_draft(self, conn: Any, pool_id: str) -> Any:
        return copy.deepcopy(self.draft)

    async def save_draft(self, conn: Any, pool_id: str, draft: Any) -> None:
        self.writes.append("save_draft")
        self.draft = copy.deepcopy(draft)

    async def delete_draft(self, conn: Any, pool_id: str) -> None:
        self.draft = None

    async def get_ready(self, conn: Any, pool_id: str) -> Any:
        return copy.deepcopy(self.ready)

    async def set_ready(self, conn: Any, pool_id: str, deck_id: str, cards: Any) -> None:
        self.ready[deck_id] = {"cards": cards, "built_at": "2026-12-27T00:00:00"}

    async def delete_ready(self, conn: Any, pool_id: str, deck_id: str) -> None:
        self.ready.pop(deck_id, None)

    async def get_deck(self, conn: Any, deck_id: str) -> Any:
        return copy.deepcopy(self.decks.get(deck_id))

    async def card_rows(self, conn: Any, deck_id: str, version: int) -> Any:
        decklist = self.decks[deck_id]["lists"][version]
        rows = []
        for row in deck_service.deck_card_rows(decklist):
            known = CATALOGUE.get(row.card_name)
            rows.append({
                "section": row.section, "card_name": row.card_name, "qty": row.qty,
                "oracle_id": known[0] if known else None,
                "name": known and row.card_name, "type_line": known[1] if known else None,
                "qty_owned": known[3] if known else 0,
            })
        return decklist, rows

    async def owned(self, conn: Any, oracle_ids: list[str]) -> Any:
        have = {v[0]: v[3] for v in CATALOGUE.values()}
        return {o: have[o] for o in oracle_ids}

    async def card_facts(self, conn: Any, oracle_ids: list[str]) -> Any:
        return {
            v[0]: {"type_line": v[1], "cmc": 2.0, "colour": len(v[2])}
            for v in CATALOGUE.values() if v[0] in oracle_ids
        }

    async def matching_cards(self, conn: Any, q: str, oracle_ids: list[str]) -> Any:
        if q != "t:artifact":
            return None
        return {v[0] for v in CATALOGUE.values() if v[1] == "Artifact" and v[0] in oracle_ids}

    async def colour_identities(self, conn: Any, oracle_ids: list[str]) -> Any:
        return {v[0]: v[2] for v in CATALOGUE.values() if v[0] in oracle_ids}


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeStore:
    fake = FakeStore()
    for name in dir(FakeStore):
        if not name.startswith("_") and name != "add_deck":
            monkeypatch.setattr(store, name, getattr(fake, name))
    fake.add_deck(A, "Tivit", "Commander\n1 Tivit\n\nDeck\n1 Sol Ring\n3 Snow-Covered Island\n")
    fake.add_deck(B, "Aminatou", "1 Aminatou\n1 Sol Ring\n1 Mystery Card\n", commander="Aminatou")
    fake.add_deck(C, "Spare", "1 Rift\n\nSideboard\n1 Negate\n", format="modern")
    return fake


@pytest.fixture
def app() -> FastAPI:
    app = create_app(settings=Settings.model_construct(
        database_url="postgresql+psycopg://placeholder/placeholder",
        hf_embed_model="sentence-transformers/all-MiniLM-L6-v2",
        hf_embed_dim=384, hf_embed_device="cpu", embed_batch=256,
        bulk_source_type="default_cards", web_concurrency=1,
        cors_origins="*", log_level="INFO",
    ))
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=AsyncMock())
    ctx.__aexit__ = AsyncMock(return_value=None)
    engine = MagicMock()
    engine.connect.return_value = ctx
    engine.begin.return_value = ctx
    app.state.read_engine = engine
    return app


async def call(app: FastAPI, method: str, path: str, body: Any = None) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        return await c.request(method, path, json=body)


async def put_draft(app: FastAPI, *added: str, retired: tuple[str, ...] = ()) -> Any:
    body = {"added": [{"deck_id": d} for d in added], "retired": list(retired)}
    resp = await call(app, "PUT", "/hub/draft", body)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def tick(app: FastAPI, *actions: Any) -> None:
    ticks = {a["key"]: True for a in actions}
    assert (await call(app, "PATCH", "/hub/draft/ticks", {"ticks": ticks})).status_code == 200


async def finish(app: FastAPI, base_version: int, draft: Any = None) -> Any:
    """Done, from a screen that shows `draft` or else what the server has now."""
    draft = draft or (await call(app, "GET", "/hub/draft")).json()
    return await call(app, "POST", "/hub/draft/done", {
        "base_version": base_version, "list_id": draft["list_id"],
        "ticks": [a["key"] for a in draft["actions"] if a["ticked"]],
    })


async def switch(app: FastAPI, body: Any, preview: Any = None) -> Any:
    if preview is None:
        query = "&".join(f"{k}={v}" for k, v in body.items())
        preview = (await call(app, "GET", f"/hub/switch?{query}")).json()
    return await call(app, "POST", "/hub/switch", {**body, "list_id": preview.get("list_id", "")})


async def done(app: FastAPI, *added: str, retired: tuple[str, ...] = ()) -> Any:
    draft = await put_draft(app, *added, retired=retired)
    await tick(app, *draft["actions"])
    resp = await finish(app, draft["base_version"])
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_opening_the_hub_never_writes(app: FastAPI, fake: FakeStore) -> None:
    resp = await call(app, "GET", "/hub")
    body = resp.json()
    assert resp.status_code == 200 and body["pool"] is None and body["draft"] is None
    assert [c["name"] for c in body["default_colours"]] == ["red", "orange", "yellow", "violet"]
    assert fake.writes == []
    app.state.read_engine.begin.assert_not_called()


@pytest.mark.asyncio
async def test_draft_creates_the_pool_and_several_decks_get_distinct_marks(
    app: FastAPI, fake: FakeStore
) -> None:
    draft = await put_draft(app, A, B)
    assert fake.writes == ["create_pool", "save_draft"]
    assert [(d["spot"], d["stroke"]) for d in draft["added"]] == [(9, "|"), (10, "|")]
    assert len({d["colour"]["name"] for d in draft["added"]}) == 2
    sol = next(a for a in draft["actions"] if a["name"] == "Sol Ring")
    assert sol["to"]["place"] == "shared" and len(sol["marks"]) == 2
    assert draft["unresolved"] == [{"deck_id": B, "name": "Mystery Card", "copies": 1}]
    assert draft["summary"]["marks_to_draw"] == 7  # two commanders, Sol Ring twice, 3 Islands


@pytest.mark.asyncio
async def test_done_saves_the_version_and_keeps_missing_out(
    app: FastAPI, fake: FakeStore
) -> None:
    hub = await done(app, A, B)
    assert hub["pool"]["version"] == 1 and hub["draft"] is None
    assert hub["counts"] == {
        "shared": 1, "commanders": 2, "solo": 3, "total": 6, "marks": 7,
    }
    assert [d["state"] for d in hub["decks"]] == ["marked", "marked"]
    assert hub["unresolved"][0]["name"] == "Mystery Card" and hub["pending"] == 0


@pytest.mark.asyncio
async def test_sideboard_counts_except_in_commander(app: FastAPI, fake: FakeStore) -> None:
    draft = await put_draft(app, C)
    assert {a["name"] for a in draft["actions"]} == {"Rift", "Negate"}
    fake.decks[C]["format"] = "commander"
    draft = await put_draft(app, C)
    assert {a["name"] for a in draft["actions"]} == {"Rift"}


@pytest.mark.asyncio
async def test_draft_keeps_the_version_it_pinned(app: FastAPI, fake: FakeStore) -> None:
    await put_draft(app, C)
    fake.decks[C]["lists"][2] = "1 Sol Ring\n"
    fake.decks[C]["version"] = 2
    draft = await put_draft(app, C)
    assert draft["added"][0]["deck_version"] == 1
    assert "Rift" in {a["name"] for a in draft["actions"]}


@pytest.mark.asyncio
async def test_stale_done_is_a_409(app: FastAPI, fake: FakeStore) -> None:
    await done(app, A)
    await put_draft(app, B)
    resp = await finish(app, 0)
    assert resp.status_code == 409 and resp.json()["code"] == "conflict"
    assert list(fake.versions) == [1]


@pytest.mark.asyncio
async def test_done_saves_only_the_ticks_its_screen_shows(app: FastAPI, fake: FakeStore) -> None:
    await put_draft(app, A, B)
    first = (await call(app, "GET", "/hub/draft")).json()["actions"][0]
    await tick(app, first)
    phone = (await call(app, "GET", "/hub/draft")).json()
    await tick(app, *phone["actions"])  # the desktop finishes the rest
    desktop = (await call(app, "GET", "/hub/draft")).json()
    refused = await finish(app, 0, phone)
    assert refused.status_code == 409 and "Reload it" in refused.json()["details"]
    ticks = {a["key"]: False for a in phone["actions"] if a["key"] != first["key"]}
    await call(app, "PATCH", "/hub/draft/ticks", {"ticks": ticks})
    assert (await finish(app, 0, desktop)).status_code == 409
    assert fake.versions == {} and fake.draft is not None
    await finish(app, 0, phone)
    assert [c["oracle_id"] for c in fake.versions[1]["copies"]] == [first["oracle_id"]]


@pytest.mark.asyncio
async def test_done_refuses_a_list_that_reads_differently_now(app: FastAPI, fake: FakeStore) -> None:
    draft = await put_draft(app, A)
    await tick(app, next(a for a in draft["actions"] if a["oracle_id"] == SOL))
    seen = (await call(app, "GET", "/hub/draft")).json()
    colour = {**seen["added"][0]["colour"]}
    moved = {"deck_id": A, "spot": 30, "stroke": "(", "colour": colour}
    await call(app, "PUT", "/hub/draft", {"added": [moved]})
    await tick(app, next(a for a in draft["actions"] if a["oracle_id"] == SOL))
    assert (await finish(app, 0, seen)).status_code == 409 and fake.versions == {}


@pytest.mark.asyncio
async def test_a_switch_saves_only_the_cards_its_screen_shows(app: FastAPI, fake: FakeStore) -> None:
    await done(app, A, B)
    build = (await call(app, "GET", f"/hub/switch?to={B}")).json()
    assert (await switch(app, {"to": A})).status_code == 200  # another device takes Sol Ring
    assert (await switch(app, {"to": B}, build)).status_code == 409
    assert list(fake.ready) == [A]


@pytest.mark.asyncio
async def test_version_key_stops_a_second_simultaneous_save(
    app: FastAPI, fake: FakeStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await tick(app, *(await put_draft(app, A))["actions"])
    monkeypatch.setattr(store, "insert_version", AsyncMock(return_value=False))
    resp = await finish(app, 0)
    assert resp.status_code == 409 and fake.draft is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"added": [{"deck_id": A, "spot": 9, "stroke": "|"}]},
        {"added": [{"deck_id": B, "spot": 57}]},
        {"added": [{"deck_id": B, "colour": {"name": "teal", "hex": "#008080"}}]},
        {"added": [{"deck_id": B}, {"deck_id": B}]},
        {"added": [{"deck_id": A}]},
        {"retired": [C]},
        {"added": [{"deck_id": B, "spot": 1, "stroke": "|"}, {"deck_id": C, "spot": 1,
                                                             "stroke": "|"}]},
    ],
)
async def test_invalid_drafts_are_refused(app: FastAPI, fake: FakeStore, body: Any) -> None:
    await done(app, A)
    fake.writes.clear()
    resp = await call(app, "PUT", "/hub/draft", body)
    assert resp.status_code == 422, resp.text
    assert fake.writes == []


@pytest.mark.asyncio
async def test_unknown_deck_is_404(app: FastAPI, fake: FakeStore) -> None:
    resp = await call(app, "PUT", "/hub/draft", {"added": [{"deck_id": str(uuid.uuid4())}]})
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_retire_then_readd_returns_the_same_mark(app: FastAPI, fake: FakeStore) -> None:
    first = await done(app, A, B)
    gone = await done(app, retired=(A,))
    assert [d["state"] for d in gone["decks"]] == ["retired", "marked"]
    back = await done(app, A)
    mark = lambda hub: [(d["spot"], d["stroke"], d["colour"]) for d in hub["decks"]]  # noqa: E731
    assert mark(back) == mark(first)
    await done(app, retired=(A,))
    resp = await call(app, "PUT", "/hub/draft", {"added": [{"deck_id": A, "spot": 20}]})
    assert resp.status_code == 422


async def ask(app: FastAPI, deck_id: str, mark: Any, **more: Any) -> Any:
    wanted = {"deck_id": deck_id, "spot": mark["spot"], "stroke": mark["stroke"], **more}
    return await call(app, "PUT", "/hub/draft", {"added": [wanted]})


@pytest.mark.asyncio
async def test_a_retired_mark_is_reused_only_after_a_yes(app: FastAPI, fake: FakeStore) -> None:
    tivit = (await done(app, A, B))["decks"][0]
    assert (await ask(app, C, tivit)).status_code == 422  # still Tivit's
    await done(app, retired=(A,))
    [suggested] = (await put_draft(app, C))["added"]
    assert (suggested["spot"], suggested["stroke"]) != (tivit["spot"], tivit["stroke"])

    refused = await ask(app, C, tivit)
    assert refused.status_code == 409
    assert "Tivit" in refused.json()["details"] and "1 card needs" in refused.json()["details"]
    fake.draft = None
    draft = (await ask(app, C, tivit, reuse=True)).json()
    assert draft["added"][0]["colour"] == tivit["colour"]
    [sol] = [a for a in draft["actions"] if a["new_sleeve"]]
    assert sol["name"] == "Sol Ring" and [m["deck_id"] for m in sol["marks"]] == [B]
    # The draft already holds the yes.
    assert (await ask(app, C, tivit, colour=tivit["colour"])).status_code == 200

    await tick(app, *draft["actions"])
    body = (await finish(app, 2)).json()
    assert [d["deck_id"] for d in body["decks"]] == [B, C] and body["pending"] == 0
    # Tivit has no mark any more, so it gets another one.
    [again] = (await put_draft(app, A))["added"]
    assert (again["spot"], again["stroke"]) != (tivit["spot"], tivit["stroke"])
    await call(app, "DELETE", "/hub/draft")

    assert (await call(app, "POST", "/hub/undo", {"base_version": 3})).status_code == 200
    back = (await call(app, "GET", "/hub/draft")).json()
    assert all(a["ticked"] for a in back["actions"]) and len(back["actions"]) == len(
        draft["actions"]
    )


@pytest.mark.asyncio
async def test_a_reused_mark_keeps_its_colour(app: FastAPI, fake: FakeStore) -> None:
    tivit = (await done(app, A, B))["decks"][0]
    await done(app, retired=(A,))
    violet = {"name": "violet", "hex": "#8e24aa"}
    assert (await ask(app, C, tivit, reuse=True, colour=violet)).status_code == 422


@pytest.mark.asyncio
async def test_a_retired_mark_waits_until_its_cards_are_put_away(
    app: FastAPI, fake: FakeStore
) -> None:
    tivit = (await done(app, A, B))["decks"][0]
    draft = await put_draft(app, retired=(A,))
    [leader] = [a for a in draft["actions"] if a["name"] == "Tivit"]
    await tick(app, leader)
    await finish(app, 1)
    body = await hub(app)
    assert body["decks"][0]["state"] == "retired" and body["decks"][0]["to_do"] == 3
    refused = await ask(app, C, tivit, reuse=True)
    assert refused.status_code == 409 and "Tivit" in refused.json()["details"]


@pytest.mark.asyncio
async def test_an_unused_commander_is_work_for_the_retired_deck(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    await put_draft(app, retired=(A,))
    body = await hub(app)
    assert body["decks"][0]["to_do"] == 4  # Tivit and three Islands
    assert "unused" not in body


@pytest.mark.asyncio
async def test_ticks_and_discard(app: FastAPI, fake: FakeStore) -> None:
    key = (await put_draft(app, A))["actions"][0]["key"]
    saved = (await call(app, "PATCH", "/hub/draft/ticks", {"ticks": {key: True}})).json()
    assert saved["ticks"] == [key] and saved["refused"] == []
    draft = (await call(app, "GET", "/hub/draft")).json()
    assert draft["actions"][0]["ticked"] and draft["summary"]["ticked"] == 1
    assert (await call(app, "DELETE", "/hub/draft")).status_code == 200
    assert (await call(app, "GET", "/hub/draft")).status_code == 404
    assert (await call(app, "PATCH", "/hub/draft/ticks", {"ticks": {}})).status_code == 404


async def late(app: FastAPI, rev: int, **ticks: bool) -> Any:
    keys = {KEYS[k]: v for k, v in ticks.items()}
    body = (await call(app, "PATCH", "/hub/draft/ticks", {"ticks": keys, "rev": rev})).json()
    return [k for k in ticks if KEYS[k] in body["refused"]], body


KEYS: dict[str, str] = {}


async def seen_draft(app: FastAPI) -> int:
    draft = (await call(app, "GET", "/hub/draft")).json()
    KEYS.update(zip("abcd", (a["key"] for a in draft["actions"]), strict=False))
    return int(draft["rev"])


@pytest.mark.asyncio
async def test_a_late_tick_does_not_undo_a_newer_change(app: FastAPI, fake: FakeStore) -> None:
    await put_draft(app, A, B)
    phone = await seen_draft(app)
    # Meanwhile the desktop ticks two cards and takes one back.
    _, body = await late(app, phone, a=True, b=True)
    await late(app, body["rev"], a=False)
    refused, body = await late(app, phone, a=True, b=True, c=True)
    assert refused == ["a"] and set(body["ticks"]) == {KEYS["b"], KEYS["c"]}
    assert (await late(app, body["rev"], a=True))[0] == []  # now it has seen that change


@pytest.mark.asyncio
async def test_a_late_tick_is_not_for_a_newer_list(app: FastAPI, fake: FakeStore) -> None:
    draft = await put_draft(app, A)
    phone = await seen_draft(app)
    await call(app, "DELETE", "/hub/draft")
    await put_draft(app, A)
    assert (await late(app, phone, a=True))[0] == ["a"]
    # A card finished with Done elsewhere, or with another mark to draw.
    phone = await seen_draft(app)
    await tick(app, draft["actions"][0])
    await finish(app, 0)
    assert (await late(app, phone, a=True, b=True))[0] == ["a"]
    await call(app, "POST", "/hub/undo", {"base_version": 1})
    phone = await seen_draft(app)
    mark = {"spot": 30, "stroke": "(", "colour": draft["added"][0]["colour"]}
    await call(app, "PUT", "/hub/draft", {"added": [{"deck_id": A, **mark}]})
    assert (await late(app, phone, c=True))[0] == ["c"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "colours",
    [
        [],
        [{"name": str(n), "hex": "#000000"} for n in range(13)],
        [{"name": "red", "hex": "#ff0000"}, {"name": "Red ", "hex": "#00ff00"}],
        [{"name": "  ", "hex": "#ff0000"}],
        [{"name": "red", "hex": "ff0000"}],
        [{"name": "red", "hex": "#ff00"}],
    ],
)
async def test_colour_lists_are_validated(app: FastAPI, fake: FakeStore, colours: Any) -> None:
    resp = await call(app, "PUT", "/hub/colours", {"scope": "default", "colours": colours})
    assert resp.status_code == 422 and fake.defaults is None


@pytest.mark.asyncio
async def test_new_pool_copies_defaults_and_changes_leave_marked_decks(
    app: FastAPI, fake: FakeStore
) -> None:
    pink = [{"name": "pink", "hex": "#ff66aa"}]
    missing_pool = await call(app, "PUT", "/hub/colours", {"scope": "pool", "colours": pink})
    assert missing_pool.status_code == 404
    await call(app, "PUT", "/hub/colours", {"scope": "default", "colours": pink})
    hub = await done(app, A)
    assert hub["pool"]["colours"] == pink
    teal = [{"name": "teal", "hex": "#008080"}]
    await call(app, "PUT", "/hub/colours", {"scope": "pool", "colours": teal})
    hub = (await call(app, "GET", "/hub")).json()
    assert hub["pool"]["colours"] == teal and hub["default_colours"] == pink
    assert hub["decks"][0]["colour"] == pink[0]


@pytest.mark.asyncio
async def test_switch_builds_takes_apart_and_refuses_bad_requests(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    preview = (await call(app, "GET", f"/hub/switch?to={A}")).json()
    assert {i["action"] for i in preview["items"]} == {"add"} and fake.ready == {}
    assert (await switch(app, {"to": A})).json()["applied"] is True
    assert fake.ready[A]["cards"][SOL] == [1]
    swap = (await switch(app, {"from": A, "to": B})).json()
    assert ("Sol Ring", "keep") in {(i["name"], i["action"]) for i in swap["items"]}
    assert list(fake.ready) == [B]
    for bad, status in (
        ({}, 422), ({"from": B, "to": B}, 422), ({"from": A}, 409), ({"to": C}, 404),
    ):
        assert (await switch(app, bad)).status_code == status, bad
    idle = await switch(app, {"from": A})
    assert idle.json()["details"] == "Tivit is not ready"


@pytest.mark.asyncio
async def test_a_ready_deck_is_taken_apart_before_it_is_retired(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    assert (await switch(app, {"to": A})).status_code == 200
    refused = await call(app, "PUT", "/hub/draft", {"added": [], "retired": [A]})
    assert refused.status_code == 409
    assert "Tivit" in refused.json()["details"]

    assert (await switch(app, {"from": A})).status_code == 200
    await put_draft(app, retired=(A,))
    assert (await switch(app, {"to": A})).status_code == 409


async def delete_deck(app: FastAPI, fake: FakeStore, deck_id: str) -> Any:
    with patch.object(deck_service, "delete_deck", new=AsyncMock(return_value=True)) as delete:
        resp = await call(app, "DELETE", f"/decks/{deck_id}")
    if resp.status_code == 200:
        del fake.decks[deck_id]
    else:
        delete.assert_not_called()
    return resp


@pytest.mark.asyncio
async def test_deleting_a_pool_deck_retires_it_in_the_same_transaction(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    await put_draft(app, C, retired=(B,))
    app.state.read_engine.begin.reset_mock()
    assert (await delete_deck(app, fake, A)).status_code == 200
    app.state.read_engine.begin.assert_called_once()
    state = fake.versions[2]
    assert [(d["deck_id"], d["retired"]) for d in state["decks"]] == [(A, True), (B, False)]
    assert state["copies"] == fake.versions[1]["copies"]  # still in the box until ticked
    assert fake.draft
    assert fake.draft["base_version"] == 2 and fake.draft["retired"] == [B]
    first = (await hub(app))["decks"][0]
    assert first["name"] == "Tivit" and first["state"] == "retired"


@pytest.mark.asyncio
async def test_a_ready_deck_is_taken_apart_before_it_is_deleted(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    await switch(app, {"to": A})
    refused = await delete_deck(app, fake, A)
    assert refused.status_code == 409 and "Take Tivit apart" in refused.json()["details"]
    assert list(fake.versions) == [1] and A in fake.ready
    await switch(app, {"from": A})
    assert (await delete_deck(app, fake, A)).status_code == 200


def test_hub_routes_are_mcp_tools(app: FastAPI) -> None:
    names = {t.name for t in FastApiMCP(app).tools}
    assert {
        "get_hub", "set_hub_colours", "get_hub_draft", "set_hub_draft", "discard_hub_draft",
        "tick_hub_draft", "complete_hub_draft", "get_hub_switch", "switch_hub_decks",
        "undo_hub_done", "list_hub_candidates", "set_hub_printing",
    } <= names


async def change(app: FastAPI, **mark: Any) -> Any:
    return await call(app, "PUT", "/hub/draft", {"added": [{"deck_id": A, **mark}]})


NEW = {"spot": 20, "stroke": "("}


@pytest.mark.asyncio
async def test_a_saved_mark_changes_after_a_choice(app: FastAPI, fake: FakeStore) -> None:
    body = await done(app, A, B)
    tivit = body["decks"][0]
    assert tivit["inked"] == 5 and tivit["saved_mark"] == {
        k: tivit[k] for k in ("spot", "stroke", "colour")
    }
    refused = await change(app, **NEW)
    assert refused.status_code == 409 and "5 cards" in refused.json()["details"]
    assert "old_ink" in refused.json()["details"]
    fake.draft = None

    sleeves = (await change(app, **NEW, old_ink="sleeve")).json()
    assert sum(a["new_sleeve"] for a in sleeves["actions"]) == 5
    beside = (await change(app, **NEW, old_ink="keep")).json()
    assert not any(a["new_sleeve"] for a in beside["actions"]) and len(beside["actions"]) == 5
    # Sent again without the choice, the draft keeps it.
    assert (await change(app, **NEW)).json()["actions"] == beside["actions"]
    decks = {d["deck_id"]: d for d in (await hub(app))["decks"]}
    assert decks[A]["spot"] == 20 and decks[A]["saved_mark"]["spot"] == tivit["spot"]
    [old] = [d for d in decks.values() if d["mark_of"]]
    assert (old["mark_of"], old["spot"], old["name"]) == (A, tivit["spot"], "Tivit")

    # Back to the saved mark: nothing is left to change.
    none = (await change(app, spot=tivit["spot"], stroke=tivit["stroke"], colour=tivit["colour"]))
    assert none.json()["added"] == [] and none.json()["actions"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("old_ink", ["sleeve", "keep"])
async def test_a_changed_mark_is_saved_and_undone(
    app: FastAPI, fake: FakeStore, old_ink: str
) -> None:
    await done(app, A, B)
    await switch(app, {"to": A})
    draft = (await change(app, **NEW, old_ink=old_ink)).json()
    await tick(app, *draft["actions"][:2])
    body = (await finish(app, 1)).json()
    assert body["ready"][0]["cards"] == 5
    left = (await call(app, "GET", "/hub/draft")).json()["actions"]
    assert len(left) == 3 and all(a["new_sleeve"] == (old_ink == "sleeve") for a in left)
    await tick(app, *left)
    body = (await finish(app, 2)).json()
    assert body["pending"] == 0 and body["decks"][0]["inked"] == 5
    assert body["ready"][0]["cards"] == 5
    assert [d["mark_of"] for d in body["decks"] if d["mark_of"]] == (
        [] if old_ink == "sleeve" else [A]
    )
    await call(app, "POST", "/hub/undo", {"base_version": 3})
    assert (await call(app, "POST", "/hub/undo", {"base_version": 2})).status_code == 200
    back = (await call(app, "GET", "/hub/draft")).json()
    assert [a["key"] for a in back["actions"]] == [a["key"] for a in draft["actions"]]
    assert all(a["ticked"] for a in back["actions"])


@pytest.mark.asyncio
async def test_a_changed_mark_keeps_the_decks_version(app: FastAPI, fake: FakeStore) -> None:
    await done(app, A, B)
    update_tivit(fake)
    draft = (await change(app, **NEW, old_ink="keep")).json()
    assert draft["added"][0]["deck_version"] == 1
    assert "Rift" not in {a["name"] for a in draft["actions"]}


@pytest.mark.asyncio
async def test_a_changed_mark_must_be_free(app: FastAPI, fake: FakeStore) -> None:
    other = (await done(app, A, B))["decks"][1]
    resp = await change(app, spot=other["spot"], stroke=other["stroke"], old_ink="keep")
    assert resp.status_code == 422
    red = {"name": "red", "hex": "#e53935"}
    orange = {"name": "orange", "hex": "#fb8c00"}
    now = (await hub(app))["decks"][0]["colour"]
    colour = orange if now == red else red
    draft = (await change(app, colour=colour, old_ink="keep")).json()
    assert all(a["new_sleeve"] for a in draft["actions"])  # the same stroke cannot sit beside


@pytest.mark.asyncio
async def test_changing_a_mark_unticks_the_rows_that_draw_it(
    app: FastAPI, fake: FakeStore
) -> None:
    draft = await put_draft(app, A, B)
    ticks = {a["key"]: True for a in draft["actions"]}
    await call(app, "PATCH", "/hub/draft/ticks", {"ticks": ticks})
    moved = {"added": [{"deck_id": A, "spot": 30, "stroke": "|"}, {"deck_id": B}]}
    draft = (await call(app, "PUT", "/hub/draft", moved)).json()
    for action in draft["actions"]:
        assert action["ticked"] is all(m["deck_id"] != A for m in action["marks"]), action["name"]


@pytest.mark.asyncio
async def test_a_retired_mark_says_when_its_deck_is_gone(app: FastAPI, fake: FakeStore) -> None:
    await done(app, A, B)
    await done(app, retired=(A,))
    del fake.decks[A]
    hub = (await call(app, "GET", "/hub")).json()
    assert [d["deleted"] for d in hub["decks"]] == [True, False]


TIVIT, AMINATOU, ISLAND, NEGATE = (
    CATALOGUE[n][0] for n in ("Tivit", "Aminatou", "Snow-Covered Island", "Negate")
)


async def hub(app: FastAPI) -> Any:
    return (await call(app, "GET", "/hub")).json()


@pytest.mark.asyncio
async def test_a_draft_shows_the_marks_each_copy_will_get(
    app: FastAPI, fake: FakeStore
) -> None:
    draft = await put_draft(app, A, B)
    cards = (await hub(app))["cards"]
    sol = cards[SOL]
    assert (sol["name"], sol["type_line"], sol["cmc"], sol["colour"]) == (
        "Sol Ring", "Artifact", 2.0, 0)
    [copy_] = sol["copies"]
    assert copy_["place"] == "shared"
    assert sorted(copy_["marks"]) == sorted(copy_["draw"]) == sorted(copy_["decks"]) == [A, B]
    assert copy_["from"] == {"place": "collection", "deck_id": None}
    assert cards[TIVIT]["copies"][0]["commander_of"] == [A]
    assert [(c["copy"], c["place"], c["marks"]) for c in cards[ISLAND]["copies"]] == [
        (n, "solo", [A]) for n in (1, 2, 3)
    ]
    action = next(a for a in draft["actions"] if a["oracle_id"] == SOL)
    assert sorted(action["result"]) == [A, B]


@pytest.mark.asyncio
async def test_saved_cards_have_nothing_left_to_draw(app: FastAPI, fake: FakeStore) -> None:
    await done(app, A, B)
    [sol] = (await hub(app))["cards"][SOL]["copies"]
    assert sol["draw"] == [] and sol["from"] is None and sorted(sol["marks"]) == [A, B]

    await done(app, retired=(A,))
    cards = (await hub(app))["cards"]
    [sol] = cards[SOL]["copies"]
    assert sorted(sol["marks"]) == [A, B] and sol["decks"] == [B]  # the retired ink stays
    assert TIVIT not in cards


@pytest.mark.asyncio
async def test_a_copy_that_leaves_is_still_listed_until_done(app: FastAPI, fake: FakeStore) -> None:
    await done(app, A, B)
    await put_draft(app, retired=(A,))
    copies = (await hub(app))["cards"][ISLAND]["copies"]
    assert [(c["place"], c["from"], c["decks"]) for c in copies] == [
        ("collection", {"place": "solo", "deck_id": A}, [A])
    ] * 3


@pytest.mark.asyncio
async def test_a_new_mark_is_told_apart_from_the_old_ones(app: FastAPI, fake: FakeStore) -> None:
    fake.add_deck(C, "Third", "1 Sol Ring\n")
    await done(app, A, B)
    draft = await put_draft(app, C)
    [sol] = (await hub(app))["cards"][SOL]["copies"]
    assert sol["draw"] == [C] and sorted(sol["marks"]) == [A, B, C]
    action = next(a for a in draft["actions"] if a["oracle_id"] == SOL)
    assert [m["deck_id"] for m in action["marks"]] == [C] and sorted(action["result"]) == [A, B, C]


@pytest.mark.asyncio
async def test_a_missing_card_can_still_be_looked_up(
    app: FastAPI, fake: FakeStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(CATALOGUE, "Negate", (NEGATE, "Instant", ["U"], 0))
    fake.add_deck(C, "Third", "1 Negate\n")
    await done(app, C)
    card = (await hub(app))["cards"][NEGATE]
    [copy_] = card["copies"]
    assert (card["name"], copy_["place"], copy_["marks"], copy_["decks"]) == (
        "Negate", "missing", [], [C])


@pytest.mark.asyncio
async def test_each_decks_copies_add_up_basics_included(app: FastAPI, fake: FakeStore) -> None:
    fake.add_deck(C, "Third", "2 Snow-Covered Island\n")
    await put_draft(app, A, B, C)

    def uses(body: Any, deck_id: str) -> int:
        return sum(
            deck_id in one["decks"] for c in body["cards"].values() for one in c["copies"]
        )

    drafted = await hub(app)
    body = await done(app, A, B, C)
    for deck in body["decks"]:
        assert uses(drafted, deck["deck_id"]) == uses(body, deck["deck_id"]) == deck["cards"]
    island = next(c for c in body["cards"].values() if c["name"] == "Snow-Covered Island")
    assert [c["place"] for c in island["copies"]] == ["shared", "shared", "solo"]


@pytest.mark.asyncio
async def test_cards_can_be_narrowed_by_search_syntax_or_name(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    everything = await hub(app)
    syntax = (await call(app, "GET", "/hub?q=t:artifact")).json()
    name = (await call(app, "GET", "/hub?q=rIn")).json()
    assert list(syntax["cards"]) == [SOL] and len(everything["cards"]) > 1
    assert [c["name"] for c in name["cards"].values()] == ["Sol Ring"]
    assert syntax["counts"] == everything["counts"]


@pytest.mark.asyncio
async def test_done_saves_the_ticked_cards_and_keeps_the_rest_to_do(
    app: FastAPI, fake: FakeStore
) -> None:
    draft = await put_draft(app, A, B)
    assert (await finish(app, 0)).status_code == 422 and fake.versions == {}
    sol = next(a for a in draft["actions"] if a["oracle_id"] == SOL)
    await tick(app, sol)
    body = (await finish(app, 0)).json()
    assert [c["name"] for c in fake.versions[1]["copies"]] == ["Sol Ring"]
    assert body["draft"]["actions"] == len(draft["actions"]) - 1
    left = (await call(app, "GET", "/hub/draft")).json()
    assert left["added"] == left["retired"] == [] and left["base_version"] == 1
    await tick(app, *left["actions"])
    body = (await finish(app, 1)).json()
    assert body["draft"] is None and body["pending"] == 0 and body["counts"]["total"] == 6


@pytest.mark.asyncio
async def test_a_deck_change_with_nothing_to_do_can_be_saved(
    app: FastAPI, fake: FakeStore
) -> None:
    fake.add_deck(C, "Third", "1 Mystery Card\n")
    await put_draft(app, C)
    assert (await finish(app, 0)).status_code == 200


@pytest.mark.asyncio
async def test_undo_brings_the_draft_back_with_its_ticks(app: FastAPI, fake: FakeStore) -> None:
    draft = await put_draft(app, A, B)
    sol, *rest = sorted(draft["actions"], key=lambda a: a["oracle_id"] != SOL)
    await tick(app, sol)
    assert (await finish(app, 0)).json()["can_undo"] is True
    await tick(app, rest[0])
    body = (await call(app, "POST", "/hub/undo", {"base_version": 1})).json()
    assert body["pool"]["version"] == 0 and body["can_undo"] is False and fake.versions == {}
    back = (await call(app, "GET", "/hub/draft")).json()
    mark = lambda d: [(x["deck_id"], x["spot"], x["colour"]) for x in d["added"]]  # noqa: E731
    assert mark(back) == mark(draft)
    assert {a["key"] for a in back["actions"] if a["ticked"]} == {sol["key"], rest[0]["key"]}


@pytest.mark.asyncio
async def test_undo_of_a_retire_and_what_it_refuses(app: FastAPI, fake: FakeStore) -> None:
    assert (await call(app, "POST", "/hub/undo", {"base_version": 0})).status_code == 404
    await done(app, A, B)
    await done(app, retired=(A,))
    assert (await call(app, "POST", "/hub/undo", {"base_version": 1})).status_code == 409
    await put_draft(app, C)
    assert (await call(app, "POST", "/hub/undo", {"base_version": 2})).status_code == 409
    await call(app, "DELETE", "/hub/draft")
    assert (await call(app, "POST", "/hub/undo", {"base_version": 2})).status_code == 200
    assert fake.draft and fake.draft["retired"] == [A] and list(fake.versions) == [1]
    await call(app, "DELETE", "/hub/draft")
    await switch(app, {"to": A})
    refused = await call(app, "POST", "/hub/undo", {"base_version": 1})
    assert refused.status_code == 409 and "Tivit" in refused.json()["details"]


@pytest.mark.asyncio
async def test_a_new_deck_version_is_offered_and_updates_only_what_changed(
    app: FastAPI, fake: FakeStore
) -> None:
    body = await done(app, A, B)
    assert [d["update"] for d in body["decks"]] == [None, None]
    fake.decks[A]["lists"][2] = "Commander\n1 Tivit\n\nDeck\n1 Rift\n3 Snow-Covered Island\n"
    fake.decks[A]["version"] = 2
    assert [d["update"] for d in (await hub(app))["decks"]] == [{"version": 2, "cards": 1}, None]
    draft = await put_draft(app, A)
    assert {(a["name"], a["new_sleeve"]) for a in draft["actions"]} == {
        ("Rift", False), ("Sol Ring", True),
    }
    assert [d["state"] for d in (await hub(app))["decks"]] == ["marked", "updating"]
    body = await done(app, A)
    assert [d["update"] for d in body["decks"]] == [None, None]
    resp = await call(app, "PUT", "/hub/draft", {"added": [{"deck_id": A}]})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_a_ready_deck_says_what_it_holds_and_is_completed(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    await switch(app, {"to": A})
    await switch(app, {"to": B})
    ready = {r["deck_id"]: (r["cards"], r["of"], r["can_add"]) for r in (await hub(app))["ready"]}
    assert ready == {A: (5, 5, 0), B: (1, 2, 0)}  # Sol Ring is in A
    await switch(app, {"from": A})
    [only] = (await hub(app))["ready"]
    assert (only["cards"], only["of"], only["can_add"]) == (1, 2, 1)
    more = (await switch(app, {"to": B})).json()
    assert [i["name"] for i in more["items"] if i["action"] == "add"] == ["Sol Ring"]
    assert (await hub(app))["ready"][0]["cards"] == 2


@pytest.mark.asyncio
async def test_a_switch_pins_the_copies_of_decks_saved_with_counts(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    island = CATALOGUE["Snow-Covered Island"][0]
    await fake.set_ready(None, "", A, {SOL: 1, island: 3})  # as an older app saved it
    await switch(app, {"to": B})
    assert fake.ready[A]["cards"] == {SOL: [1], island: [1, 2, 3]}


def update_tivit(fake: FakeStore) -> None:
    fake.decks[A]["lists"][2] = "Commander\n1 Tivit\n\nDeck\n1 Rift\n3 Snow-Covered Island\n"
    fake.decks[A]["version"] = 2


@pytest.mark.asyncio
async def test_a_ready_decks_new_cards_go_straight_into_it(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    await switch(app, {"to": A})
    held = dict(fake.ready[A]["cards"])
    update_tivit(fake)
    draft = await put_draft(app, A)
    assert {a["name"]: (a["ready_decks"], a["to_ready"]) for a in draft["actions"]} == {
        "Rift": ([], A), "Sol Ring": ([A], None),
    }
    [rift] = (await hub(app))["cards"][CATALOGUE["Rift"][0]]["copies"]
    assert rift["to_ready"] == A
    body = await done(app, A)
    [ready] = body["ready"]
    assert (ready["cards"], ready["of"], ready["can_add"]) == (5, 5, 0)
    assert SOL not in fake.ready[A]["cards"]

    # Undo puts the ready deck back as it was too.
    await call(app, "POST", "/hub/undo", {"base_version": body["pool"]["version"]})
    assert fake.ready[A]["cards"] == held


@pytest.mark.asyncio
async def test_undo_leaves_a_deck_apart_that_was_taken_apart_since(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    await switch(app, {"to": A})
    update_tivit(fake)
    version = (await done(app, A))["pool"]["version"]
    await switch(app, {"from": A})
    assert (await call(app, "POST", "/hub/undo", {"base_version": version})).status_code == 200
    assert fake.ready == {}


@pytest.mark.asyncio
async def test_only_the_ticked_new_cards_are_in_the_ready_deck(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    await switch(app, {"to": A})
    update_tivit(fake)
    draft = await put_draft(app, A)
    await tick(app, *(a for a in draft["actions"] if a["name"] == "Sol Ring"))
    [ready] = (await finish(app, 1)).json()["ready"]
    assert (ready["cards"], ready["of"], ready["can_add"]) == (4, 5, 0)


@pytest.mark.asyncio
async def test_a_sold_card_is_missing_everywhere(
    app: FastAPI, fake: FakeStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await done(app, A, B)
    await switch(app, {"to": A})
    monkeypatch.setitem(CATALOGUE, "Sol Ring", (SOL, "Artifact", [], 0))
    body = await hub(app)
    assert [m["name"] for m in body["missing"]] == ["Sol Ring"] and body["pending"] == 0
    assert [c["place"] for c in body["cards"][SOL]["copies"]] == ["missing"]
    assert body["counts"]["shared"] == 0 and body["ready"][0]["cards"] == 4
    switched = (await call(app, "GET", f"/hub/switch?to={B}")).json()
    assert [m["name"] for m in switched["missing"]] == ["Sol Ring"]
    # Found again before the next Done: its ink was never forgotten.
    monkeypatch.setitem(CATALOGUE, "Sol Ring", (SOL, "Artifact", [], 1))
    body = await hub(app)
    assert body["missing"] == [] and body["pending"] == 0


@pytest.mark.asyncio
async def test_a_sold_card_no_deck_uses_is_forgotten(
    app: FastAPI, fake: FakeStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await done(app, A, B)
    draft = await put_draft(app, retired=(A, B))
    assert {"Aminatou", "Sol Ring", "Tivit"} <= {a["name"] for a in draft["actions"]}
    monkeypatch.setitem(CATALOGUE, "Sol Ring", (SOL, "Artifact", [], 0))
    assert "Sol Ring" not in {
        a["name"] for a in (await call(app, "GET", "/hub/draft")).json()["actions"]
    }


@pytest.mark.asyncio
async def test_a_renamed_deck_has_its_new_name_everywhere(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    fake.decks[A]["name"] = "Sphinx"
    assert [d["name"] for d in (await hub(app))["decks"]] == ["Sphinx", "Aminatou"]
    await switch(app, {"to": A})
    refused = await call(app, "PUT", "/hub/draft", {"retired": [A]})
    assert refused.json()["details"] == "Take Sphinx apart first"
    await call(app, "POST", "/hub/undo", {"base_version": 1})
    assert fake.versions == {1: fake.versions[1]}  # refused: it is ready
    await switch(app, {"from": A})
    await done(app, retired=(B,))
    await call(app, "POST", "/hub/undo", {"base_version": 2})
    assert fake.draft and fake.draft["added"] == []  # a new name is not a new version


@pytest.mark.asyncio
async def test_each_deck_says_how_many_cards_it_has_to_do(
    app: FastAPI, fake: FakeStore
) -> None:
    draft = await put_draft(app, A, B)
    assert [d["to_do"] for d in (await hub(app))["decks"]] == [5, 2]
    await tick(app, *(a for a in draft["actions"] if a["oracle_id"] in (SOL, ISLAND)))
    body = (await finish(app, 0)).json()
    assert [(d["state"], d["to_do"]) for d in body["decks"]] == [("marked", 1), ("marked", 1)]


@pytest.mark.asyncio
async def test_a_finished_deck_has_nothing_to_do_when_another_one_shares_its_cards(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A)
    await put_draft(app, B)
    assert [d["to_do"] for d in (await hub(app))["decks"]] == [0, 2]
    await done(app, B)
    await put_draft(app, retired=(A,))
    tivit, aminatou = (await hub(app))["decks"]
    assert tivit["to_do"] > 0 and aminatou["to_do"] == 0


@pytest.mark.asyncio
async def test_a_mistyped_search_is_an_error_but_a_name_never_is(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A, B)
    assert (await call(app, "GET", "/hub?q=t:((")).status_code == 422
    for name in ("Protection: Red", "rin", "zzz"):
        assert (await call(app, "GET", f"/hub?q={name}")).status_code == 200, name


@pytest.mark.asyncio
async def test_a_switch_tells_cards_to_mark_from_missing_ones(
    app: FastAPI, fake: FakeStore
) -> None:
    draft = await put_draft(app, B)
    await tick(app, next(a for a in draft["actions"] if a["oracle_id"] == AMINATOU))
    await finish(app, 0)
    out = (await call(app, "GET", f"/hub/switch?to={B}")).json()
    assert [(m["name"], m["to_do"]) for m in out["missing"]] == [("Sol Ring", True)]


@pytest.mark.asyncio
async def test_deleting_a_pool_deck_lists_the_cards_to_put_away(app: FastAPI, fake: FakeStore) -> None:
    assert (await done(app, A, B))["can_undo"] is True
    assert (await delete_deck(app, fake, A)).status_code == 200
    draft = (await call(app, "GET", "/hub/draft")).json()
    assert [(a["name"], a["to"]["place"]) for a in draft["actions"]] == [
        ("Tivit", "collection"), *[("Snow-Covered Island", "collection")] * 3
    ]
    # The deck is gone, so there is nothing to go back to.
    assert (await hub(app))["can_undo"] is False
    assert (await call(app, "POST", "/hub/undo", {"base_version": 2})).status_code == 409


@pytest.mark.asyncio
async def test_candidates_say_how_much_of_each_deck_the_pool_has(
    app: FastAPI, fake: FakeStore
) -> None:
    await done(app, A)
    found = (await call(app, "GET", "/hub/candidates")).json()["data"]
    assert [(d["name"], d["commander"], d["cards"], d["in_pool"]) for d in found] == [
        ("Aminatou", "Aminatou", 3, 1), ("Spare", None, 2, 0),
    ]


@pytest.mark.asyncio
async def test_finished_decks_are_offered_before_scraps(app: FastAPI, fake: FakeStore) -> None:
    fake.add_deck(str(uuid.uuid4()), "Shopping", "458 Snow-Covered Island\n")
    fake.add_deck(str(uuid.uuid4()), "Whole", "1 Tivit\n99 Snow-Covered Island\n")
    fake.add_deck(str(uuid.uuid4()), "Sixty", "60 Snow-Covered Island\n", format="pauper")
    found = (await call(app, "GET", "/hub/candidates")).json()["data"]
    assert [d["name"] for d in found] == [
        "Whole", "Sixty", "Tivit", "Aminatou", "Spare", "Shopping",
    ]


ISLAND = CATALOGUE["Snow-Covered Island"][0]
OLD, NEWER, OTHER = (str(uuid.UUID(int=n)) for n in (501, 502, 503))


def own_islands(fake: FakeStore, **owned: int) -> None:
    """The store lists the version with most copies first."""
    ids = {"old": OLD, "newer": NEWER, "other": OTHER}
    fake.printings[ISLAND] = [
        {"id": ids[k], "set": k, "owned": {"quantity": n}} for k, n in owned.items()
    ]


async def islands(app: FastAPI) -> list[str | None]:
    return [c["printing"] for c in (await hub(app))["cards"][ISLAND]["copies"]]


async def pick(app: FastAPI, card_id: int, printing: str) -> Any:
    return await call(app, "PATCH", f"/hub/cards/{ISLAND}", {"id": card_id, "printing": printing})


@pytest.mark.asyncio
async def test_the_versions_with_most_copies_are_suggested_first(
    app: FastAPI, fake: FakeStore
) -> None:
    own_islands(fake, old=2, newer=1, other=1)
    draft = await put_draft(app, A)
    assert await islands(app) == [OLD, OLD, NEWER]
    assert [a["printing"] for a in draft["actions"] if a["oracle_id"] == ISLAND] == [OLD, OLD, NEWER]
    card = (await hub(app))["cards"][ISLAND]
    assert [p["id"] for p in card["printings"]] == [OLD, NEWER, OTHER]


@pytest.mark.asyncio
async def test_a_version_picked_before_done_is_saved_with_the_card(
    app: FastAPI, fake: FakeStore
) -> None:
    own_islands(fake, old=3, newer=1)
    draft = await put_draft(app, A)
    body = (await pick(app, 2, NEWER)).json()
    assert [c["printing"] for c in body["cards"][ISLAND]["copies"]] == [OLD, NEWER, OLD]
    # Finishing the others first does not lose it.
    await tick(app, *(a for a in draft["actions"] if a["oracle_id"] != ISLAND or a["copy"] != 2))
    await finish(app, 0)
    [left] = (await call(app, "GET", "/hub/draft")).json()["actions"]
    assert left["printing"] == NEWER
    await tick(app, left)
    await finish(app, 1)
    own_islands(fake, newer=9, old=3)  # what is suggested changes, what is in the sleeves does not
    assert sorted(await islands(app)) == sorted([OLD, OLD, NEWER])


@pytest.mark.asyncio
async def test_a_version_changes_in_the_sleeve_without_a_to_do(
    app: FastAPI, fake: FakeStore
) -> None:
    own_islands(fake, old=3, newer=1)
    version = (await done(app, A))["pool"]["version"]
    body = (await pick(app, 1, NEWER)).json()
    assert body["pending"] == 0 and body["draft"] is None and body["pool"]["version"] == version
    assert await islands(app) == [NEWER, OLD, OLD]
    # The only copy of a version moves: the two cards change places.
    await pick(app, 3, NEWER)
    assert await islands(app) == [OLD, OLD, NEWER]


@pytest.mark.asyncio
async def test_only_a_version_you_own_can_be_picked(app: FastAPI, fake: FakeStore) -> None:
    own_islands(fake, old=3)
    await done(app, A)
    assert (await pick(app, 1, NEWER)).status_code == 422
    assert (await pick(app, 99, OLD)).status_code == 404
    assert (await call(app, "PATCH", f"/hub/cards/{B}", {"id": 1, "printing": OLD})).status_code == 404


@pytest.mark.asyncio
async def test_a_sold_version_gets_another_suggestion(app: FastAPI, fake: FakeStore) -> None:
    own_islands(fake, old=3, newer=1)
    await done(app, A)
    await pick(app, 1, NEWER)
    own_islands(fake, old=3)
    assert await islands(app) == [OLD, OLD, OLD]


@pytest.mark.asyncio
async def test_undo_keeps_the_versions(app: FastAPI, fake: FakeStore) -> None:
    own_islands(fake, old=3, newer=1, other=1)
    await done(app, A)
    fake.decks[A]["lists"][2] = "Commander\n1 Tivit\n\nDeck\n1 Sol Ring\n4 Snow-Covered Island\n"
    fake.decks[A]["version"] = 2
    await put_draft(app, A)
    await pick(app, 4, OTHER)
    version = (await done(app, A))["pool"]["version"]
    await pick(app, 2, NEWER)
    await call(app, "POST", "/hub/undo", {"base_version": version})
    assert await islands(app) == [OLD, NEWER, OLD, OTHER]


@pytest.mark.asyncio
async def test_a_switch_names_the_version_to_look_for(app: FastAPI, fake: FakeStore) -> None:
    own_islands(fake, old=2, newer=1)
    await done(app, A)
    items = (await call(app, "GET", f"/hub/switch?to={A}")).json()["items"]
    assert [i["printing"] for i in items if i["oracle_id"] == ISLAND] == [OLD, OLD, NEWER]


def test_draft_choices_share_the_ticks_column() -> None:
    row = {"base_version": 1, "added": [], "retired": [],
           "ticks": {"a:b": True, "printings": {ISLAND: {"1": OLD}}, "log": {"rev": 4}}}
    draft = store.unpack_draft(row)
    assert draft["ticks"] == {"a:b": True} and draft["printings"] == {ISLAND: {"1": OLD}}
    assert draft["log"] == {"rev": 4}
    assert store.pack_ticks(draft) == row["ticks"]
    assert store.pack_ticks({"ticks": {"a:b": True}}) == {"a:b": True}
