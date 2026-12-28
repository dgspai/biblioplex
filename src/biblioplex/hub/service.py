"""The Hub over the database: load the pinned decklists, compare, save."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from biblioplex.decks.service import effective_commander
from biblioplex.hub import marks, store
from biblioplex.hub.plan import EMPTY_STATE, Card, Deck, Plan, State, placed, plan, switch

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
            loaded.cards, tuple(e["commanders"]),
        ))
        out.info.update(loaded.info)
        out.owned.update(loaded.owned)
        out.unresolved += [
            {"deck_id": e["deck_id"], "name": name, "copies": qty}
            for name, qty in loaded.unresolved
        ]
    return out


def _compare(state: State, pool: _Pool, finished: set[str] | None = None) -> Plan:
    return plan(state, pool.wanted, pool.info, pool.owned, finished)


def _boxed(state: State) -> list[dict[str, Any]]:
    """The copies in the pool's box: inked ones back in the collection are only remembered."""
    return [c for c in state["copies"] if c["place"] != "collection"]


def _names(state: State) -> dict[str, str]:
    return {c["oracle_id"]: c["name"] for c in state["copies"]}


def _unused(state: State) -> list[dict[str, Any]]:
    """Inked copies no current deck uses."""
    current = {d["deck_id"] for d in state["decks"] if not d["retired"]}
    found: dict[str, dict[str, Any]] = {}
    for c in state["copies"]:
        if c["place"] == "shared" and c["marks"] and not current & set(c["marks"]):
            entry = found.setdefault(
                c["oracle_id"], {"oracle_id": c["oracle_id"], "name": c["name"], "copies": 0}
            )
            entry["copies"] += 1
    return sorted(found.values(), key=lambda e: e["name"].lower())


def _held(state: State, ready: dict[str, dict[str, Any]]) -> dict[tuple[str, int], str]:
    return placed(state, {d: r["cards"] for d, r in ready.items()})


def _holder(
    held: dict[tuple[str, int], str], copy: dict[str, Any], source: dict[str, Any] | None
) -> list[str]:
    """The ready deck a copy is in now, unless it is still in the collection."""
    deck_id = held.get((copy["oracle_id"], copy["copy"]))
    return [deck_id] if deck_id and (source or {}).get("place") != "collection" else []


def _draft_payload(
    version: int,
    draft: dict[str, Any],
    pool: _Pool,
    result: Plan,
    ready: dict[str, dict[str, Any]],
    state: State,
) -> dict[str, Any]:
    saved = {d["deck_id"] for d in state["decks"]}
    ticks = draft["ticks"]
    held = _held(state, ready)
    actions = [
        {**a, "ready_decks": _holder(held, a, a["from"]), "ticked": bool(ticks.get(a["key"]))}
        for a in result.actions
    ]
    names = {oid: card.name for oid, card in pool.info.items()}
    return {
        "object": "hub_draft",
        "base_version": draft["base_version"],
        "stale": draft["base_version"] != version,
        "added": [
            {**d, "fixed": d["deck_id"] in saved, "commanders": [
                {"oracle_id": o, "name": names.get(o, "")} for o in d["commanders"]
            ]}
            for d in draft["added"]
        ],
        "retired": draft["retired"],
        "actions": actions,
        "missing": result.missing,
        "unresolved": pool.unresolved,
        "unused": _unused(result.state),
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
    ) -> None:
        oracle_id = copy["oracle_id"]
        views.setdefault(oracle_id, []).append({
            "copy": copy["copy"],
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
        })

    for c in _boxed(after):
        a = changes.pop((c["oracle_id"], c["copy"]), None)
        users = [c["deck_id"]] if c["place"] == "solo" else [i for i in c["marks"] if i in current]
        view(
            c, c, c["marks"], users,
            a["from"] if a and a["from"] != a["to"] else None,
            [m["deck_id"] for m in a["marks"]] if a else [],
        )
    for a in changes.values():  # what leaves the pool
        deck_id = a["from"]["deck_id"]
        view(a, a["to"], a["result"], [deck_id] if deck_id else [], a["from"])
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


