"""The Hub over the database: load the pinned decklists, compare, save."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from biblioplex.decks.service import effective_commander
from biblioplex.hub import marks, store
from biblioplex.hub.plan import EMPTY_STATE, Card, Deck, Plan, State, plan, switch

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


def _is_basic(type_line: str | None) -> bool:
    words = (type_line or "").split("—")[0].split()
    return "Basic" in words and "Land" in words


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
        info[oid] = Card(row["name"], _is_basic(row["type_line"]))
        owned[oid] = int(row["qty_owned"] or 0)
    commander = effective_commander(meta["commander"], decklist)
    return _List(cards, info, owned, unresolved, _commanders(commander, rows))


async def _gather(
    conn: _Connection, state: State, draft: dict[str, Any] | None = None
) -> _Pool:
    """The decks the pool holds now, or would hold after `draft`."""
    retiring = set(draft["retired"]) if draft else set()
    entries = [
        e for e in state["decks"] if not e["retired"] and e["deck_id"] not in retiring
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


def _compare(state: State, pool: _Pool) -> Plan:
    return plan(state, pool.wanted, pool.info, pool.owned)


def _names(state: State) -> dict[str, str]:
    return {c["oracle_id"]: c["name"] for c in [*state["copies"], *state["basics"]]}


def _unused(state: State) -> list[dict[str, Any]]:
    """Inked copies no current deck uses."""
    current = {d["deck_id"] for d in state["decks"] if not d["retired"]}
    found: dict[str, dict[str, Any]] = {}
    for c in state["copies"]:
        if c["marks"] and not current & set(c["marks"]):
            entry = found.setdefault(
                c["oracle_id"], {"oracle_id": c["oracle_id"], "name": c["name"], "copies": 0}
            )
            entry["copies"] += 1
    return sorted(found.values(), key=lambda e: e["name"].lower())


def _holders(ready: dict[str, dict[str, Any]], oracle_id: str) -> list[str]:
    return [d for d, r in ready.items() if r["cards"].get(oracle_id)]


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
    actions = []
    for a in result.actions:
        holding = _holders(ready, a["oracle_id"])
        if a["from"]["place"] == "solo":
            holding = [d for d in holding if d == a["from"]["deck_id"]]
        elif a["from"]["place"] == "collection":
            holding = []
        actions.append({**a, "ready_decks": holding, "ticked": bool(ticks.get(a["key"]))})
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
            "marks_to_draw": sum(a["copies"] * len(a["marks"]) for a in actions),
            "cards_to_move": sum(a["copies"] for a in actions if a["from"] != a["to"]),
            "missing": sum(m["copies"] for m in result.missing),
        },
    }


async def _default_colours(conn: _Connection) -> list[dict[str, str]]:
    return await store.get_default_colours(conn) or DEFAULT_COLOURS


async def _require_pool(conn: _Connection) -> dict[str, Any]:
    pool = await store.get_pool(conn)
    if pool is None:
        raise HubError(404, "There is no pool yet")
    return pool


def _sections(
    state: State, ready: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, int]]:
    current = {d["deck_id"]: d for d in state["decks"] if not d["retired"]}
    shared: dict[str, dict[str, Any]] = {}
    solo: dict[str, dict[str, dict[str, Any]]] = {}
    counts = dict.fromkeys(("shared", "commanders", "basics", "solo", "total", "marks"), 0)
    for c in state["copies"]:
        oid = c["oracle_id"]
        base = {"oracle_id": oid, "name": c["name"]}
        counts["marks"] += len(c["marks"])
        if c["place"] == "solo":
            counts["solo"] += 1
            entry = solo.setdefault(c["deck_id"], {}).setdefault(
                oid, {**base, "copies": 0, "ready_decks": _holders(ready, oid)}
            )
            entry["copies"] += 1
            continue
        leads = [i for i, d in current.items() if oid in d["commanders"] and i in c["marks"]]
        counts["commanders" if leads and c["copy"] == 1 else "shared"] += 1
        entry = shared.setdefault(oid, {
            **base, "copies": [], "commander_of": leads, "ready_decks": _holders(ready, oid),
        })
        entry["copies"].append({"copy": c["copy"], "marks": c["marks"]})
    counts["basics"] = sum(b["qty"] for b in state["basics"])
    counts["total"] = sum(counts[k] for k in ("shared", "commanders", "basics", "solo"))

    def by_name(cards: Any) -> list[dict[str, Any]]:
        return sorted(cards, key=lambda c: c["name"].lower())

    return {
        "shared": by_name(shared.values()),
        "solo": [{"deck_id": d, "cards": by_name(solo[d].values())} for d in current if d in solo],
        "basics": by_name(
            {"oracle_id": b["oracle_id"], "name": b["name"], "copies": b["qty"],
             "ready_decks": _holders(ready, b["oracle_id"])}
            for b in state["basics"]
        ),
    }, counts


def _places(state: State) -> dict[str, dict[str, Any]]:
    """Where each card's first copy is, and how many copies there are."""
    current = {d["deck_id"]: d for d in state["decks"] if not d["retired"]}
    out: dict[str, dict[str, Any]] = {}
    for c in sorted(state["copies"], key=lambda c: c["copy"]):
        entry = out.setdefault(c["oracle_id"], {
            "place": c["place"], "deck_id": c["deck_id"], "marks": c["marks"], "copies": 0,
        })
        entry["copies"] += 1
    for b in state["basics"]:
        out[b["oracle_id"]] = {"place": "shared", "deck_id": None, "marks": [], "copies": b["qty"]}
    for oid, entry in out.items():
        entry["commander_of"] = [
            i for i, d in current.items() if oid in d["commanders"] and i in entry["marks"]
        ]
    return out


