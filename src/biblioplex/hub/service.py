"""The Hub over the database: load the pinned decklists, compare, save."""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from biblioplex.decks.service import effective_commander
from biblioplex.dsl.card_list_filter import dsl_error
from biblioplex.hub import marks, store
from biblioplex.hub.plan import (
    EMPTY_STATE,
    Card,
    Deck,
    Held,
    Plan,
    State,
    choose_printings,
    leaving,
    placed,
    plan,
    switch,
)

_Connection = Any

POOL_NAME = "Main"
DEFAULT_COLOURS = [
    {"name": "red", "hex": "#e53935"},
    {"name": "orange", "hex": "#fb8c00"},
    {"name": "yellow", "hex": "#fdd835"},
    {"name": "violet", "hex": "#8e24aa"},
]


class HubError(Exception):
    def __init__(self, status: int, details: str) -> None:
        super().__init__(details)
        self.status, self.details = status, details
        self.code = {404: "not_found", 409: "conflict"}.get(status, "bad_request")


@dataclass(frozen=True)
class _List:
    """One pinned decklist, resolved."""

    cards: dict[str, int]
    info: dict[str, Card]
    owned: dict[str, int]
    unresolved: list[tuple[str, int]]
    commanders: tuple[str, ...]


@dataclass
class _Pool:
    """The wanted decks, with everything the comparison needs."""

    wanted: list[Deck]
    info: dict[str, Card]
    owned: dict[str, int]
    unresolved: list[dict[str, Any]]


def _commanders(name: str | None, rows: list[Any]) -> tuple[str, ...]:
    """Oracle ids of the commander(s); a double-faced name also contains ' // '."""
    by_name: dict[str, str] = {}
    for row in rows:
        if row["oracle_id"]:
            for known in (row["card_name"], row["name"], str(row["name"]).split(" // ")[0]):
                by_name.setdefault(str(known).lower(), str(row["oracle_id"]))
    if not name:
        return ()
    parts = [name] if name.lower() in by_name else name.split(" // ")
    return tuple(by_name[p.lower()] for p in parts if p.lower() in by_name)


async def _load(conn: _Connection, deck_id: str, version: int, meta: dict[str, Any]) -> _List:
    decklist, rows = await store.card_rows(conn, deck_id, version)
    if meta["format"] == "commander":
        rows = [r for r in rows if r["section"] != "sideboard"]
    cards: dict[str, int] = {}
    info: dict[str, Card] = {}
    owned: dict[str, int] = {}
    unresolved = []
    for row in rows:
        if row["oracle_id"] is None:
            unresolved.append((row["card_name"], int(row["qty"])))
            continue
        oid = str(row["oracle_id"])
        cards[oid] = cards.get(oid, 0) + int(row["qty"])
        info[oid] = Card(row["name"])
        owned[oid] = int(row["qty_owned"] or 0)
    commander = effective_commander(meta["commander"], decklist)
    return _List(cards, info, owned, unresolved, _commanders(commander, rows))


async def _gather(
    conn: _Connection, state: State, draft: dict[str, Any] | None = None
) -> _Pool:
    """The decks the pool holds now, or would hold after `draft`."""
    changed = {*draft["retired"], *(d["deck_id"] for d in draft["added"])} if draft else set()
    entries = [
        e for e in state["decks"] if not e["retired"] and e["deck_id"] not in changed
    ] + (draft["added"] if draft else [])
    out = _Pool([], {}, {}, [])
    for e in entries:
        meta = await store.get_deck(conn, e["deck_id"])
        if meta is None:
            continue
        loaded = await _load(conn, e["deck_id"], e["deck_version"], meta)
        out.wanted.append(Deck(
            e["deck_id"], e["name"], e["deck_version"], e["spot"], e["stroke"], e["colour"],
            loaded.cards, tuple(e["commanders"]), e.get("new_sleeves", False),
        ))
        out.info.update(loaded.info)
        out.owned.update(loaded.owned)
        out.unresolved += [
            {"deck_id": e["deck_id"], "name": name, "copies": qty}
            for name, qty in loaded.unresolved
        ]
    rest = {c["oracle_id"] for c in state["copies"]} - out.owned.keys()
    out.owned.update(await store.owned(conn, sorted(rest)))
    return out


def _compare(state: State, pool: _Pool, finished: set[str] | None = None) -> Plan:
    return plan(state, pool.wanted, pool.info, pool.owned, finished)