async def candidates(conn: _Connection) -> list[dict[str, Any]]:
    """Decks that could join the pool, with how many of their cards it already has."""
    pool = await store.get_pool(conn)
    state = (await store.latest_version(conn, pool["id"]))[1] if pool else EMPTY_STATE
    draft = await store.get_draft(conn, pool["id"]) if pool else None
    taken = {e["deck_id"] for e in state["decks"] if not e["retired"]}
    taken |= {d["deck_id"] for d in draft["added"]} if draft else set()
    have = Counter(c["oracle_id"] for c in _boxed(state))
    decks: dict[str, dict[str, Any]] = {}
    needs: dict[str, Counter[str]] = {}
    for row in await store.deck_cards(conn):
        deck_id = str(row["deck_id"])
        if deck_id in taken:
            continue
        deck = decks.setdefault(deck_id, {
            "deck_id": deck_id, "name": row["deck"], "commander": row["commander"], "cards": 0,
        })
        need = needs.setdefault(deck_id, Counter())
        if not row["qty"] or (row["section"] == "sideboard" and row["format"] == "commander"):
            continue
        if row["section"] == "commander" and not row["commander"]:
            deck["commander"] = " // ".join(filter(None, (deck["commander"], row["card_name"])))
        deck["cards"] += row["qty"]
        if row["oracle_id"]:
            need[str(row["oracle_id"])] += row["qty"]
    return [{**d, "in_pool": (needs[i] & have).total()} for i, d in decks.items()]


async def overview(conn: _Connection, q: str | None = None) -> dict[str, Any]:
    """GET /hub. Reads only. `q` narrows `cards` alone."""
    pool = await store.get_pool(conn)
    version, state = 0, EMPTY_STATE
    draft: dict[str, Any] | None = None
    ready: dict[str, dict[str, Any]] = {}
    if pool:
        version, state = await store.latest_version(conn, pool["id"])
        draft = await store.get_draft(conn, pool["id"])
        ready = await store.get_ready(conn, pool["id"])
    now = await _gather(conn, state)
    result = _compare(state, now)

    names = {**_names(state), **{o: c.name for o, c in now.info.items()}}
    entries = [(e, "retired" if e["retired"] else "marked") for e in state["decks"]]
    summary = None
    planned: Plan | None = None
    missing = result.missing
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
        full = _draft_payload(version, draft, after, planned, ready, state)
        summary = {
            "base_version": draft["base_version"],
            "stale": full["stale"],
            "added": list(adding),
            "retired": draft["retired"],
            **full["summary"],
        }

    held = {d.deck_id: d for d in now.wanted}
    readiness = _readiness(state, now, ready)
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
            "identity": marks.RING[e["spot"] - 1],
            "state": deck_state,
            "ready": deck_id in ready,
            "update": await _update(conn, held[deck_id]) if (
                deck_state == "marked" and deck_id in held
            ) else None,
            # Only a retired mark can outlive its deck.
            "deleted": deck_state == "retired" and await store.get_deck(conn, deck_id) is None,
            "cards": cards,
            "commanders": [
                {"oracle_id": o, "name": names.get(o, "")} for o in e["commanders"]
            ],
        })
    deck_names = {d["deck_id"]: d["name"] for d in decks}
    views = _card_views(state, planned, missing, ready)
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
            o: {"name": names.get(o, ""), **facts.get(o, unknown), "copies": copies}
            for o, copies in views.items()
        },
        "unused": _unused(state),
        "missing": result.missing,
        "unresolved": now.unresolved,
        "ready": [
            {"deck_id": d, "name": deck_names.get(d, ""), "built_at": r["built_at"],
             **readiness.get(d, {"cards": 0, "of": 0, "can_add": 0})}
            for d, r in ready.items()
        ],
        "pending": len(result.actions),
        "can_undo": version > 0 and not (draft and (draft["added"] or draft["retired"])),
        "draft": summary,
    }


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
    draft = await store.get_draft(conn, pool["id"]) if pool else None
    if pool is None or draft is None:
        raise HubError(404, "There is no draft")
    version, state = await store.latest_version(conn, pool["id"])
    after = await _gather(conn, state, draft)
    ready = await store.get_ready(conn, pool["id"])
    return _draft_payload(version, draft, after, _compare(state, after), ready, state)


