"""The two pure comparisons: what a draft changes, and what Switch moves."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

State = dict[str, Any]
EMPTY_STATE: State = {"decks": [], "copies": []}

_PLACE_ORDER = {"collection": 0, "shared": 1, "solo": 2}


@dataclass(frozen=True)
class Card:
    name: str


@dataclass(frozen=True)
class Deck:
    deck_id: str
    name: str
    deck_version: int
    spot: int
    stroke: str
    colour: dict[str, str]
    cards: dict[str, int]
    commanders: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    state: State
    actions: list[dict[str, Any]] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Switch:
    items: list[dict[str, Any]]
    held: dict[str, int]
    missing: list[dict[str, Any]]


def upgrade(state: State) -> State:
    """Basic lands were once a count without marks. Make them copies that still need theirs."""
    if "basics" not in state:
        return state
    unmarked = [
        {"oracle_id": b["oracle_id"], "name": b["name"], "copy": n,
         "place": "shared", "deck_id": None, "marks": []}
        for b in state["basics"] for n in range(1, b["qty"] + 1)
    ]
    return {"decks": state["decks"], "copies": [*state["copies"], *unmarked]}


def _entry(deck: Deck) -> dict[str, Any]:
    return {
        "deck_id": deck.deck_id,
        "name": deck.name,
        "deck_version": deck.deck_version,
        "spot": deck.spot,
        "stroke": deck.stroke,
        "colour": deck.colour,
        "commanders": sorted(deck.commanders),
        "retired": False,
    }


def _where(place: str, deck_id: str | None = None) -> dict[str, Any]:
    return {"place": place, "deck_id": deck_id}


def _missing(oracle_id: str, name: str, copy: int, deck_ids: list[str]) -> dict[str, Any]:
    return {"oracle_id": oracle_id, "name": name, "copy": copy, "deck_ids": deck_ids}


def _assign(
    records: list[dict[str, Any]], users: list[list[str]], current: set[str]
) -> tuple[list[dict[str, Any] | None], list[dict[str, Any]]]:
    """Give each needed copy an existing physical one: same number first, then best fit."""
    by_number = {r["copy"]: r for r in records}
    slots = [by_number.pop(n, None) for n in range(1, len(users) + 1)]
    spare = sorted(by_number.values(), key=lambda r: r["copy"])
    for i, ids in enumerate(users):
        if slots[i] is None and spare:

            def fit(r: dict[str, Any], ids: list[str] = ids) -> tuple[int, int, bool]:
                stale = sum(m in current and m not in ids for m in r["marks"])
                overlap = len(set(r["marks"]) & set(ids))
                return stale, -overlap, r["deck_id"] not in ids

            best = min(spare, key=fit)
            spare.remove(best)
            slots[i] = best
    return slots, spare


def _inherit(state: State, wanted: list[Deck]) -> State:
    """A retired mark given to another deck: its ink is that deck's from now on."""
    owner = {(d.spot, d.stroke): d.deck_id for d in wanted}
    heirs = {
        e["deck_id"]: heir for e in state["decks"]
        if e["retired"]
        and (heir := owner.get((e["spot"], e["stroke"]), e["deck_id"])) != e["deck_id"]
    }
    if not heirs:
        return state
    return {
        "decks": [e for e in state["decks"] if e["deck_id"] not in heirs],
        "copies": [
            {**c, "marks": [heirs.get(m, m) for m in c["marks"]]} for c in state["copies"]
        ],
    }


def leaving(state: State) -> set[str]:
    """Decks with a mark or a Solo card in the box on a copy that no current deck uses."""
    current = {d["deck_id"] for d in state["decks"] if not d["retired"]}
    return {
        i for c in state["copies"]
        if c["place"] != "collection" and not current & {*c["marks"], c["deck_id"]}
        for i in (*c["marks"], c["deck_id"]) if i
    }


