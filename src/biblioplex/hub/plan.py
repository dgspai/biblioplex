"""The two pure comparisons: what a draft changes, and what Switch moves."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

State = dict[str, Any]
EMPTY_STATE: State = {"decks": [], "copies": [], "basics": []}

_PLACE_ORDER = {"collection": 0, "shared": 1, "solo": 2}


@dataclass(frozen=True)
class Card:
    name: str
    basic: bool = False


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


def _missing(oracle_id: str, name: str, copies: int, deck_ids: list[str]) -> dict[str, Any]:
    return {"oracle_id": oracle_id, "name": name, "copies": copies, "deck_ids": deck_ids}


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


def _transition(
    record: dict[str, Any] | None, ids: list[str], commander: bool, current: set[str]
) -> tuple[str, str | None, list[str], list[str], bool]:
    """One copy: (place, solo deck, marks it ends with, marks to draw, new sleeve)."""
    old = record["marks"] if record else []
    sleeve = any(m in current and m not in ids for m in old)
    ink = [] if sleeve else old
    draw = [i for i in ids if i not in ink]
    ends_with = ink + draw
    if len(ids) == 1 and ends_with == ids and not commander:
        return "solo", ids[0], ends_with, draw, sleeve
    if ids or (ink and record and record["place"] == "shared"):
        return "shared", None, ends_with, draw, sleeve
    return "collection", None, [], [], sleeve


def plan(
    state: State, wanted: list[Deck], cards: dict[str, Card], owned: dict[str, int]
) -> Plan:
    """Compare the pool as it is with the decks it should hold. Missing copies are not saved."""
    current = {d.deck_id for d in wanted}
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
    old_basics = {b["oracle_id"]: b for b in state["basics"]}

    def name_of(oracle_id: str) -> str:
        if oracle_id in cards:
            return cards[oracle_id].name
        known = records.get(oracle_id) or [old_basics[oracle_id]]
        return str(known[0]["name"])

    everything = {*records, *old_basics, *(o for d in wanted for o in d.cards)}
    new_copies: list[dict[str, Any]] = []
    new_basics: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    grouped: dict[tuple[Any, ...], list[int]] = {}
    totals: dict[str, int] = {}
    results: dict[tuple[Any, ...], list[str]] = {}

    for oracle_id in sorted(everything, key=lambda o: (name_of(o).lower(), o)):
        name = name_of(oracle_id)
        need = max((d.cards.get(oracle_id, 0) for d in wanted), default=0)
        have = records.get(oracle_id, [])

        if oracle_id in old_basics or (oracle_id in cards and cards[oracle_id].basic):
            before = old_basics[oracle_id]["qty"] if oracle_id in old_basics else 0
            after = min(need, max(owned.get(oracle_id, 0), before))
            if after:
                new_basics.append({"oracle_id": oracle_id, "name": name, "qty": after})
            if need > after:
                wanting = [d.deck_id for d in wanted if d.cards.get(oracle_id, 0) > after]
                missing.append(_missing(oracle_id, name, need - after, wanting))
            if after != before:
                ends = ("collection", "shared") if after > before else ("shared", "collection")
                key: tuple[Any, ...] = (oracle_id, ends[0], None, ends[1], None, (), False)
                grouped[key] = list(range(min(before, after) + 1, max(before, after) + 1))
                totals[oracle_id] = max(need, after) if after > before else before
            continue

        users = [
            [d.deck_id for d in wanted if d.cards.get(oracle_id, 0) >= n]
            for n in range(1, need + 1)
        ]
        slots, spare = _assign(have, users, current)
        free = max(0, owned.get(oracle_id, 0) - len(have))
        short: list[list[str]] = []
        totals[oracle_id] = max(need, len(have))
        todo: list[tuple[dict[str, Any] | None, list[str]]] = []
        for record, ids in zip(slots, users, strict=True):
            if record is None and not free:
                short.append(ids)
                continue
            free -= record is None
            todo.append((record, ids))
        todo += [(record, []) for record in spare]
        if short:
            missing.append(_missing(oracle_id, name, len(short), short[0]))

        for number, (record, ids) in enumerate(todo, 1):
            commander = any(oracle_id in d.commanders for d in wanted if d.deck_id in ids)
            place, solo, ends_with, draw, sleeve = _transition(record, ids, commander, current)
            if place != "collection":
                new_copies.append({
                    "oracle_id": oracle_id, "name": name, "copy": number,
                    "place": place, "deck_id": solo, "marks": ends_with,
                })
            source = (record["place"], record["deck_id"]) if record else ("collection", None)
            if source != (place, solo) or draw or sleeve:
                key = (oracle_id, *source, place, solo, tuple(draw), sleeve)
                grouped.setdefault(key, []).append(number)
                results.setdefault(key, ends_with)

    actions = []
    for key, numbers in grouped.items():
        oracle_id, src, src_deck, dst, dst_deck, draw, sleeve = key
        parts = [oracle_id, src, src_deck or "", dst, dst_deck or "", ",".join(sorted(draw))]
        parts += ["sleeve" if sleeve else "", ",".join(map(str, numbers))]
        actions.append({
            "key": ":".join(parts),
            "oracle_id": oracle_id,
            "name": name_of(oracle_id),
            "basic": oracle_id in old_basics or (oracle_id in cards and cards[oracle_id].basic),
            "copies": len(numbers),
            "of": totals[oracle_id],
            "from": _where(src, src_deck),
            "to": _where(dst, dst_deck),
            "marks": [marks[m] for m in draw],
            "new_sleeve": sleeve,
            "copy": numbers[0],
            "result": results.get(key, []),
        })

    def rank(where: dict[str, Any]) -> tuple[int, str]:
        deck_id = where["deck_id"]
        return _PLACE_ORDER[where["place"]], entries[deck_id]["name"].lower() if deck_id else ""

    def order(action: dict[str, Any]) -> tuple[Any, ...]:
        ends = [rank(action["from"]), rank(action["to"])]
        return (*ends, action["name"].lower())

    actions.sort(key=order)
    new_state = {"decks": list(entries.values()), "copies": new_copies, "basics": new_basics}
    return Plan(new_state, actions, missing)


def switch(
    state: State,
    old: str | None,
    new: Deck | None,
    cards: dict[str, Card],
    ready: dict[str, dict[str, int]],
) -> Switch:
    """Take `old` apart and build `new`. `ready` is what each ready deck physically holds."""
    stack = {b["oracle_id"]: b for b in state["basics"]}
    names = {c["oracle_id"]: c["name"] for c in [*state["copies"], *state["basics"]]}

    def reach(deck_id: str | None) -> dict[str, tuple[int, int]]:
        """Copies of each card a deck can use: (inked in Shared, its Solo ones)."""
        out: dict[str, tuple[int, int]] = {}
        for c in state["copies"]:
            ink, solo = out.get(c["oracle_id"], (0, 0))
            if c["place"] == "shared" and deck_id in c["marks"]:
                out[c["oracle_id"]] = (ink + 1, solo)
            elif c["place"] == "solo" and c["deck_id"] == deck_id:
                out[c["oracle_id"]] = (ink, solo + 1)
        return out

    old_held = ready.get(old, {}) if old else {}
    old_reach = reach(old)
    new_reach = reach(new.deck_id if new else None)
    wanted = new.cards if new else {}
    items: list[dict[str, Any]] = []
    held: dict[str, int] = {}
    missing: list[dict[str, Any]] = []

    def item(oracle_id: str, action: str, place: str, copies: int, **extra: Any) -> None:
        if copies <= 0:
            return
        deck_id = None
        if place == "solo":
            deck_id = old if action == "take_out" else new.deck_id if new else None
        card = cards.get(oracle_id)
        items.append({
            "key": f"{oracle_id}:{action}:{place}",
            "oracle_id": oracle_id,
            "name": card.name if card else names.get(oracle_id, oracle_id),
            "basic": oracle_id in stack or bool(card and card.basic),
            "action": action,
            "place": place,
            "deck_id": deck_id,
            "copies": copies,
            "ready_decks": [],
            **extra,
        })

    for oracle_id in {*old_held, *wanted}:
        basic = oracle_id in stack or (oracle_id in cards and cards[oracle_id].basic)
        if basic:
            mine = stack[oracle_id]["qty"] if oracle_id in stack else 0
            old_ink, new_ink = mine, mine
        else:
            old_ink = old_reach.get(oracle_id, (0, 0))[0]
            new_ink, new_solo = new_reach.get(oracle_id, (0, 0))
            mine = new_ink + new_solo
        need = min(wanted.get(oracle_id, 0), mine)
        if wanted.get(oracle_id, 0) > need and new:
            name = cards[oracle_id].name
            missing.append(_missing(oracle_id, name, wanted[oracle_id] - need, [new.deck_id]))
        have = old_held.get(oracle_id, 0)
        keep = min(have, need)
        out_ink = max(0, min(have - keep, old_ink - keep))
        others = [i for i, h in ready.items() if i != old and h.get(oracle_id)]
        taken = sum(ready[i][oracle_id] for i in others)
        add = need - keep
        blocked = max(0, min(add, taken + need - mine))
        add -= blocked
        add_ink = max(0, min(add, new_ink - keep))
        item(oracle_id, "keep", "shared" if basic or new_ink else "solo", keep)
        item(oracle_id, "take_out", "shared", out_ink)
        item(oracle_id, "take_out", "solo", have - keep - out_ink)
        item(oracle_id, "add", "shared", add_ink)
        item(oracle_id, "add", "solo", add - add_ink)
        item(oracle_id, "in_ready_deck", "shared", blocked, ready_decks=others)
        if keep + add:
            held[oracle_id] = keep + add

    rank = {"take_out": 0, "add": 1, "in_ready_deck": 2, "keep": 3}
    items.sort(key=lambda i: (rank[i["action"]], _PLACE_ORDER[i["place"]], i["name"].lower()))
    return Switch(items, held, sorted(missing, key=lambda m: m["name"].lower()))
