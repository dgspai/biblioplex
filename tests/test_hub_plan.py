"""Hub marks, the draft comparison and Switch: pure functions, no database."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import replace
from typing import Any

from biblioplex.hub import marks
from biblioplex.hub.plan import EMPTY_STATE, Card, Deck, placed, plan, switch, upgrade

RED = {"name": "red", "hex": "#ff0000"}
CARDS = {
    "bolt": Card("Lightning Bolt"),
    "sol": Card("Sol Ring"),
    "rift": Card("Cyclonic Rift"),
    "tivit": Card("Tivit"),
    "pako": Card("Pako"),
    "haldan": Card("Haldan"),
    "island": Card("Island"),
}
PLENTY = dict.fromkeys(CARDS, 99)


def deck(deck_id: str, cards: dict[str, int], commanders: tuple[str, ...] = ()) -> Deck:
    spot = "ABCDEFGH".index(deck_id) + 1
    return Deck(deck_id, f"Deck {deck_id}", 1, spot, "|", RED, cards, commanders)


def run(
    state: dict[str, Any], *decks: Deck, owned: dict[str, int] | None = None,
    finished: set[str] | None = None,
) -> Any:
    return plan(state, list(decks), CARDS, PLENTY if owned is None else owned, finished)


def moves(result: Any) -> list[tuple[Any, ...]]:
    """(card, copies, from, to, marks drawn, new sleeve), alike copies counted together."""
    def place(p: dict[str, Any]) -> str:
        return f"solo:{p['deck_id']}" if p["place"] == "solo" else p["place"]

    alike = Counter(
        (a["oracle_id"], place(a["from"]), place(a["to"]),
         "".join(m["deck_id"] for m in a["marks"]), a["new_sleeve"])
        for a in result.actions
    )
    return [(card, n, *rest) for (card, *rest), n in alike.items()]


def copies(state: dict[str, Any], oracle_id: str) -> list[tuple[Any, ...]]:
    return [
        (c["copy"], c["place"], c["deck_id"], "".join(c["marks"]))
        for c in state["copies"]
        if c["oracle_id"] == oracle_id
    ]


def test_stencil_order_matches_the_printed_frame() -> None:
    assert len(marks.RING) == 56 and len(set(marks.RING)) == 32
    assert (marks.RING[8], marks.RING[23], marks.RING[39]) == ("WUB", "C", "URG")


def test_suggestion_takes_unused_spots_then_second_strokes_then_neighbours() -> None:
    assert marks.suggest("WUB", set()) == (9, "|")
    assert marks.suggest("WUB", {(9, "|")}) == (10, "|")
    assert marks.suggest("WUB", {(9, "—")}) == (10, "|")
    assert marks.suggest("WUB", {(9, "|"), (10, "|")}) == (9, "—")
    assert marks.suggest("WUB", {(9, "|"), (9, "—"), (10, "|")}) == (10, "—")
    full = {(spot, s) for spot in (9, 10) for s in marks.STROKES}
    assert marks.suggest("WUB", full) == (8, "|")
    assert marks.suggest("C", {(s, t) for s in range(1, 57) for t in marks.STROKES}) is None


def test_identity_is_wubrg_ordered_and_colourless_is_c() -> None:
    assert marks.identity(["G", "W"]) == "WG"
    assert marks.identity([]) == "C"


def test_first_deck_goes_solo_with_its_mark() -> None:
    out = run(EMPTY_STATE, deck("A", {"sol": 1}))
    assert moves(out) == [("sol", 1, "collection", "solo:A", "A", False)]
    assert copies(out.state, "sol") == [(1, "solo", "A", "A")]


def test_solo_card_used_twice_gets_the_second_mark_and_moves_to_shared() -> None:
    a = deck("A", {"sol": 1})
    first = run(EMPTY_STATE, a)
    out = run(first.state, a, deck("B", {"sol": 1}))
    assert moves(out) == [("sol", 1, "solo:A", "shared", "B", False)]
    assert copies(out.state, "sol") == [(1, "shared", None, "AB")]


def test_solo_cards_saved_without_ink_are_to_do_once() -> None:
    a = deck("A", {"sol": 1})
    state = run(EMPTY_STATE, a).state
    state["copies"][0]["marks"] = []  # as saved before Solo cards were marked
    out = run(state, a)
    assert moves(out) == [("sol", 1, "solo:A", "solo:A", "A", False)]
    assert run(out.state, a).actions == []


def test_solo_card_its_deck_drops_goes_back_as_it_is() -> None:
    state = run(EMPTY_STATE, deck("A", {"sol": 1})).state
    gone = run(state, deck("A", {}))
    assert moves(gone) == [("sol", 1, "solo:A", "collection", "", False)]
    moved = run(state, deck("A", {}), deck("B", {"sol": 1}))
    assert moves(moved) == [("sol", 1, "solo:A", "solo:B", "B", True)]


def test_former_commander_with_one_mark_goes_back_to_solo() -> None:
    state = run(EMPTY_STATE, deck("A", {"tivit": 1}, ("tivit",))).state
    assert moves(run(state, deck("A", {"tivit": 1}))) == [("tivit", 1, "shared", "solo:A", "", False)]


def test_card_already_shared_only_gets_the_new_mark() -> None:
    a, b, c = (deck(i, {"sol": 1}) for i in "ABC")
    out = run(run(EMPTY_STATE, a, b).state, a, b, c)
    assert moves(out) == [("sol", 1, "shared", "shared", "C", False)]


def test_unchanged_decks_give_an_empty_list() -> None:
    decks = (deck("A", {"sol": 1, "island": 3, "tivit": 1}, ("tivit",)), deck("B", {"sol": 2}))
    state = run(EMPTY_STATE, *decks).state
    again = run(state, *decks)
    assert again.actions == [] and again.state == state


def test_card_with_old_ink_goes_to_shared_and_gets_the_new_mark() -> None:
    a, b = deck("A", {"sol": 1}), deck("B", {"sol": 1})
    retired = run(run(EMPTY_STATE, a, b).state)
    assert not any(a["marks"] for a in retired.actions)  # retiring draws nothing
    out = run(retired.state, deck("C", {"sol": 1}))
    assert moves(out) == [("sol", 1, "collection", "shared", "C", False)]
    assert copies(out.state, "sol") == [(1, "shared", None, "ABC")]


def test_commander_is_inked_and_shared_alone() -> None:
    out = run(EMPTY_STATE, deck("A", {"tivit": 1}, ("tivit",)))
    assert moves(out) == [("tivit", 1, "collection", "shared", "A", False)]


def test_two_commanders_both_get_the_mark() -> None:
    out = run(EMPTY_STATE, deck("A", {"pako": 1, "haldan": 1}, ("pako", "haldan")))
    assert moves(out) == [
        ("haldan", 1, "collection", "shared", "A", False),
        ("pako", 1, "collection", "shared", "A", False),
    ]


def test_lightning_bolt_table() -> None:
    out = run(
        EMPTY_STATE, deck("A", {"bolt": 4}), deck("B", {"bolt": 2}), deck("C", {"bolt": 1})
    )
    assert copies(out.state, "bolt") == [
        (1, "shared", None, "ABC"), (2, "shared", None, "AB"),
        (3, "solo", "A", "A"), (4, "solo", "A", "A"),
    ]
    assert moves(out) == [
        ("bolt", 1, "collection", "shared", "ABC", False),
        ("bolt", 1, "collection", "shared", "AB", False),
        ("bolt", 2, "collection", "solo:A", "A", False),
    ]
    assert {a["of"] for a in out.actions} == {4}


def test_two_to_four_to_two_copies_across_retire_and_readd() -> None:
    other = deck("B", {"bolt": 2})
    two = run(EMPTY_STATE, deck("A", {"bolt": 2}), other)
    without = run(two.state, other)
    four = run(without.state, deck("A", {"bolt": 4}), other)
    assert moves(four) == [("bolt", 2, "collection", "solo:A", "A", False)]
    gone = run(four.state, other)
    assert moves(gone) == [("bolt", 2, "solo:A", "collection", "", False)]
    back = run(gone.state, deck("A", {"bolt": 2}), other)
    assert moves(back) == []  # the two others wait in the collection with their ink


def test_retire_keeps_ink_and_readding_draws_nothing() -> None:
    a, b = deck("A", {"sol": 1, "rift": 1}), deck("B", {"sol": 1})
    state = run(EMPTY_STATE, a, b).state
    retired = run(state, b)
    assert moves(retired) == [("rift", 1, "solo:A", "collection", "", False)]
    assert copies(retired.state, "sol") == [(1, "shared", None, "AB")]
    assert [(d["deck_id"], d["retired"], d["spot"]) for d in retired.state["decks"]] == [
        ("A", True, 1), ("B", False, 2),
    ]
    back = run(retired.state, a, b)
    assert moves(back) == [("rift", 1, "collection", "solo:A", "", False)]
    assert not any(d["retired"] for d in back.state["decks"])


def test_readd_with_changed_list_needs_a_new_sleeve_without_retired_marks() -> None:
    a, b, c, d = (deck(i, {"sol": 1}) for i in "ABCD")
    state = run(run(EMPTY_STATE, a, b, c, d).state, b, c).state  # D and A retired
    out = run(state, deck("A", {"rift": 1}), b, c)
    assert ("sol", 1, "shared", "shared", "BC", True) in moves(out)
    assert copies(out.state, "sol") == [(1, "shared", None, "BC")]


def test_new_sleeve_for_the_one_other_deck_but_not_for_the_collection() -> None:
    a, b = deck("A", {"sol": 1}), deck("B", {"sol": 1})
    both = run(EMPTY_STATE, a, b).state
    one_left = run(run(both, b).state, deck("A", {}), b)
    assert moves(one_left) == [("sol", 1, "shared", "solo:B", "B", True)]
    none_left = run(run(both, a).state, deck("A", {}))
    assert moves(none_left) == [("sol", 1, "shared", "collection", "", False)]


def test_new_sleeve_keeps_the_mark_of_a_commander() -> None:
    a = deck("A", {"tivit": 1})
    b = deck("B", {"tivit": 1}, ("tivit",))
    state = run(run(EMPTY_STATE, a, b).state, b).state
    out = run(state, deck("A", {}), b)
    assert moves(out) == [("tivit", 1, "shared", "shared", "B", True)]


def test_cards_no_deck_uses_leave_shared_with_their_ink() -> None:
    a, b = deck("A", {"sol": 1, "tivit": 1}, ("tivit",)), deck("B", {"sol": 1})
    both = run(EMPTY_STATE, a, b).state
    assert moves(run(both, b)) == [("tivit", 1, "shared", "collection", "", False)]
    out = run(both)
    assert moves(out) == [
        ("sol", 1, "shared", "collection", "", False),
        ("tivit", 1, "shared", "collection", "", False),
    ]
    assert copies(out.state, "sol") == [(1, "collection", None, "AB")]
    assert run(out.state).actions == []


def heir(cards: dict[str, int]) -> Deck:
    """Deck C with the mark of deck A."""
    return replace(deck("C", cards), spot=1)


def test_a_reused_mark_needs_a_sleeve_only_where_it_would_be_wrong() -> None:
    a, b = deck("A", {"sol": 1, "bolt": 1, "rift": 1, "island": 1}), deck("B", {"sol": 1, "bolt": 1})
    state = run(run(EMPTY_STATE, a, b).state, b).state
    out = run(state, b, heir({"bolt": 1, "rift": 1}))
    assert moves(out) == [
        ("rift", 1, "collection", "solo:C", "", False),
        ("sol", 1, "shared", "solo:B", "B", True),
    ]
    assert [(d["deck_id"], d["retired"]) for d in out.state["decks"]] == [("B", False), ("C", False)]
    assert copies(out.state, "bolt") == [(1, "shared", None, "CB")]
    assert run(out.state, b, heir({"bolt": 1, "rift": 1})).actions == []
    # Island waits in the collection, and gets its sleeve when a deck brings it back.
    back = run(out.state, replace(b, cards={"sol": 1, "bolt": 1, "island": 1}),
               heir({"bolt": 1, "rift": 1}))
    assert moves(back) == [("island", 1, "collection", "solo:B", "B", True)]


def test_a_reused_mark_leaves_cards_that_go_back_to_the_collection() -> None:
    a, b = deck("A", {"sol": 1}), deck("B", {"sol": 1})
    state = run(run(EMPTY_STATE, a, b).state, b).state
    out = run(state, heir({"rift": 1}))
    assert ("sol", 1, "shared", "collection", "", False) in moves(out)


def test_missing_is_not_saved_and_becomes_work_once_owned() -> None:
    a, b = deck("A", {"sol": 1, "bolt": 3}), deck("B", {"sol": 1})
    short = run(EMPTY_STATE, a, b, owned={"bolt": 1})
    assert [(m["oracle_id"], m["copy"], m["deck_ids"]) for m in short.missing] == [
        ("bolt", 2, ["A"]), ("bolt", 3, ["A"]), ("sol", 1, ["A", "B"]),
    ]
    assert copies(short.state, "sol") == [] and len(copies(short.state, "bolt")) == 1
    still = run(short.state, a, b, owned={"bolt": 1})
    assert still.actions == [] and still.missing == short.missing
    bought = run(short.state, a, b, owned={"bolt": 3, "sol": 1})
    assert moves(bought) == [
        ("sol", 1, "collection", "shared", "AB", False),
        ("bolt", 2, "collection", "solo:A", "A", False),
    ]
    assert bought.missing == []


def test_basics_are_marked_like_any_card() -> None:
    a, b = deck("A", {"island": 5}), deck("B", {"island": 2})
    out = run(EMPTY_STATE, a, b)
    assert moves(out) == [
        ("island", 2, "collection", "shared", "AB", False),
        ("island", 3, "collection", "solo:A", "A", False),
    ]
    short = run(EMPTY_STATE, a, owned={"island": 1})
    assert len(copies(short.state, "island")) == 1 and len(short.missing) == 4


def test_a_pool_saved_with_unmarked_basics_gets_them_to_do() -> None:
    a, b = deck("A", {"sol": 1, "island": 3}), deck("B", {"sol": 1, "island": 1})
    saved = run(EMPTY_STATE, a, b).state
    saved["copies"] = [c for c in saved["copies"] if c["oracle_id"] != "island"]
    saved["basics"] = [{"oracle_id": "island", "name": "Island", "qty": 4}]
    state = upgrade(saved)
    assert "basics" not in state and upgrade(state) == state
    # Until they are marked, any deck can still be built with them.
    built = switch(state, None, a, CARDS, {})
    assert built.held["island"] == [1, 2, 3] and built.missing == []
    out = run(state, a, b)
    assert moves(out) == [
        ("island", 1, "shared", "collection", "", False),
        ("island", 1, "shared", "shared", "AB", False),
        ("island", 2, "shared", "solo:A", "A", False),
    ]
    assert run(out.state, a, b).actions == []


def test_several_decks_in_one_draft_handle_each_card_once() -> None:
    a = deck("A", {"sol": 1})
    state = run(EMPTY_STATE, a).state
    out = run(state, a, deck("B", {"sol": 1}), deck("C", {"sol": 1}))
    assert moves(out) == [("sol", 1, "solo:A", "shared", "BC", False)]


def test_keys_are_stable_and_unique_and_order_groups_by_place() -> None:
    a, b = deck("A", {"sol": 1}), deck("B", {"rift": 1})
    state = run(EMPTY_STATE, a, b).state
    wanted = (a, b, deck("C", {"sol": 1, "rift": 1, "bolt": 1}))
    out = run(state, *wanted)
    assert [x["key"] for x in out.actions] == [x["key"] for x in run(state, *wanted).actions]
    assert len({x["key"] for x in out.actions}) == 3
    assert [(x["from"]["place"], x["from"]["deck_id"]) for x in out.actions] == [
        ("collection", None), ("solo", "A"), ("solo", "B"),
    ]


def _built(*decks: Deck) -> dict[str, Any]:
    return run(EMPTY_STATE, *decks).state


def _items(result: Any) -> set[tuple[Any, ...]]:
    alike = Counter((i["oracle_id"], i["action"], i["place"]) for i in result.items)
    return {(*key, n) for key, n in alike.items()}


A = deck("A", {"sol": 1, "rift": 1, "bolt": 1, "island": 5})
B = deck("B", {"sol": 1, "bolt": 1, "tivit": 1, "island": 3}, ("tivit",))
C = deck("C", {"sol": 1, "island": 4})


def test_switch_between_two_decks() -> None:
    state = _built(A, B)
    held = switch(state, None, A, CARDS, {}).held
    out = switch(state, "A", B, CARDS, {"A": held})
    assert _items(out) == {
        ("sol", "keep", "shared", 1), ("bolt", "keep", "shared", 1),
        ("island", "keep", "shared", 3), ("island", "take_out", "solo", 2),
        ("rift", "take_out", "solo", 1), ("tivit", "add", "shared", 1),
    }
    assert out.held == {"sol": [1], "bolt": [1], "tivit": [1], "island": [1, 2, 3]}


def test_switch_build_only_and_take_apart_only() -> None:
    state = _built(A, B)
    build = switch(state, None, A, CARDS, {})
    assert _items(build) == {
        ("sol", "add", "shared", 1), ("bolt", "add", "shared", 1),
        ("rift", "add", "solo", 1), ("island", "add", "shared", 3), ("island", "add", "solo", 2),
    }
    apart = switch(state, "A", None, CARDS, {"A": build.held})
    assert _items(apart) == {
        ("sol", "take_out", "shared", 1), ("bolt", "take_out", "shared", 1),
        ("rift", "take_out", "solo", 1),
        ("island", "take_out", "shared", 3), ("island", "take_out", "solo", 2),
    }
    assert apart.held == {}


def test_switch_leaves_cards_in_another_ready_deck() -> None:
    state = _built(A, B, C)
    ready = {"A": switch(state, None, A, CARDS, {}).held}
    out = switch(state, None, C, CARDS, ready)
    blocked = [i for i in out.items if i["action"] == "in_ready_deck"]
    assert Counter(i["oracle_id"] for i in blocked) == {"sol": 1, "island": 4}
    assert all(i["ready_decks"] == ["A"] for i in blocked)
    assert out.held == {}


def test_every_copy_is_its_own_row_with_its_own_marks() -> None:
    tivit, urza = deck("A", {"island": 3}), deck("B", {"island": 5})
    out = run(EMPTY_STATE, tivit, urza)
    assert [("".join(a["result"]), a["copy"], a["of"]) for a in out.actions] == [
        ("AB", 1, 5), ("AB", 2, 5), ("AB", 3, 5), ("B", 4, 5), ("B", 5, 5),
    ]
    assert len({a["key"] for a in out.actions}) == 5


def test_switch_names_the_copies_by_their_marks() -> None:
    tivit, urza = deck("A", {"island": 3}), deck("B", {"island": 5})
    state = _built(tivit, urza)
    out = switch(state, "B", tivit, CARDS, {"B": {"island": 5}})
    assert [(i["action"], i["copy"], "".join(i["marks"])) for i in out.items] == [
        ("take_out", 4, "B"), ("take_out", 5, "B"),
        ("keep", 1, "AB"), ("keep", 2, "AB"), ("keep", 3, "AB"),
    ]


def test_a_ready_deck_holds_the_copies_with_its_mark() -> None:
    state = _built(deck("A", {"island": 3}), deck("B", {"island": 5}))
    held = placed(state, {"B": {"island": 2}, "A": {"island": 3}})
    assert held == {
        ("island", 1): "A", ("island", 2): "A", ("island", 3): "A",
        ("island", 4): "B", ("island", 5): "B",
    }


def test_retired_ink_is_remembered_in_the_collection() -> None:
    a, b = deck("A", {"rift": 1, "bolt": 1}), deck("B", {"rift": 1})
    gone = run(run(EMPTY_STATE, a).state).state
    assert copies(gone, "rift") == [(1, "collection", None, "A")]
    assert run(gone).actions == []
    # Another deck takes the inked card: both marks, so Shared.
    assert moves(run(gone, b)) == [("rift", 1, "collection", "shared", "B", False)]
    # A comes back without it: the card needs a new sleeve only once a deck uses it.
    back = run(gone, deck("A", {"bolt": 1}))
    assert moves(back) == [("bolt", 1, "collection", "solo:A", "", False)]
    assert moves(run(back.state, deck("A", {"bolt": 1}), b)) == [
        ("rift", 1, "collection", "solo:B", "B", True),
    ]


def test_remembered_ink_goes_when_the_card_is_sold() -> None:
    a = deck("A", {"rift": 1})
    gone = run(run(EMPTY_STATE, a).state).state
    out = run(gone, a, owned={"rift": 0})
    assert out.actions == [] and [m["oracle_id"] for m in out.missing] == ["rift"]


def test_a_sold_card_is_missing_and_nothing_else_moves() -> None:
    a, b = deck("A", {"sol": 1, "island": 3}), deck("B", {"sol": 1, "island": 2})
    state = run(EMPTY_STATE, a, b).state
    out = run(state, a, b, owned={"sol": 0, "island": 2})
    assert out.actions == [] and copies(out.state, "sol") == []
    assert [(m["oracle_id"], m["copy"], m["deck_ids"]) for m in out.missing] == [
        ("island", 3, ["A"]), ("sol", 1, ["A", "B"]),  # the copy fewest decks need goes first
    ]


def test_an_action_names_the_marks_a_new_sleeve_drops() -> None:
    a, b = deck("A", {"sol": 1}), deck("B", {"sol": 1})
    [action] = run(run(EMPTY_STATE, a, b).state, deck("A", {}), b).actions
    assert action["new_sleeve"] and action["dropped"] == ["A"]


def test_cards_in_the_collection_cannot_be_built_with() -> None:
    a = deck("A", {"rift": 1})
    gone = run(run(EMPTY_STATE, a).state).state
    out = switch(gone, None, a, CARDS, {})
    assert out.held == {} and [m["oracle_id"] for m in out.missing] == ["rift"]


def test_saving_part_of_a_list_leaves_exactly_the_rest() -> None:
    a, b = deck("A", {"sol": 1, "rift": 1}), deck("B", {"sol": 1})
    full = run(EMPTY_STATE, a, b)
    sol = next(x["key"] for x in full.actions if x["oracle_id"] == "sol")
    part = run(EMPTY_STATE, a, b, finished={sol})
    assert copies(part.state, "sol") == [(1, "shared", None, "AB")]
    assert copies(part.state, "rift") == []
    rest = run(part.state, a, b)
    assert [x["oracle_id"] for x in rest.actions] == ["rift"]
    assert rest.state == full.state


def test_any_order_of_partial_saves_ends_in_the_same_pool() -> None:
    rng = random.Random(7)

    def random_deck(deck_id: str) -> Deck:
        cards = {c: rng.randint(1, 4) for c in CARDS if rng.random() < 0.6}
        return deck(deck_id, cards, tuple(c for c in ("tivit",) if c in cards))

    def shape(state: dict[str, Any]) -> Counter[tuple[Any, ...]]:
        return Counter(
            (c["oracle_id"], c["place"], c["deck_id"], tuple(sorted(c["marks"])))
            for c in state["copies"]
        )

    for _ in range(300):
        state = EMPTY_STATE
        for _ in range(4):
            wanted = [random_deck(i) for i in "ABCD" if rng.random() < 0.7]
            if any(d["deck_id"] == "E" for d in state["decks"]):
                break
            if wanted and rng.random() < 0.4:  # another mark, with or without new sleeves
                in_use = {d["spot"] for d in state["decks"] if not d["retired"]}
                spot = rng.choice(sorted({20, 21, 22, 23, 24} - in_use))
                wanted[0] = replace(wanted[0], spot=spot, new_sleeves=rng.random() < 0.5)
            used = {d.spot for d in wanted}
            old = [d["spot"] for d in state["decks"] if d["retired"] and d["spot"] not in used]
            if old:  # a new deck with a retired mark
                wanted.append(replace(random_deck("E"), spot=old[0]))
            full = run(state, *wanted)
            for _ in range(200):
                todo = run(state, *wanted).actions
                if not todo:
                    break
                picked = {a["key"] for a in todo if rng.random() < 0.5}
                state = run(state, *wanted, finished=picked).state
                assert len(run(state, *wanted).actions) == len(todo) - len(picked)
                numbers = Counter((c["oracle_id"], c["copy"]) for c in state["copies"])
                assert not numbers or max(numbers.values()) == 1
            assert shape(state) == shape(full.state)


def test_a_ready_deck_is_completed_with_what_is_free_now() -> None:
    state = _built(A, B)
    everything = switch(state, None, A, CARDS, {}).held
    partly = {k: v for k, v in everything.items() if k != "sol"}
    out = switch(state, "A", A, CARDS, {"A": partly})
    assert [i["oracle_id"] for i in out.items if i["action"] == "add"] == ["sol"]
    assert not [i for i in out.items if i["action"] == "take_out"]
    assert out.held == everything


def test_a_changed_mark_is_drawn_beside_the_old_one() -> None:
    a, b = deck("A", {"sol": 1, "rift": 1}), deck("B", {"sol": 1})
    state = run(EMPTY_STATE, a, b).state
    out = run(state, replace(a, spot=9), b)
    assert moves(out) == [
        ("sol", 1, "shared", "shared", "A", False), ("rift", 1, "solo:A", "solo:A", "A", False),
    ]
    old = next(d for d in out.state["decks"] if d.get("mark_of"))
    assert (old["mark_of"], old["spot"], old["retired"]) == ("A", 1, True)
    assert run(out.state, replace(a, spot=9), b).actions == []
    # Changing back finds the old ink again: nothing to draw or move.
    assert run(out.state, a, b).actions == []


def test_a_changed_mark_with_new_sleeves_leaves_no_old_ink() -> None:
    a, b = deck("A", {"sol": 1, "rift": 1}), deck("B", {"sol": 1})
    state = run(EMPTY_STATE, a, b).state
    new = replace(a, spot=9, new_sleeves=True)
    out = run(state, new, b)
    assert moves(out) == [
        ("sol", 1, "shared", "shared", "AB", True), ("rift", 1, "solo:A", "solo:A", "A", True),
    ]
    assert not any(d.get("mark_of") for d in out.state["decks"])
    # The choice holds for the cards left after a partial Done.
    first = {out.actions[0]["key"]}
    part = run(state, new, b, finished=first).state
    assert [(x["oracle_id"], x["new_sleeve"]) for x in run(part, new, b).actions] == [
        (out.actions[1]["oracle_id"], True)
    ]


def test_another_colour_of_the_same_stroke_needs_new_sleeves() -> None:
    a = deck("A", {"rift": 1})
    blue = replace(a, colour={"name": "blue", "hex": "#0000ff"})
    assert moves(run(run(EMPTY_STATE, a).state, blue)) == [
        ("rift", 1, "solo:A", "solo:A", "A", True)
    ]


def test_a_changed_mark_without_ink_costs_nothing() -> None:
    a = deck("A", {"rift": 1})
    state = run(EMPTY_STATE, a, finished=set()).state
    out = run(state, replace(a, spot=9))
    assert moves(out) == [("rift", 1, "collection", "solo:A", "A", False)]
    assert len(out.state["decks"]) == 1


def test_a_ready_deck_keeps_its_cards_while_its_mark_changes() -> None:
    a, b = deck("A", {"sol": 1, "rift": 1}), deck("B", {"sol": 1})
    state = run(EMPTY_STATE, a, b).state
    new = replace(a, spot=9)
    part = run(state, new, b, finished=set()).state
    assert placed(part, {"A": {"sol": 1, "rift": 1}}) == {("sol", 1): "A", ("rift", 1): "A"}
    assert switch(part, None, new, CARDS, {}).held == {"sol": [1], "rift": [1]}


def test_a_ready_deck_knows_its_copies_after_the_other_one_is_taken_apart() -> None:
    a, b = deck("A", {"island": 2}), deck("B", {"island": 5})
    state = _built(a, b)
    ready = {"A": switch(state, None, a, CARDS, {}).held}
    ready["B"] = switch(state, None, b, CARDS, ready).held
    assert ready == {"A": {"island": [1, 2]}, "B": {"island": [3, 4, 5]}}
    del ready["A"]
    completed = switch(state, "B", b, CARDS, ready)
    assert [(i["action"], i["copy"]) for i in completed.items] == [
        ("add", 1), ("add", 2), ("keep", 3), ("keep", 4), ("keep", 5),
    ]
    # The deck to build next needs its own two, which are not in B.
    assert [i["action"] for i in switch(state, "B", a, CARDS, ready).items] == [
        "take_out", "take_out", "take_out", "add", "add",
    ]


def test_copies_keep_their_id_when_another_one_is_sold() -> None:
    a = deck("A", {"island": 3})
    state = _built(a)
    state["copies"][0]["marks"] = []  # the first to go
    left = run(state, a, owned={**PLENTY, "island": 2}, finished=set()).state
    assert [(c["copy"], c["id"]) for c in left["copies"]] == [(1, 2), (2, 3)]
    assert placed(left, {"A": {"island": [3]}}) == {("island", 3): "A"}


def test_copies_saved_without_an_id_get_one() -> None:
    old = {"decks": [], "copies": [{"oracle_id": "island", "name": "Island", "copy": n,
                                   "place": "shared", "deck_id": None, "marks": []} for n in (1, 2)]}
    assert [c["id"] for c in upgrade(old)["copies"]] == [1, 2]


def test_a_switch_numbers_only_the_copies_in_the_box() -> None:
    a = deck("A", {"island": 2})
    state = run(_built(deck("A", {"island": 5})), a).state  # three went back with their ink
    items = switch(state, None, a, CARDS, {}).items
    assert [(i["copy"], i["of"]) for i in items] == [(1, 2), (2, 2)]