def _transition(
    record: dict[str, Any] | None, ids: list[str], commander: bool, current: set[str]
) -> tuple[str, str | None, list[str], list[str], list[str]]:
    """One copy: (place, solo deck, marks it ends with, marks to draw, marks to drop).

    Dropping one takes a new sleeve. A card in the collection keeps its ink, wrong or not, until
    a deck needs it again.
    """
    old = record["marks"] if record else []
    if not ids:
        return "collection", None, old, [], []
    dropped = [m for m in old if m in current and m not in ids]
    ink = [] if dropped else old
    draw = [i for i in ids if i not in ink]
    ends_with = ink + draw
    if len(ids) == 1 and ends_with == ids and not commander:
        return "solo", ids[0], ends_with, draw, dropped
    return "shared", None, ends_with, draw, dropped


def plan(
    state: State, wanted: list[Deck], cards: dict[str, Card], owned: dict[str, int],
    finished: set[str] | None = None,
) -> Plan:
    """Compare the pool as it is with the decks it should hold. Missing copies are not saved.

    `finished` holds the keys of the actions already done: the others leave their card as it is.
    """
    current = {d.deck_id for d in wanted}
    state = _inherit(state, wanted)
    entries = {e["deck_id"]: e for e in state["decks"]}
    for gone in set(entries) - current:
        entries[gone] = {**entries[gone], "retired": True}
    entries.update({d.deck_id: _entry(d) for d in wanted})
    marks = {
        i: {"deck_id": i, "spot": e["spot"], "stroke": e["stroke"], "colour": e["colour"]}
        for i, e in entries.items()
    }

    records: dict[str, list[dict[str, Any]]] = {}
    for copy in state["copies"]:
        records.setdefault(copy["oracle_id"], []).append(copy)

    def name_of(oracle_id: str) -> str:
        if oracle_id in cards:
            return cards[oracle_id].name
        return str(records[oracle_id][0]["name"])

    everything = {*records, *(o for d in wanted for o in d.cards)}
    new_copies: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []

    for oracle_id in sorted(everything, key=lambda o: (name_of(o).lower(), o)):
        name = name_of(oracle_id)
        need = max((d.cards.get(oracle_id, 0) for d in wanted), default=0)
        have = records.get(oracle_id, [])
        sold = max(0, len(have) - owned.get(oracle_id, len(have)))
        have = sorted(have, key=lambda r: (
            r["place"] != "collection", len(current & set(r["marks"])), -r["copy"]
        ))[sold:]

        users = [
            [d.deck_id for d in wanted if d.cards.get(oracle_id, 0) >= n]
            for n in range(1, need + 1)
        ]
        slots, spare = _assign(have, users, current)
        free = max(0, owned.get(oracle_id, 0) - len(have))
        short: list[list[str]] = []
        todo: list[tuple[dict[str, Any] | None, list[str]]] = []
        for record, ids in zip(slots, users, strict=True):
            if record is None and not free:
                short.append(ids)
                continue
            free -= record is None
            todo.append((record, ids))
        todo += [(record, []) for record in spare]
        missing += [
            _missing(oracle_id, name, n, ids) for n, ids in enumerate(short, len(todo) + 1)
        ]

        for number, (record, ids) in enumerate(todo, 1):
            commander = any(oracle_id in d.commanders for d in wanted if d.deck_id in ids)
            place, solo, ends_with, draw, dropped = _transition(record, ids, commander, current)
            after = {
                "oracle_id": oracle_id, "name": name, "copy": number,
                "place": place, "deck_id": solo, "marks": ends_with,
            } if place != "collection" or ends_with else None
            source = (record["place"], record["deck_id"]) if record else ("collection", None)
            if source != (place, solo) or draw or dropped:
                parts = [oracle_id, source[0], source[1] or "", place, solo or ""]
                parts += [",".join(sorted(draw)), "sleeve" if dropped else "", str(number)]
                if finished is not None and ":".join(parts) not in finished:
                    after = {**record, "copy": number} if record else None
                actions.append({
                    "key": ":".join(parts),
                    "oracle_id": oracle_id,
                    "name": name,
                    "copy": number,
                    "of": len(todo) + len(short),
                    "from": _where(*source),
                    "to": _where(place, solo),
                    "marks": [marks[m] for m in draw],
                    "new_sleeve": bool(dropped),
                    "dropped": dropped,
                    "ink": record["marks"] if record else [],
                    "result": ends_with,
                })
            if after:
                new_copies.append(after)

    def rank(where: dict[str, Any]) -> tuple[int, str]:
        deck_id = where["deck_id"]
        return _PLACE_ORDER[where["place"]], entries[deck_id]["name"].lower() if deck_id else ""

    def order(action: dict[str, Any]) -> tuple[Any, ...]:
        ends = [rank(action["from"]), rank(action["to"])]
        return (*ends, action["name"].lower(), action["copy"])

    actions.sort(key=order)
    new_state = {"decks": list(entries.values()), "copies": new_copies}
    return Plan(new_state, actions, missing)