def _nowhere(place: str) -> dict[str, Any]:
    return {"place": place, "deck_id": None, "marks": [], "copies": 0, "commander_of": []}


def _card_views(
    state: State, planned: Plan | None, missing: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Each card as saved, or as the draft will leave it with the marks still to draw."""
    views: dict[str, dict[str, Any]] = {
        o: {**v, "draw": [], "from": None} for o, v in _places(state).items()
    }
    if planned:
        after = _places(planned.state)
        first = {a["oracle_id"]: a for a in planned.actions if a["copy"] == 1}
        for a in planned.actions:
            oid = a["oracle_id"]
            top = first.get(oid)
            views[oid] = {
                **(after.get(oid) or _nowhere("collection")),
                "draw": [m["deck_id"] for m in top["marks"]] if top else [],
                "from": top["from"] if top and top["from"] != top["to"] else None,
            }
    for m in missing:
        views.setdefault(m["oracle_id"], {**_nowhere("missing"), "draw": [], "from": None})
    return views


async def _narrow(
    conn: _Connection, q: str, views: dict[str, dict[str, Any]], names: dict[str, str]
) -> dict[str, dict[str, Any]]:
    found = await store.matching_cards(conn, q, list(views))
    if found is None:
        found = {o for o in views if q.lower() in names.get(o, "").lower()}
    return {o: v for o, v in views.items() if o in found}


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
    sections, counts = _sections(state, ready)

    names = {**_names(state), **{o: c.name for o, c in now.info.items()}}
    entries = [(e, "retired" if e["retired"] else "marked") for e in state["decks"]]
    summary = None
    planned: Plan | None = None
    missing = result.missing
    if draft:
        after = await _gather(conn, state, draft)
        names.update({o: c.name for o, c in after.info.items()})
        adding = {d["deck_id"]: d for d in draft["added"]}
        entries = [
            (e, "retiring" if e["deck_id"] in draft["retired"] else s)
            for e, s in entries
            if e["deck_id"] not in adding
        ] + [(d, "not_marked") for d in adding.values()]
        planned = _compare(state, after)
        missing = [*missing, *planned.missing]
        full = _draft_payload(version, draft, after, planned, ready, state)
        summary = {
            "base_version": draft["base_version"],
            "stale": full["stale"],
            "added": list(adding),
            "retired": draft["retired"],
            **full["summary"],
        }

    held = {d.deck_id: d.cards for d in now.wanted}
    stack = {b["oracle_id"]: b["qty"] for b in state["basics"]}
    decks = []
    for e, deck_state in entries:
        deck_id = e["deck_id"]
        basics = sorted(
            (
                {"oracle_id": o, "name": names.get(o, ""), "copies": min(q, stack[o])}
                for o, q in held.get(deck_id, {}).items() if o in stack
            ),
            key=lambda b: str(b["name"]).lower(),
        )
        cards = sum(
            (c["place"] == "solo" and c["deck_id"] == deck_id)
            or (c["place"] == "shared" and deck_id in c["marks"] and deck_id in held)
            for c in state["copies"]
        ) + sum(b["copies"] for b in basics)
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
            # Only a retired mark can outlive its deck.
            "deleted": deck_state == "retired" and await store.get_deck(conn, deck_id) is None,
            "cards": cards,
            "basics": basics,
            "commanders": [
                {"oracle_id": o, "name": names.get(o, "")} for o in e["commanders"]
            ],
        })
    deck_names = {d["deck_id"]: d["name"] for d in decks}
    views = _card_views(state, planned, missing)
    if q and q.strip() and views:
        views = await _narrow(conn, q.strip(), views, names)
    facts = await store.card_facts(conn, list(views)) if views else {}
    unknown = {"type_line": None, "cmc": 0.0, "colour": 0}
    return {
        "object": "hub",
        "pool": {**pool, "version": version} if pool else None,
        "default_colours": await _default_colours(conn),
        "decks": decks,
        "counts": counts,
        "cards": {
            o: {
                "name": names.get(o, ""), **facts.get(o, unknown), **view,
                "ready_decks": _holders(ready, o),
            }
            for o, view in views.items()
        },
        "sections": sections,
        "unused": _unused(state),
        "missing": result.missing,
        "unresolved": now.unresolved,
        "ready": [
            {"deck_id": d, "name": deck_names.get(d, ""), "built_at": r["built_at"],
             "cards": sum(r["cards"].values())}
            for d, r in ready.items()
        ],
        "pending": len(result.actions),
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
            if not saved["retired"]:
                raise HubError(422, f"Deck {deck_id} is already in the pool")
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
    """Save the draft as the next version."""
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
    result = _compare(state, await _gather(conn, state, draft))
    if not await store.insert_version(conn, pool["id"], version + 1, result.state):
        raise stale
    await store.delete_draft(conn, pool["id"])
    return await overview(conn)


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
    if new is not None and new in ready:
        raise HubError(409, f"Deck {new} is already ready")
    if new is not None:
        draft = await store.get_draft(conn, pool["id"])
        if draft and new in draft["retired"]:
            raise HubError(409, f"{decks[new].name} is being retired")
    result = switch(
        state, old, decks[new] if new else None, now.info,
        {d: r["cards"] for d, r in ready.items()},
    )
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
        "missing": result.missing,
        "applied": apply,
    }


async def retire_deleted_deck(conn: _Connection, deck_id: str) -> None:
    """Before a deck is deleted: retire its mark and drop it from ready and the draft."""
    await store.lock(conn)
    pool = await store.get_pool(conn)
    if pool is None:
        return
    version, state = await store.latest_version(conn, pool["id"])
    draft = await store.get_draft(conn, pool["id"])
    if any(e["deck_id"] == deck_id and not e["retired"] for e in state["decks"]):
        others = await _gather(conn, state, {"added": [], "retired": [deck_id]})
        # Only what is physically there now: nothing is bought or built by deleting.
        others.owned = {}
        for c in state["copies"]:
            others.owned[c["oracle_id"]] = others.owned.get(c["oracle_id"], 0) + 1
        others.owned.update({b["oracle_id"]: b["qty"] for b in state["basics"]})
        version += 1
        if not await store.insert_version(
            conn, pool["id"], version, _compare(state, others).state
        ):
            raise HubError(409, "The pool changed while the deck was being deleted")
    await store.delete_ready(conn, pool["id"], deck_id)
    if draft:
        await store.save_draft(conn, pool["id"], {
            **draft,
            "base_version": version,
            "added": [d for d in draft["added"] if d["deck_id"] != deck_id],
            "retired": [d for d in draft["retired"] if d != deck_id],
        })