def _still_drawn(
    ticks: dict[str, bool], before: dict[str, dict[str, Any]], entries: list[dict[str, Any]]
) -> dict[str, bool]:
    """Drop the ticks of rows that draw a mark which has since changed."""
    changed = {
        e["deck_id"] for e in entries
        if (prior := before.get(e["deck_id"]))
        and any(prior[k] != e[k] for k in ("spot", "stroke", "colour"))
    }

    def drawn(key: str) -> set[str]:
        parts = key.split(":")
        return set(parts[5].split(",")) if len(parts) > 5 else set()

    return {k: v for k, v in ticks.items() if not changed & drawn(k)}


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
    if pool:
        version, state = await store.latest_version(conn, pool["id"])
        old = await store.get_draft(conn, pool["id"])
        if old:
            before = {d["deck_id"]: d for d in old["added"]}
            ticks = old["ticks"]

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

    taken = {(e["spot"], e["stroke"]) for e in state["decks"]}
    chosen: dict[str, tuple[int, str]] = {}
    for a in added:
        deck_id, spot, stroke = a["deck_id"], a.get("spot"), a.get("stroke")
        saved = known.get(deck_id)
        if saved:
            fixed = (saved["spot"], saved["stroke"], saved["colour"])
            asked = (spot or fixed[0], stroke or fixed[1], a.get("colour") or fixed[2])
            if asked != fixed:
                raise HubError(422, "A saved deck's mark and colour are fixed")
        elif spot is not None or stroke is not None:
            if spot is None or stroke is None:
                raise HubError(422, "Give both spot and stroke, or neither")
            if (spot, stroke) in taken:
                raise HubError(422, f"Spot {spot} {stroke} is already taken")
            chosen[deck_id] = (spot, stroke)
            taken.add((spot, stroke))

    entries: list[dict[str, Any]] = []
    used = [e["colour"] for e in state["decks"] if not e["retired"]]
    for a in added:
        deck_id = a["deck_id"]
        meta = await store.get_deck(conn, deck_id)
        if meta is None:
            raise HubError(404, f"No deck with id {deck_id}")
        saved, prior = known.get(deck_id), before.get(deck_id)
        deck_version = prior["deck_version"] if prior else meta["version"]
        if saved and not saved["retired"] and deck_version == saved["deck_version"]:
            raise HubError(422, f"{meta['name']} is already up to date in the pool")
        loaded = await _load(conn, deck_id, deck_version, meta)
        if saved:
            mark = (saved["spot"], saved["stroke"])
            colour = saved["colour"]
        else:
            if deck_id in chosen:
                mark = chosen[deck_id]
            elif prior and (prior["spot"], prior["stroke"]) not in taken:
                mark = (prior["spot"], prior["stroke"])
            else:
                source = loaded.commanders or tuple(loaded.cards)
                found = await store.colour_identities(conn, list(source))
                identity = marks.identity(c for cs in found.values() for c in cs)
                suggestion = marks.suggest(identity, taken)
                if suggestion is None:
                    raise HubError(422, "Every mark in the pool is taken")
                mark = suggestion
            taken.add(mark)
            colour = a.get("colour") or (prior["colour"] if prior else None)
            if colour is None:
                colour = min(colours, key=used.count)
            elif colour not in colours and not (prior and colour == prior["colour"]):
                raise HubError(422, "Pick one of the pool's pen colours")
        used.append(colour)
        entries.append({
            "deck_id": deck_id,
            "name": meta["name"],
            "deck_version": deck_version,
            "spot": mark[0],
            "stroke": mark[1],
            "colour": colour,
            "commanders": prior["commanders"] if prior else sorted(loaded.commanders),
        })

    ticks = _still_drawn(ticks, before, entries)
    if pool is None:
        pool = await store.create_pool(conn, POOL_NAME, colours)
    draft = {"base_version": version, "added": entries, "retired": retired, "ticks": ticks}
    await store.save_draft(conn, pool["id"], draft)
    return await read_draft(conn)


async def discard_draft(conn: _Connection) -> None:
    await store.lock(conn)
    pool = await store.get_pool(conn)
    if pool:
        await store.delete_draft(conn, pool["id"])


async def tick(conn: _Connection, ticks: dict[str, bool]) -> list[str]:
    await store.lock(conn)
    pool = await store.get_pool(conn)
    draft = await store.get_draft(conn, pool["id"]) if pool else None
    if pool is None or draft is None:
        raise HubError(404, "There is no draft")
    merged = {k: v for k, v in {**draft["ticks"], **ticks}.items() if v}
    await store.save_draft(conn, pool["id"], {**draft, "ticks": merged})
    return sorted(merged)


async def done(conn: _Connection, base_version: int) -> dict[str, Any]:
    """Save the ticked cards as the next version. The others stay as the draft."""
    await store.lock(conn)
    pool = await _require_pool(conn)
    version, state = await store.latest_version(conn, pool["id"])
    stale = HubError(409, "The pool changed since this list was made. Reload it.")
    if base_version != version:
        raise stale
    draft = await store.get_draft(conn, pool["id"])
    if draft is None:
        raise HubError(404, "There is no draft")
    if draft["base_version"] != version:
        raise stale
    after = await _gather(conn, state, draft)
    actions = _compare(state, after).actions
    finished = {a["key"] for a in actions if draft["ticks"].get(a["key"])}
    if actions and not finished:
        raise HubError(422, "Tick the cards that are finished first")
    saved = _compare(state, after, finished).state
    if not await store.insert_version(conn, pool["id"], version + 1, saved):
        raise stale
    if len(finished) < len(actions):
        await store.save_draft(conn, pool["id"], _rest(version + 1))
    else:
        await store.delete_draft(conn, pool["id"])
    # A card that left a ready deck is no longer in it.
    ready = await store.get_ready(conn, pool["id"])
    now: dict[str, Counter[str]] = {d: Counter() for d in ready}
    for (oracle_id, _), deck_id in _held(saved, ready).items():
        now[deck_id][oracle_id] += 1
    for deck_id, held in now.items():
        if held != ready[deck_id]["cards"]:
            await store.set_ready(conn, pool["id"], deck_id, dict(held))
    return await overview(conn)