async def _renamed(conn: _Connection, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The entries with the names their decks have today; a deleted deck keeps its last one."""
    out = []
    for e in entries:
        meta = await store.get_deck(conn, e.get("mark_of") or e["deck_id"])
        out.append({**e, "name": meta["name"]} if meta else e)
    return out


async def _load_state(conn: _Connection, pool: dict[str, Any]) -> tuple[int, State, _Pool]:
    """The saved pool without the cards that are no longer owned, and its decks."""
    version, state = await store.latest_version(conn, pool["id"])
    state = {**state, "decks": await _renamed(conn, state["decks"])}
    now = await _gather(conn, state)
    return version, _compare(state, now, set()).state, now


async def _load_draft(conn: _Connection, pool: dict[str, Any]) -> dict[str, Any] | None:
    draft = await store.get_draft(conn, pool["id"])
    return {**draft, "added": await _renamed(conn, draft["added"])} if draft else None


@dataclass(frozen=True)
class _Printings:
    owned: dict[str, list[dict[str, Any]]]
    of: dict[tuple[str, int], str]  # (card, copy id) -> printing


async def _printings(
    conn: _Connection, state: State, after: State | None = None,
    draft: dict[str, Any] | None = None,
) -> _Printings:
    """The printing of every copy, saved or planned: as picked, else the suggested one."""
    copies: dict[str, dict[int, str | None]] = {}
    for c in [*state["copies"], *(after or state)["copies"]]:
        copies.setdefault(c["oracle_id"], {}).setdefault(c["id"], c.get("printing"))
    for oracle_id, picked in (draft or {}).get("printings", {}).items():
        for card_id, printing in picked.items():
            if int(card_id) in copies.get(oracle_id, {}):
                copies[oracle_id][int(card_id)] = printing
    owned = await store.owned_printings(conn, sorted(copies)) if copies else {}
    return _Printings(owned, {
        (oracle_id, card_id): printing
        for oracle_id, wanted in copies.items()
        for card_id, printing in choose_printings(
            wanted, {p["id"]: p["owned"]["quantity"] for p in owned.get(oracle_id, [])}
        ).items()
    })


def _with_printings(state: State, of: dict[tuple[str, int], str]) -> State:
    return {**state, "copies": [
        {**c, "printing": printing} if (printing := of.get((c["oracle_id"], c["id"]))) else c
        for c in state["copies"]
    ]}


def _boxed(state: State) -> list[dict[str, Any]]:
    """The copies in the pool's box: inked ones back in the collection are only remembered."""
    return [c for c in state["copies"] if c["place"] != "collection"]


def _inked(state: State, deck_id: str, cards: dict[str, int]) -> int:
    """The cards of a deck that have its saved mark."""
    return sum(
        deck_id in c["marks"] and c["copy"] <= cards.get(c["oracle_id"], 0)
        for c in _boxed(state)
    )


def _saved_mark(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: entry[k] for k in ("spot", "stroke", "colour")}


def _names(state: State) -> dict[str, str]:
    return {c["oracle_id"]: c["name"] for c in state["copies"]}


def _held(state: State, ready: dict[str, dict[str, Any]]) -> dict[tuple[str, int], str]:
    return placed(state, {d: r["cards"] for d, r in ready.items()})


def _copies_in(held: dict[tuple[str, int], str], deck_id: str) -> Held:
    out: dict[str, list[int]] = {}
    for oracle_id, card_id in sorted(k for k, d in held.items() if d == deck_id):
        out.setdefault(oracle_id, []).append(card_id)
    return dict(out)


def _holder(
    held: dict[tuple[str, int], str], copy: dict[str, Any], source: dict[str, Any] | None
) -> list[str]:
    """The ready deck a copy is in now, unless it is still in the collection."""
    deck_id = held.get((copy["oracle_id"], copy.get("id", 0)))  # a missing copy has no id
    return [deck_id] if deck_id and (source or {}).get("place") != "collection" else []


def _into_ready(
    actions: list[dict[str, Any]],
    held: dict[tuple[str, int], str],
    ready: dict[str, dict[str, Any]],
    wanted: list[Deck],
) -> dict[str, str]:
    """Action key -> the ready deck its card stays in, or goes straight into because it lacks it."""
    needs = {
        d.deck_id: Counter(d.cards) - Counter(o for (o, _), i in held.items() if i == d.deck_id)
        for d in wanted if d.deck_id in ready
    }
    out: dict[str, str] = {}
    for a in actions:
        if a["to"]["place"] == "collection":
            continue
        oracle_id = a["oracle_id"]
        now = _holder(held, a, a["from"])
        lacking = [d for d, need in needs.items() if need[oracle_id] > 0]
        deck_id = next((d for d in now or lacking if d in a["result"]), None)
        if deck_id:
            out[a["key"]] = deck_id
            if not now:
                needs[deck_id][oracle_id] -= 1
    return out


def _work_for(action: dict[str, Any]) -> set[str]:
    """The decks a card has to be marked for, or has to leave."""
    decks = {m["deck_id"] for m in action["marks"]} | set(action["dropped"])
    if action["to"]["place"] == "collection":
        decks |= {action["from"]["deck_id"], *action["result"]}
    return decks - {None}


def _list_id(*shown: Any) -> str:
    """Names what a screen shows, so that a save can say which list it was made from."""
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()[:16]


def _log(draft: dict[str, Any] | None = None) -> dict[str, Any]:
    """When the draft was made and its ticks last changed: `at` has row keys and deck ids."""
    return (draft or {}).get("log") or {"rev": 0, "born": 0, "at": {}}


def _next_rev(log: dict[str, Any]) -> int:
    """Later than any before it, also those of a draft that is gone."""
    return max(int(log["rev"]) + 1, time.time_ns() // 1_000_000)


def _logged(log: dict[str, Any], rev: int, changed: Iterable[str]) -> dict[str, Any]:
    return {**log, "rev": rev, "at": {**log["at"], **dict.fromkeys(changed, rev)}}


def _draft_payload(
    version: int,
    draft: dict[str, Any],
    pool: _Pool,
    result: Plan,
    ready: dict[str, dict[str, Any]],
    state: State,
    printings: _Printings,
) -> dict[str, Any]:
    ticks = draft["ticks"]
    held = _held(state, ready)
    into = _into_ready(result.actions, held, ready, pool.wanted)
    actions = [
        {**a, "ready_decks": _holder(held, a, a["from"]), "to_ready": into.get(a["key"]),
         "printing": printings.of.get((a["oracle_id"], a["id"])),
         "ticked": bool(ticks.get(a["key"]))}
        for a in result.actions
    ]
    names = {oid: card.name for oid, card in pool.info.items()}
    rows = [{k: v for k, v in a.items() if k != "ticked"} for a in actions]
    return {
        "object": "hub_draft",
        "base_version": draft["base_version"],
        "rev": _log(draft)["rev"],
        "list_id": _list_id(draft["base_version"], draft["added"], draft["retired"], rows),
        "stale": draft["base_version"] != version,
        "added": [
            {**d, "commanders": [
                {"oracle_id": o, "name": names.get(o, "")} for o in d["commanders"]
            ]}
            for d in draft["added"]
        ],
        "retired": draft["retired"],
        "actions": actions,
        "missing": result.missing,
        "unresolved": pool.unresolved,
        "summary": {
            "actions": len(actions),
            "ticked": sum(a["ticked"] for a in actions),
            "marks_to_draw": sum(len(a["marks"]) for a in actions),
            "cards_to_move": sum(a["from"] != a["to"] for a in actions),
            "missing": len(result.missing),
        },
    }


async def _default_colours(conn: _Connection) -> list[dict[str, str]]:
    return await store.get_default_colours(conn) or DEFAULT_COLOURS


async def _require_pool(conn: _Connection) -> dict[str, Any]:
    pool = await store.get_pool(conn)
    if pool is None:
        raise HubError(404, "There is no pool yet")
    return pool


def _counts(state: State) -> dict[str, int]:
    current = {d["deck_id"]: d for d in state["decks"] if not d["retired"]}
    counts = dict.fromkeys(("shared", "commanders", "solo", "total", "marks"), 0)
    for c in _boxed(state):
        counts["marks"] += len(c["marks"])
        leads = any(
            c["oracle_id"] in d["commanders"] and i in c["marks"] for i, d in current.items()
        )
        section = "commanders" if leads and c["copy"] == 1 else c["place"]
        counts[section] += 1
        counts["total"] += 1
    return counts


def _card_views(
    state: State,
    planned: Plan | None,
    missing: list[dict[str, Any]],
    ready: dict[str, dict[str, Any]],
    into: dict[str, str],
    printings: _Printings,
) -> dict[str, list[dict[str, Any]]]:
    """Every copy of each card as saved, or as the draft will leave it."""
    after = planned.state if planned else state
    current = {d["deck_id"]: d for d in after["decks"] if not d["retired"]}
    changes = {(a["oracle_id"], a["copy"]): a for a in planned.actions} if planned else {}
    held = _held(state, ready)
    views: dict[str, list[dict[str, Any]]] = {}

    def view(
        copy: dict[str, Any], where: dict[str, Any], inked: list[str], decks: list[str],
        source: dict[str, Any] | None = None, draw: list[str] | None = None,
        to_ready: str | None = None,
    ) -> None:
        oracle_id = copy["oracle_id"]
        views.setdefault(oracle_id, []).append({
            "copy": copy["copy"],
            "id": copy.get("id"),
            "printing": printings.of.get((oracle_id, copy.get("id", 0))),
            "place": where["place"],
            "deck_id": where["deck_id"],
            "decks": decks,
            "marks": inked,
            "draw": draw or [],
            "from": source,
            "commander_of": [
                i for i in inked if i in current and oracle_id in current[i]["commanders"]
            ],
            "ready_decks": _holder(held, copy, source),
            "to_ready": to_ready,
        })

    for c in _boxed(after):
        a = changes.pop((c["oracle_id"], c["copy"]), None)
        users = [c["deck_id"]] if c["place"] == "solo" else [i for i in c["marks"] if i in current]
        view(
            c, c, c["marks"], users,
            a["from"] if a and a["from"] != a["to"] else None,
            [m["deck_id"] for m in a["marks"]] if a else [],
            into.get(a["key"]) if a else held.get((c["oracle_id"], c["id"])),
        )
    for a in changes.values():  # what leaves the pool
        deck_id = a["from"]["deck_id"]
        view(a, a["to"], a["result"], [deck_id] if deck_id else a["result"], a["from"])
    for m in missing:
        view(m, {"place": "missing", "deck_id": None}, [], m["deck_ids"])
    for copies in views.values():
        copies.sort(key=lambda c: c["copy"])
    return views


async def _narrow(
    conn: _Connection, q: str, views: dict[str, list[dict[str, Any]]], names: dict[str, str]
) -> dict[str, list[dict[str, Any]]]:
    found = await store.matching_cards(conn, q, list(views))
    if found is None:
        found = {o for o in views if q.lower() in names.get(o, "").lower()}
        error = None if found else dsl_error(q)
        if error:
            raise HubError(422, error)
    return {o: v for o, v in views.items() if o in found}


async def _update(conn: _Connection, deck: Deck) -> dict[str, Any] | None:
    """The deck's newer version, when its cards differ from the ones in the pool."""
    meta = await store.get_deck(conn, deck.deck_id)
    if meta is None or meta["version"] == deck.deck_version:
        return None
    new = await _load(conn, deck.deck_id, meta["version"], meta)
    if new.cards == deck.cards and set(new.commanders) == set(deck.commanders):
        return None
    before, after = Counter(deck.cards), Counter(new.cards)
    cards = max((after - before).total(), (before - after).total())
    return {"version": meta["version"], "cards": cards}


def _readiness(state: State, pool: _Pool, ready: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """For each ready deck: the cards of its list it holds, and those it could take now."""
    holds = {d: r["cards"] for d, r in ready.items()}
    out = {}
    for deck in pool.wanted:
        if deck.deck_id in ready:
            items = switch(state, deck.deck_id, deck, pool.info, holds).items
            found = Counter(i["action"] for i in items)
            out[deck.deck_id] = {
                "cards": found["keep"], "of": sum(deck.cards.values()), "can_add": found["add"],
            }
    return out


def _finished(cards: int, deck_format: str | None) -> bool:
    return cards == 100 if deck_format in (None, "commander") else cards >= 60


async def candidates(conn: _Connection) -> list[dict[str, Any]]:
    """Decks that could join the pool, finished ones first, with how many cards it has of each."""
    pool = await store.get_pool(conn)
    state = (await _load_state(conn, pool))[1] if pool else EMPTY_STATE
    draft = await store.get_draft(conn, pool["id"]) if pool else None
    taken = {e["deck_id"] for e in state["decks"] if not e["retired"]}
    taken |= {d["deck_id"] for d in draft["added"]} if draft else set()
    have = Counter(c["oracle_id"] for c in _boxed(state))
    decks: dict[str, dict[str, Any]] = {}
    formats: dict[str, str | None] = {}
    needs: dict[str, Counter[str]] = {}
    for row in await store.deck_cards(conn):
        deck_id = str(row["deck_id"])
        if deck_id in taken:
            continue
        deck = decks.setdefault(deck_id, {
            "deck_id": deck_id, "name": row["deck"], "commander": row["commander"], "cards": 0,
        })
        formats[deck_id] = row["format"]
        need = needs.setdefault(deck_id, Counter())
        if not row["qty"] or (row["section"] == "sideboard" and row["format"] == "commander"):
            continue
        if row["section"] == "commander" and not row["commander"]:
            deck["commander"] = " // ".join(filter(None, (deck["commander"], row["card_name"])))
        deck["cards"] += row["qty"]
        if row["oracle_id"]:
            need[str(row["oracle_id"])] += row["qty"]
    out = [{**d, "in_pool": (needs[i] & have).total()} for i, d in decks.items()]
    return sorted(out, key=lambda d: not _finished(d["cards"], formats[d["deck_id"]]))


async def overview(conn: _Connection, q: str | None = None) -> dict[str, Any]:
    """GET /hub. Reads only. `q` narrows `cards` alone."""
    pool = await store.get_pool(conn)
    version, state = 0, EMPTY_STATE
    now = _Pool([], {}, {}, [])
    draft: dict[str, Any] | None = None
    ready: dict[str, dict[str, Any]] = {}
    if pool:
        version, state, now = await _load_state(conn, pool)
        draft = await _load_draft(conn, pool)
        ready = await store.get_ready(conn, pool["id"])
    result = _compare(state, now)

    names = {**_names(state), **{o: c.name for o, c in now.info.items()}}
    entries = [(e, "retired" if e["retired"] else "marked") for e in state["decks"]]
    summary = None
    planned: Plan | None = None
    missing = result.missing
    into: dict[str, str] = {}
    printings = _Printings({}, {}) if draft else await _printings(conn, state)
    if draft:
        after = await _gather(conn, state, draft)
        names.update({o: c.name for o, c in after.info.items()})
        adding = {d["deck_id"]: d for d in draft["added"]}
        in_pool = {e["deck_id"] for e, s in entries if s == "marked"}
        entries = [
            (e, "retiring" if e["deck_id"] in draft["retired"] else s)
            for e, s in entries
            if e["deck_id"] not in adding
        ] + [(d, "updating" if i in in_pool else "not_marked") for i, d in adding.items()]
        planned = _compare(state, after)
        missing = planned.missing
        there = {e["deck_id"] for e, _ in entries}
        entries += [
            (e, "retired") for e in planned.state["decks"]
            if e.get("mark_of") and e["deck_id"] not in there
        ]
        printings = await _printings(conn, state, planned.state, draft)
        full = _draft_payload(version, draft, after, planned, ready, state, printings)
        summary = {
            "base_version": draft["base_version"],
            "stale": full["stale"],
            "added": list(adding),
            "retired": draft["retired"],
            **full["summary"],
        }
        into = {a["key"]: a["to_ready"] for a in full["actions"]}

    ticks = draft["ticks"] if draft else {}
    to_do = Counter(
        i for a in (planned or result).actions if not ticks.get(a["key"]) for i in _work_for(a)
    )
    held = {d.deck_id: d for d in now.wanted}
    readiness = _readiness(state, now, ready)
    saved_marks = {e["deck_id"]: _saved_mark(e) for e in state["decks"]}
    inked = {d.deck_id: _inked(state, d.deck_id, d.cards) for d in (after if draft else now).wanted}
    decks = []
    for e, deck_state in entries:
        deck_id = e["deck_id"]
        cards = sum(
            (c["place"] == "solo" and c["deck_id"] == deck_id)
            or (c["place"] == "shared" and deck_id in c["marks"] and deck_id in held)
            for c in state["copies"]
        )
        decks.append({
            "deck_id": deck_id,
            "name": e["name"],
            "deck_version": e["deck_version"],
            "spot": e["spot"],
            "stroke": e["stroke"],
            "colour": e["colour"],
            "saved_mark": saved_marks.get(deck_id),
            "inked": inked.get(deck_id, 0),
            "mark_of": e.get("mark_of"),
            "new_sleeves": e.get("new_sleeves", False),
            "identity": marks.RING[e["spot"] - 1],
            "state": deck_state,
            "ready": deck_id in ready,
            "update": await _update(conn, held[deck_id]) if (
                deck_state == "marked" and deck_id in held
            ) else None,
            # Only a retired mark can outlive its deck.
            "deleted": deck_state == "retired" and await store.get_deck(conn, deck_id) is None,
            "cards": cards,
            "to_do": to_do[deck_id],
            "commanders": [
                {"oracle_id": o, "name": names.get(o, "")} for o in e["commanders"]
            ],
        })
    deck_names = {d["deck_id"]: d["name"] for d in decks}
    views = _card_views(state, planned, missing, ready, into, printings)
    if q and q.strip() and views:
        views = await _narrow(conn, q.strip(), views, names)
    facts = await store.card_facts(conn, list(views)) if views else {}
    unknown = {"type_line": None, "cmc": 0.0, "colour": 0}
    return {
        "object": "hub",
        "pool": {**pool, "version": version} if pool else None,
        "default_colours": await _default_colours(conn),
        "decks": decks,
        "counts": _counts(state),
        "cards": {
            o: {"name": names.get(o, ""), **facts.get(o, unknown),
                "printings": printings.owned.get(o, []), "copies": copies}
            for o, copies in views.items()
        },
        "missing": result.missing,
        "unresolved": now.unresolved,
        "ready": [
            {"deck_id": d, "name": deck_names.get(d, ""), "built_at": r["built_at"],
             **readiness.get(d, {"cards": 0, "of": 0, "can_add": 0})}
            for d, r in ready.items()
        ],
        "pending": len(result.actions),
        "can_undo": pool is not None and await _can_undo(conn, pool, version, draft),
        "draft": summary,
    }


async def _can_undo(
    conn: _Connection, pool: dict[str, Any], version: int, draft: dict[str, Any] | None
) -> bool:
    if not version or (draft and (draft["added"] or draft["retired"])):
        return False
    before = await store.version_state(conn, pool["id"], version - 1)
    return not await _deleted(conn, before)


async def _deleted(conn: _Connection, state: State) -> list[dict[str, Any]]:
    return [
        e for e in state["decks"]
        if not e["retired"] and await store.get_deck(conn, e["deck_id"]) is None
    ]


async def set_colours(
    conn: _Connection, scope: str, colours: list[dict[str, str]]
) -> None:
    await store.lock(conn)
    if scope == "default":
        await store.set_default_colours(conn, colours)
    else:
        pool = await _require_pool(conn)
        await store.set_pool_colours(conn, pool["id"], colours)


async def read_draft(conn: _Connection) -> dict[str, Any]:
    pool = await store.get_pool(conn)
    draft = await _load_draft(conn, pool) if pool else None
    if pool is None or draft is None:
        raise HubError(404, "There is no draft")
    version, state, _ = await _load_state(conn, pool)
    after = await _gather(conn, state, draft)
    ready = await store.get_ready(conn, pool["id"])
    planned = _compare(state, after)
    printings = await _printings(conn, state, planned.state, draft)
    return _draft_payload(version, draft, after, planned, ready, state, printings)


def _remarked(
    before: dict[str, dict[str, Any]], entries: list[dict[str, Any]]
) -> set[str]:
    return {
        e["deck_id"] for e in entries
        if (prior := before.get(e["deck_id"]))
        and any(prior[k] != e[k] for k in ("spot", "stroke", "colour"))
    }


def _drawn(key: str) -> set[str]:
    """The decks whose mark this row draws."""
    parts = key.split(":")
    return set(parts[5].split(",")) if len(parts) > 5 else set()


async def save_draft(
    conn: _Connection, added: list[dict[str, Any]], retired: list[str]
) -> dict[str, Any]:
    """Replace the draft. Decks already in it keep their pinned version, mark and colour."""
    await store.lock(conn)
    pool = await store.get_pool(conn)
    colours = pool["colours"] if pool else await _default_colours(conn)
    version, state = 0, EMPTY_STATE
    before: dict[str, dict[str, Any]] = {}
    ticks: dict[str, bool] = {}
    picked: dict[str, Any] = {}
    old = None
    if pool:
        version, state, _ = await _load_state(conn, pool)
        old = await store.get_draft(conn, pool["id"])
        if old:
            before = {d["deck_id"]: d for d in old["added"]}
            ticks, picked = old["ticks"], old.get("printings", {})

    known = {e["deck_id"]: e for e in state["decks"]}
    ids = [a["deck_id"] for a in added]
    if len(set(ids)) != len(ids) or set(ids) & set(retired):
        raise HubError(422, "A deck can appear only once in a draft")
    for deck_id in retired:
        if deck_id not in known or known[deck_id]["retired"]:
            raise HubError(422, f"Deck {deck_id} is not in the pool")
    if pool and retired:
        ready = await store.get_ready(conn, pool["id"])
        for deck_id in retired:
            if deck_id in ready:
                raise HubError(409, f"Take {known[deck_id]['name']} apart first")

    taken = {
        (e["spot"], e["stroke"]) for e in state["decks"]
        if not e["retired"] or e["deck_id"] in ids
    }
    old_marks = {
        at: e for e in state["decks"] if (at := (e["spot"], e["stroke"])) not in taken
    }
    chosen: dict[str, tuple[int, str]] = {}
    for a in added:
        deck_id, spot, stroke = a["deck_id"], a.get("spot"), a.get("stroke")
        saved = known.get(deck_id)
        if spot is not None or stroke is not None:
            if spot is None or stroke is None:
                raise HubError(422, "Give both spot and stroke, or neither")
            if saved and (spot, stroke) == (saved["spot"], saved["stroke"]):
                chosen[deck_id] = (spot, stroke)
                continue
            if (spot, stroke) in taken:
                raise HubError(422, f"Spot {spot} {stroke} is already taken")
            old_deck = old_marks.get((spot, stroke))
            if old_deck and old_deck["deck_id"] in leaving(state):
                raise HubError(409, f"Put away the cards of {old_deck['name']} first")
            if old_deck and a.get("colour") not in (None, old_deck["colour"]):
                raise HubError(422, "A reused mark keeps its pen colour")
            chosen[deck_id] = (spot, stroke)
            taken.add((spot, stroke))

    entries: list[dict[str, Any]] = []
    asked: list[dict[str, Any]] = []
    used = [e["colour"] for e in state["decks"] if not e["retired"]]
    for a in added:
        deck_id = a["deck_id"]
        meta = await store.get_deck(conn, deck_id)
        if meta is None:
            raise HubError(404, f"No deck with id {deck_id}")
        saved, prior = known.get(deck_id), before.get(deck_id)
        in_pool = saved if saved and not saved["retired"] else None
        last = prior or saved
        mark = chosen.get(deck_id)
        colour = a.get("colour") or (last["colour"] if last else None)
        remarked = in_pool and last and (
            (mark or (last["spot"], last["stroke"]), colour)
            != ((in_pool["spot"], in_pool["stroke"]), in_pool["colour"])
        )
        deck_version = (
            prior["deck_version"] if prior
            else in_pool["deck_version"] if in_pool and remarked else meta["version"]
        )
        if in_pool and not remarked and deck_version == in_pool["deck_version"]:
            if prior:
                continue  # its mark is back to the saved one
            raise HubError(422, f"{meta['name']} is already up to date in the pool")
        loaded = await _load(conn, deck_id, deck_version, meta)
        if mark is None:
            own = (last["spot"], last["stroke"]) if last else None
            if own and (own not in taken or (saved and own == (saved["spot"], saved["stroke"]))):
                mark = own
            else:
                source = loaded.commanders or tuple(loaded.cards)
                found = await store.colour_identities(conn, list(source))
                identity = marks.identity(c for cs in found.values() for c in cs)
                suggestion = marks.suggest(identity, taken | old_marks.keys())
                if suggestion is None:
                    raise HubError(422, "Every mark in the pool has been used. Pick a retired one.")
                mark = suggestion
        taken.add(mark)
        if mark in old_marks:
            colour = old_marks[mark]["colour"]
        elif colour is None:
            colour = min(colours, key=used.count)
        elif colour not in colours and colour not in [e["colour"] for e in (prior, saved) if e]:
            raise HubError(422, "Pick one of the pool's pen colours")
        used.append(colour)
        asked.append(a)
        same = prior and mark == (prior["spot"], prior["stroke"]) and colour == prior["colour"]
        new_sleeves = a["old_ink"] == "sleeve" if a.get("old_ink") else bool(
            same and prior and prior.get("new_sleeves")
        )
        if saved and not a.get("old_ink") and not same and (
            {"spot": mark[0], "stroke": mark[1], "colour": colour} != _saved_mark(saved)
        ) and (inked := _inked(state, deck_id, loaded.cards)):
            cards = "1 card has" if inked == 1 else f"{inked} cards have"
            raise HubError(409, (
                f"{cards} the old mark of {meta['name']}. Send `old_ink`: `sleeve` for new "
                "sleeves, or `keep` to draw the new mark beside it."
            ))
        entries.append({
            "deck_id": deck_id,
            "name": meta["name"],
            "deck_version": deck_version,
            "spot": mark[0],
            "stroke": mark[1],
            "colour": colour,
            "commanders": prior["commanders"] if prior else sorted(loaded.commanders),
            **({"new_sleeves": True} if new_sleeves else {}),
        })

    changed = _remarked({**known, **before}, entries)
    ticks = {k: v for k, v in ticks.items() if not changed & _drawn(k)}
    log = _log(old)
    rev = _next_rev(log)
    log = _logged(log if old else {**log, "born": rev}, rev, changed)
    if pool is None:
        pool = await store.create_pool(conn, POOL_NAME, colours)
    draft = {"base_version": version, "added": entries, "retired": retired, "ticks": ticks,
             "printings": picked, "log": log}
    await store.save_draft(conn, pool["id"], draft)
    result = await read_draft(conn)
    for a, e in zip(asked, entries, strict=True):
        deck_id, mark = e["deck_id"], (e["spot"], e["stroke"])
        prior = before.get(deck_id)
        if a.get("reuse") or mark not in old_marks or (
            prior and mark == (prior["spot"], prior["stroke"])
        ):
            continue
        if sleeves := sum(deck_id in x["dropped"] for x in result["actions"]):
            cards = "1 card needs" if sleeves == 1 else f"{sleeves} cards need"
            raise HubError(409, (
                f"{old_marks[mark]['name']} used spot {mark[0]} {mark[1]}: {cards} a new sleeve. "
                "Send `reuse` to go ahead."
            ))
    return result


async def discard_draft(conn: _Connection) -> None:
    await store.lock(conn)
    pool = await store.get_pool(conn)
    if pool:
        await store.delete_draft(conn, pool["id"])


async def tick(
    conn: _Connection, ticks: dict[str, bool], seen: int | None = None
) -> dict[str, Any]:
    """Save ticks, except those that would undo a change made after revision `seen`."""
    await store.lock(conn)
    pool = await store.get_pool(conn)
    draft = await store.get_draft(conn, pool["id"]) if pool else None
    if pool is None or draft is None:
        raise HubError(404, "There is no draft")
    log = _log(draft)
    changes = {k: v for k, v in ticks.items() if v != bool(draft["ticks"].get(k))}
    refused = [
        k for k in changes
        if seen is not None
        and max(log["born"], *(log["at"].get(i, 0) for i in {k, *_drawn(k)})) > seen
    ]
    for k in refused:
        del changes[k]
    merged = {k: v for k, v in {**draft["ticks"], **changes}.items() if v}
    if changes:
        log = _logged(log, _next_rev(log), changes)
        await store.save_draft(conn, pool["id"], {**draft, "ticks": merged, "log": log})
    return {"ticks": sorted(merged), "rev": log["rev"], "refused": refused}


async def done(
    conn: _Connection, base_version: int, shown: str, ticks: list[str]
) -> dict[str, Any]:
    """Save the ticked cards as the next version. The others stay as the draft.

    `shown` and `ticks` are the caller's list and its ticks: anything else is refused.
    """
    await store.lock(conn)
    pool = await _require_pool(conn)
    version, state, _ = await _load_state(conn, pool)
    stale = HubError(409, "The pool changed since this list was made. Reload it.")
    if base_version != version:
        raise stale
    draft = await _load_draft(conn, pool)
    if draft is None:
        raise HubError(404, "There is no draft")
    if draft["base_version"] != version:
        raise stale
    after = await _gather(conn, state, draft)
    result = _compare(state, after)
    actions = result.actions
    ready = await store.get_ready(conn, pool["id"])
    printings = await _printings(conn, state, result.state, draft)
    current = _draft_payload(version, draft, after, result, ready, state, printings)
    finished = {a["key"] for a in current["actions"] if a["ticked"]}
    if shown != current["list_id"] or set(ticks) != finished:
        raise HubError(409, "This is not the list you had. Reload it and check the ticks.")
    if actions and not finished:
        raise HubError(422, "Tick the cards that are finished first")
    # `ready` is what each ready deck held before, for Undo.
    before = {d: r["cards"] for d, r in ready.items()}
    saved = {
        **_with_printings(_compare(state, after, finished).state, printings.of), "ready": before,
    }
    if not await store.insert_version(conn, pool["id"], version + 1, saved):
        raise stale
    if len(finished) < len(actions):
        log = _log(draft)
        rest = {**_rest(version + 1), "printings": draft.get("printings", {}),
                "log": _logged(log, _next_rev(log), finished)}
        await store.save_draft(conn, pool["id"], rest)
    else:
        await store.delete_draft(conn, pool["id"])
    # Cards for a ready deck go straight into it; one that left it is no longer in it.
    was = _held(state, ready)
    into = _into_ready(actions, was, ready, after.wanted)
    was |= {
        (a["oracle_id"], a["id"]): into[a["key"]]
        for a in actions if a["key"] in finished and a["key"] in into
    }
    holds = {d: _copies_in(was, d) for d in ready}
    holds = {d: _copies_in(placed(saved, holds), d) for d in ready}
    for deck_id, held in holds.items():
        if held != before[deck_id]:
            await store.set_ready(conn, pool["id"], deck_id, held)
    return await overview(conn)


def _rest(version: int) -> dict[str, Any]:
    """A new draft that changes no deck: only what is still to do."""
    rev = _next_rev(_log())
    return {"base_version": version, "added": [], "retired": [], "ticks": {},
            "log": {"rev": rev, "born": rev, "at": {}}}


async def undo(conn: _Connection, base_version: int) -> dict[str, Any]:
    """Take back the last Done: its version goes, and its draft returns with its ticks.

    Decks that are still ready hold again what they held before it.
    """
    await store.lock(conn)
    pool = await _require_pool(conn)
    version, state = await store.latest_version(conn, pool["id"])
    held = state.get("ready", {})
    state = {**state, "decks": await _renamed(conn, state["decks"])}
    if base_version != version:
        raise HubError(409, "The pool changed. Reload it.")
    if not version:
        raise HubError(404, "There is nothing to undo")
    draft = await store.get_draft(conn, pool["id"])
    if draft and (draft["added"] or draft["retired"]):
        raise HubError(409, "Finish or discard the current changes first")
    before = await store.version_state(conn, pool["id"], version - 1)
    before = {**before, "decks": await _renamed(conn, before["decks"])}
    old = {e["deck_id"]: e for e in before["decks"]}
    current = {i for i, e in old.items() if not e["retired"]}
    names = {e["deck_id"]: e["name"] for e in state["decks"]}
    for e in await _deleted(conn, before):
        raise HubError(409, f"{e['name']} was deleted, so this cannot be undone")
    ready = await store.get_ready(conn, pool["id"])
    for deck_id in ready:
        if deck_id not in current:
            raise HubError(409, f"Take {names[deck_id]} apart first")

    back = _rest(version - 1)
    back["added"] = [e for e in state["decks"] if not e["retired"] and e != old.get(e["deck_id"])]
    back["retired"] = [
        e["deck_id"] for e in state["decks"] if e["retired"] and e["deck_id"] in current
    ]
    # Copies of a card that need the same work are interchangeable, so their number is ignored.
    left = Counter(_work(a) for a in _compare(state, await _gather(conn, state)).actions)
    for action in _compare(before, await _gather(conn, before, back)).actions:
        if left[_work(action)]:
            left[_work(action)] -= 1
        else:
            back["ticks"][action["key"]] = True
    back["ticks"].update(draft["ticks"] if draft else {})
    # What is in the sleeves now, for the cards that were there before and those to do again.
    now = {(c["oracle_id"], c["id"]): c["printing"] for c in state["copies"] if c.get("printing")}
    kept = {(c["oracle_id"], c["id"]) for c in before["copies"]}
    if kept:
        await store.update_state(conn, pool["id"], version - 1, _with_printings(before, now))
    picked = {**(draft.get("printings", {}) if draft else {})}
    for (oracle_id, card_id), printing in now.items():
        if (oracle_id, card_id) not in kept:
            picked[oracle_id] = {**picked.get(oracle_id, {}), str(card_id): printing}
    back["printings"] = picked
    await store.delete_version(conn, pool["id"], version)
    await store.save_draft(conn, pool["id"], back)
    for deck_id in ready.keys() & held.keys():
        await store.set_ready(conn, pool["id"], deck_id, held[deck_id])
    return await overview(conn)


def _work(action: dict[str, Any]) -> str:
    return str(action["key"]).rsplit(":", 1)[0]


async def set_printing(
    conn: _Connection, oracle_id: str, card_id: int, printing: str
) -> dict[str, Any]:
    """Put another owned printing in a copy's sleeve. When all are in use, two copies swap."""
    await store.lock(conn)
    pool = await _require_pool(conn)
    version, state, _ = await _load_state(conn, pool)
    draft = await _load_draft(conn, pool)
    planned = _compare(state, await _gather(conn, state, draft)).state if draft else None
    printings = await _printings(conn, state, planned, draft)
    known = [c["id"] for c in [*state["copies"], *(planned or state)["copies"]]
             if c["oracle_id"] == oracle_id]
    if card_id not in known:
        raise HubError(404, "That card is not in the pool")
    owned = {p["id"]: p["owned"]["quantity"] for p in printings.owned.get(oracle_id, [])}
    if printing not in owned:
        raise HubError(422, "You do not own that version")
    chosen = {i: p for (o, i), p in printings.of.items() if o == oracle_id}
    users = [i for i, p in chosen.items() if p == printing and i != card_id]
    if len(users) >= owned[printing] and card_id in chosen:
        chosen[users[-1]] = chosen[card_id]
    chosen[card_id] = printing

    # Every copy is written, so a later suggestion cannot change the others.
    _, saved = await store.latest_version(conn, pool["id"])
    of = {(oracle_id, i): p for i, p in chosen.items()}
    in_pool = {c["id"] for c in saved["copies"] if c["oracle_id"] == oracle_id}
    if in_pool:
        await store.update_state(conn, pool["id"], version, _with_printings(saved, of))
    if draft and (to_do := {str(i): p for i, p in chosen.items() if i not in in_pool}):
        picked = {**draft.get("printings", {}), oracle_id: to_do}
        await store.save_draft(conn, pool["id"], {**draft, "printings": picked})
    return await overview(conn)


async def switch_decks(
    conn: _Connection, old: str | None, new: str | None, *, apply: bool, shown: str = ""
) -> dict[str, Any]:
    if old is None and new is None:
        raise HubError(422, "Give a deck to take apart, to build, or both")
    if old == new:
        raise HubError(422, "`from` and `to` are the same deck")
    if apply:
        await store.lock(conn)
    pool = await _require_pool(conn)
    _, state, now = await _load_state(conn, pool)
    ready = await store.get_ready(conn, pool["id"])
    decks = {d.deck_id: d for d in now.wanted}
    for deck_id in (old, new):
        if deck_id is not None and deck_id not in decks:
            raise HubError(404, "That deck is not marked in the pool")
    if old is not None and old not in ready:
        raise HubError(409, f"{decks[old].name} is not ready")
    if old is not None and new is not None and new in ready:
        raise HubError(409, f"{decks[new].name} is already ready")
    completing = new is not None and new in ready
    if new is not None:
        draft = await store.get_draft(conn, pool["id"])
        if draft and new in draft["retired"]:
            raise HubError(409, f"{decks[new].name} is being retired")
    result = switch(
        state, new if completing else old, decks[new] if new else None, now.info,
        {d: r["cards"] for d, r in ready.items()},
    )
    to_mark = {
        a["oracle_id"] for a in _compare(state, now).actions if new and new in a["result"]
    }
    printings = await _printings(conn, state)
    items = [{**i, "printing": printings.of.get((i["oracle_id"], i["id"]))} for i in result.items]
    missing = [{**m, "to_do": m["oracle_id"] in to_mark} for m in result.missing]
    current = _list_id(old, new, items, missing)
    if apply and shown != current:
        raise HubError(409, "The cards to move have changed. Check the list again.")
    if apply:
        held = _held(state, ready)
        for deck_id in ready.keys() - {old, new}:
            if (copies := _copies_in(held, deck_id)) != ready[deck_id]["cards"]:
                await store.set_ready(conn, pool["id"], deck_id, copies)
        if old is not None:
            await store.delete_ready(conn, pool["id"], old)
        if new is not None:
            await store.set_ready(conn, pool["id"], new, result.held)
    return {
        "object": "hub_switch",
        "from": old,
        "to": new,
        "list_id": current,
        "items": items,
        "missing": missing,
        "applied": apply,
    }


async def retire_deleted_deck(conn: _Connection, deck_id: str) -> None:
    """Before a deck is deleted: retire its mark, and list its Solo cards to put away."""
    await store.lock(conn)
    pool = await store.get_pool(conn)
    if pool is None:
        return
    version, state, _ = await _load_state(conn, pool)
    draft = await store.get_draft(conn, pool["id"])
    entry = next((e for e in state["decks"] if e["deck_id"] == deck_id), None)
    if entry and deck_id in await store.get_ready(conn, pool["id"]):
        raise HubError(409, f"Take {entry['name']} apart first")
    if entry and not entry["retired"]:
        others = await _gather(conn, state, {"added": [], "retired": [deck_id]})
        kept = _compare(state, others, set())
        version += 1
        if not await store.insert_version(conn, pool["id"], version, kept.state):
            raise HubError(409, "The pool changed while the deck was being deleted")
        if kept.actions and not draft:
            draft = _rest(version)
    if draft:
        await store.save_draft(conn, pool["id"], {
            **draft,
            "base_version": version,
            "added": [d for d in draft["added"] if d["deck_id"] != deck_id],
            "retired": [d for d in draft["retired"] if d != deck_id],
        })