def _can_use(copy: dict[str, Any], deck_id: str) -> bool:
    if copy["place"] == "collection":
        return False
    if copy["place"] == "solo":
        return bool(copy["deck_id"] == deck_id)
    # A Shared copy without marks is a basic land from before they were marked: anyone's.
    return deck_id in copy["marks"] or not copy["marks"]


def _by_card(state: State) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for c in sorted(state["copies"], key=lambda c: c["copy"]):
        out.setdefault(c["oracle_id"], []).append(c)
    return out


def placed(state: State, ready: dict[str, dict[str, int]]) -> dict[tuple[str, int], str]:
    """Which ready deck holds each copy: (card, copy) -> deck."""
    out: dict[tuple[str, int], str] = {}
    for oracle_id, copies in _by_card(state).items():
        holders = [(d, held[oracle_id]) for d, held in ready.items() if held.get(oracle_id)]
        usable = {d: [c["copy"] for c in copies if _can_use(c, d)] for d, _ in holders}
        # The deck with the fewest copies to choose from goes first.
        for deck_id, n in sorted(holders, key=lambda h: len(usable[h[0]])):
            free = [i for i in usable[deck_id] if (oracle_id, i) not in out]
            out.update({(oracle_id, i): deck_id for i in free[:n]})
    return out


def switch(
    state: State,
    old: str | None,
    new: Deck | None,
    cards: dict[str, Card],
    ready: dict[str, dict[str, int]],
) -> Switch:
    """Take `old` apart and build `new`. `ready` is what each ready deck physically holds.

    The same deck twice completes it: what it holds stays, what it lacks is added.
    """
    where = placed(state, ready)
    pool = _by_card(state)
    items: list[dict[str, Any]] = []
    held: dict[str, int] = {}
    missing: list[dict[str, Any]] = []

    for oracle_id in {*pool, *(new.cards if new else {})}:
        copies = pool.get(oracle_id, [])
        need = new.cards.get(oracle_id, 0) if new else 0

        def nearest(c: dict[str, Any]) -> tuple[int, int]:
            holder = where.get((c["oracle_id"], c["copy"]))
            return (0 if holder and holder == old else 1 if holder is None else 2), c["copy"]

        usable = [c for c in copies if new and _can_use(c, new.deck_id)]
        chosen = {c["copy"] for c in sorted(usable, key=nearest)[:need]}
        if new:
            missing += [
                _missing(oracle_id, cards[oracle_id].name, len(copies) + n, [new.deck_id])
                for n in range(1, need - len(chosen) + 1)
            ]
        for c in copies:
            holder = where.get((oracle_id, c["copy"]))
            in_old = holder is not None and holder == old
            if c["copy"] in chosen:
                action = "keep" if in_old else "in_ready_deck" if holder else "add"
            elif in_old:
                action = "take_out"
            else:
                continue
            if action in ("keep", "add"):
                held[oracle_id] = held.get(oracle_id, 0) + 1
            items.append({
                "key": f"{oracle_id}:{action}:{c['copy']}",
                "oracle_id": oracle_id,
                "name": cards[oracle_id].name if oracle_id in cards else c["name"],
                "action": action,
                "place": c["place"],
                "deck_id": c["deck_id"],
                "copy": c["copy"],
                "of": len(copies) + need - len(chosen),
                "marks": c["marks"],
                "ready_decks": [holder] if action == "in_ready_deck" else [],
            })

    rank = {"take_out": 0, "add": 1, "in_ready_deck": 2, "keep": 3}
    items.sort(key=lambda i: (
        rank[i["action"]], _PLACE_ORDER[i["place"]], i["name"].lower(), i["copy"]
    ))
    return Switch(items, held, sorted(missing, key=lambda m: (m["name"].lower(), m["copy"])))