def _rest(version: int, ticks: dict[str, bool] | None = None) -> dict[str, Any]:
    """A draft that changes no deck: only what is still to do."""
    return {"base_version": version, "added": [], "retired": [], "ticks": ticks or {}}


async def undo(conn: _Connection, base_version: int) -> dict[str, Any]:
    """Take back the last Done: its version goes, and its draft returns with its ticks."""
    await store.lock(conn)
    pool = await _require_pool(conn)
    version, state = await store.latest_version(conn, pool["id"])
    if base_version != version:
        raise HubError(409, "The pool changed. Reload it.")
    if not version:
        raise HubError(404, "There is nothing to undo")
    draft = await store.get_draft(conn, pool["id"])
    if draft and (draft["added"] or draft["retired"]):
        raise HubError(409, "Finish or discard the current changes first")
    before = await store.version_state(conn, pool["id"], version - 1)
    old = {e["deck_id"]: e for e in before["decks"]}
    current = {i for i, e in old.items() if not e["retired"]}
    names = {e["deck_id"]: e["name"] for e in state["decks"]}
    for deck_id in current:
        if await store.get_deck(conn, deck_id) is None:
            raise HubError(409, f"{names[deck_id]} was deleted, so this cannot be undone")
    for deck_id in await store.get_ready(conn, pool["id"]):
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
    await store.delete_version(conn, pool["id"], version)
    await store.save_draft(conn, pool["id"], back)
    return await overview(conn)


def _work(action: dict[str, Any]) -> str:
    return str(action["key"]).rsplit(":", 1)[0]


async def switch_decks(
    conn: _Connection, old: str | None, new: str | None, *, apply: bool
) -> dict[str, Any]:
    if old is None and new is None:
        raise HubError(422, "Give a deck to take apart, to build, or both")
    if old == new:
        raise HubError(422, "`from` and `to` are the same deck")
    if apply:
        await store.lock(conn)
    pool = await _require_pool(conn)
    _, state = await store.latest_version(conn, pool["id"])
    ready = await store.get_ready(conn, pool["id"])
    now = await _gather(conn, state)
    decks = {d.deck_id: d for d in now.wanted}
    for deck_id in (old, new):
        if deck_id is not None and deck_id not in decks:
            raise HubError(404, f"Deck {deck_id} is not marked in the pool")
    if old is not None and old not in ready:
        raise HubError(409, f"Deck {old} is not ready")
    if old is not None and new is not None and new in ready:
        raise HubError(409, f"Deck {new} is already ready")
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
    if apply:
        if old is not None:
            await store.delete_ready(conn, pool["id"], old)
        if new is not None:
            await store.set_ready(conn, pool["id"], new, result.held)
    return {
        "object": "hub_switch",
        "from": old,
        "to": new,
        "items": result.items,
        "missing": [{**m, "to_do": m["oracle_id"] in to_mark} for m in result.missing],
        "applied": apply,
    }


async def retire_deleted_deck(conn: _Connection, deck_id: str) -> None:
    """Before a deck is deleted: retire its mark, and list its Solo cards to put away."""
    await store.lock(conn)
    pool = await store.get_pool(conn)
    if pool is None:
        return
    version, state = await store.latest_version(conn, pool["id"])
    draft = await store.get_draft(conn, pool["id"])
    if any(e["deck_id"] == deck_id and not e["retired"] for e in state["decks"]):
        others = await _gather(conn, state, {"added": [], "retired": [deck_id]})
        kept = _compare(state, others, set())
        version += 1
        if not await store.insert_version(conn, pool["id"], version, kept.state):
            raise HubError(409, "The pool changed while the deck was being deleted")
        if kept.actions and not draft:
            draft = _rest(version)
    await store.delete_ready(conn, pool["id"], deck_id)
    if draft:
        await store.save_draft(conn, pool["id"], {
            **draft,
            "base_version": version,
            "added": [d for d in draft["added"] if d["deck_id"] != deck_id],
            "retired": [d for d in draft["retired"] if d != deck_id],
        })
