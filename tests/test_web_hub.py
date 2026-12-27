"""The Hub in the web UI: mark geometry, to-do grouping, the tick queue and the shell."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from biblioplex.hub import marks
from tests.web_assets import app_js

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "web" / "style.css").read_text()
HUB = (ROOT / "web" / "js" / "85-hub.js").read_text()
DECKS = (ROOT / "web" / "js" / "80-decks.js").read_text()
INDEX = (ROOT / "web" / "index.html").read_text()
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    start = HUB.index(f"function {name}(")
    return HUB[start : HUB.index("\n}\n", start) + 3]


def _node(tmp_path: Path, js: str) -> Any:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = tmp_path / "t.js"
    script.write_text(js)
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _linspace(a: float, b: float, n: int) -> list[float]:
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def _stencil_spots() -> list[tuple[float, float]]:
    """SPOTS of docs/sleeve-kit/generate.py, turned to SVG's y-down."""
    xs, ys = _linspace(62.1, 2.9, 11), _linspace(87.75, 2.25, 19)
    spots = [
        *[(x, ys[0]) for x in xs[5:0:-1]],
        *[(xs[0], y) for y in ys[:-1]],
        *[(x, ys[-1]) for x in xs[:-1]],
        *[(xs[-1], y) for y in ys[:0:-1]],
        *[(x, ys[0]) for x in xs[:5:-1]],
    ]
    return [(x, 90 - y) for x, y in spots]


def test_marks_sit_on_the_stencil_spots(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn("_hubSpotXY")
                + "console.log(JSON.stringify([...Array(56)].map((_, i) => _hubSpotXY(i + 1))));")
    want = _stencil_spots()
    assert len(got) == len(want) == len(marks.RING)
    for (x, y), (wx, wy) in zip(got, want, strict=True):
        assert x == pytest.approx(wx, abs=0.05) and y == pytest.approx(wy, abs=0.05)


def _action(name: str, src: tuple[str, str | None], dst: tuple[str, str | None]) -> dict[str, Any]:
    where = lambda w: {"place": w[0], "deck_id": w[1]}  # noqa: E731
    return {"key": name, "name": name, "from": where(src), "to": where(dst)}


def test_rows_are_grouped_by_from_and_to(tmp_path: Path) -> None:
    actions = [
        _action("a", ("collection", None), ("shared", None)),
        _action("b", ("collection", None), ("solo", "d1")),
        _action("c", ("collection", None), ("shared", None)),
        _action("d", ("shared", None), ("shared", None)),
    ]
    got = _node(tmp_path, _fn("_hubPlace") + _fn("_hubGroups")
                + f"console.log(JSON.stringify(_hubGroups({json.dumps(actions)}, {{ d1: 'Tivit' }})"
                ".map((g) => [g.title, g.actions.map((a) => a.key)])));")
    assert got == [
        ["Collection → Shared", ["a", "c"]],
        ["Collection → Solo · Tivit", ["b"]],
        ["Shared", ["d"]],
    ]


def test_copies_are_named_only_when_they_matter(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn("_hubCopies")
                + "console.log(JSON.stringify([[1, 1], [2, 4], [1, 4], [3, 3]]"
                ".map(([copies, of]) => _hubCopies({ copies, of }))));")
    assert got == ["", "2 of 4 copies", "1 of 4 copies", "3 copies"]


def _queue(tmp_path: Path, body: str) -> Any:
    return _node(tmp_path, _fn("_hubTickQueue") + """
const sent = [], reverted = [];
let fail = false, release = [];
const q = _hubTickQueue(
  (ticks) => new Promise((ok, no) => { sent.push(ticks); release.push(fail ? no : ok); }),
  (entries) => reverted.push(...entries),
);
const step = async () => { await new Promise(setImmediate); release.shift()?.(new Error("x")); };
(async () => {""" + body + """
  console.log(JSON.stringify({ sent, reverted }));
})();""")


def test_quick_ticks_are_sent_one_request_at_a_time_and_none_is_lost(tmp_path: Path) -> None:
    got = _queue(tmp_path, """
  q.set({ a: true }); q.set({ b: true }); q.set({ a: false }); q.set({ c: true });
  await step(); await step(); await q.idle();""")
    assert got == {"sent": [{"a": True}, {"b": True, "a": False, "c": True}], "reverted": []}


def test_a_failed_tick_reverts_to_what_the_server_has(tmp_path: Path) -> None:
    got = _queue(tmp_path, """
  q.load([["a", true]]);
  fail = true; q.set({ a: false, b: true }); await step(); await q.idle();""")
    assert got["reverted"] == [["a", True], ["b", False]]


def test_a_newer_tick_survives_an_older_failure(tmp_path: Path) -> None:
    got = _queue(tmp_path, """
  fail = true; q.set({ a: true }); fail = false; q.set({ a: false });
  await step(); await step(); await q.idle();""")
    assert got == {"sent": [{"a": True}, {"a": False}], "reverted": []}


def test_draft_changes_merge_with_what_is_there(tmp_path: Path) -> None:
    mark = {"spot": 9, "stroke": "|", "colour": {"name": "red", "hex": "#ff0000"}}
    draft = {"added": [{"deck_id": "a", "name": "A", **mark}], "retired": ["r", "s"]}
    got = _node(tmp_path, _fn("_hubDraftBody") + f"const d = {json.dumps(draft)};" + """
console.log(JSON.stringify([
  _hubDraftBody(d, { add: ["b", "r"] }),
  _hubDraftBody(d, { retire: ["a", "t"] }),
  _hubDraftBody(d, { remove: ["a", "s"] }),
  _hubDraftBody(d, { mark: { deck_id: "a", spot: 3 } }),
  _hubDraftBody(null, { add: ["b"] }),
]));""")
    a = {"deck_id": "a", **mark}
    assert got == [
        {"added": [a, {"deck_id": "b"}], "retired": ["s"]},  # "r" stays in the pool
        {"added": [], "retired": ["r", "s", "a", "t"]},
        {"added": [], "retired": ["r"]},
        {"added": [{**a, "spot": 3}], "retired": ["r", "s"]},
        {"added": [{"deck_id": "b"}], "retired": []},
    ]


def test_both_colour_lists_use_one_editor() -> None:
    assert HUB.count("function _hubColourEditor(") == 1
    assert '"default"' in HUB and '"pool"' in HUB and 'type="color"' in HUB
    assert 'id="hubDefaultColours"' in INDEX


def test_done_waits_for_ticks_and_handles_a_stale_list() -> None:
    body = _fn("_hubDone")
    assert body.index(".idle()") < body.index('"/hub/draft/done"')
    assert "409" in body and "base_version" in body
    assert "confirm(" in _fn("_hubDiscard")


def test_deck_screen_offers_the_pool_and_warns_before_retiring_a_mark() -> None:
    assert 'id="deckHubBtn"' in DECKS and "_hubDeckButton(" in DECKS
    assert "mark will be retired" in DECKS


def test_a_large_tick_batch_is_not_sent_keepalive(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn("_hubPatch") + """
const _deckApiSend = (path, method, body, extra) => extra.keepalive;
console.log(JSON.stringify([_hubPatch({ a: true }), _hubPatch({ ["k".repeat(70000)]: true })]));""")
    assert got == [True, False]


FACTS = {
    "s": {"colour": 0, "type_line": "Artifact", "cmc": 1, "marks": ["a", "b"]},
    "b": {"colour": 4, "type_line": "Instant", "cmc": 1, "marks": ["a"]},
    "w": {"colour": 1, "type_line": "Creature — Human", "cmc": 3, "marks": []},
    "l": {"colour": 0, "type_line": "Land", "cmc": 0, "marks": ["a", "b", "c"]},
}
CARDS = [{"oracle_id": o, "name": n} for o, n in (
    ("s", "Sol Ring"), ("b", "Brainstorm"), ("w", "Weathered Wayfarer"), ("l", "Ash Barrens"))]


def _sorting() -> str:
    types = BUILD[BUILD.index("function _typeBucket("):]
    return ('const _LAND_GROUPS = []; const _DECK_TYPE_ORDER = ["Creatures", "Instants", '
            '"Artifacts", "Lands", "Other"];' + types[: types.index("\n}\n") + 3]
            + _fn("_hubSorted"))


def test_every_sort_breaks_ties_by_name(tmp_path: Path) -> None:
    got = _node(tmp_path, _sorting() + f"const c = {json.dumps(CARDS)}, f = {json.dumps(FACTS)};"
                'console.log(JSON.stringify(["name","colour","type","cmc","marks"].map('
                "(s) => _hubSorted(c, s, f).map((x) => x.oracle_id).join(''))));")
    assert got == ["lbsw", "lswb", "wbsl", "lbsw", "wbsl"]


def test_a_to_do_row_sorts_by_the_marks_it_will_have(tmp_path: Path) -> None:
    rows = [{**CARDS[0], "result": []}, {**CARDS[1], "result": ["a", "b"]}]
    got = _node(tmp_path, _sorting() + f"const c = {json.dumps(rows)}, f = {json.dumps(FACTS)};"
                'console.log(JSON.stringify(["asc", "desc"].map((d) => '
                '_hubSorted(c, "marks", f, d).map((x) => x.oracle_id))));')
    assert got == [["s", "b"], ["b", "s"]]


def test_sorted_to_do_rows_keep_their_own_tick_box() -> None:
    assert "_hubSorted(g.indices" in _fn("_hubTodoHtml")


def test_a_row_preview_shows_that_rows_marks_and_which_are_new(tmp_path: Path) -> None:
    card = {"name": "Sol Ring", "place": "shared", "marks": ["a"], "draw": [], "copies": 2}
    action = {"from": {"place": "shared", "deck_id": None},
              "to": {"place": "shared", "deck_id": None}, "result": ["a", "b"],
              "marks": [{"deck_id": "b"}], "copies": 1, "of": 2}
    got = _node(tmp_path, _fn("_hubCardView") + f"const c = {json.dumps(card)};"
                f"console.log(JSON.stringify([_hubCardView(c, null), _hubCardView(c, "
                f"{json.dumps(action)})]));")
    assert got[0]["marks"] == ["a"] and got[0]["draw"] == []
    assert got[1]["marks"] == ["a", "b"] and got[1]["draw"] == ["b"] and got[1]["from"] is None


def test_the_card_drawing_has_every_mark_and_rings_the_new_ones(tmp_path: Path) -> None:
    deck = {"spot": 9, "stroke": "|", "colour": {"name": "red", "hex": "#ff0000"}}
    got = _node(tmp_path, _fn("_hubSpotXY") + _fn("_hubStencilPath") + _fn("_hubHex")
                + _fn("_hubNumbers") + _fn("_hubDrawing") + f"const d = {json.dumps(deck)};"
                'console.log(JSON.stringify(_hubDrawing([{ ...d, draw: false }, '
                '{ ...d, spot: 30, draw: true }], "")));')
    assert got.count('class="hub-ink"') == 2 and got.count('class="hub-ring') == 2
    assert "<image" not in got and 'viewBox="-' in got
    assert 'translate(62.1 16.5)' in got


def test_strokes_sharing_a_spot_keep_the_stencils_places(tmp_path: Path) -> None:
    """generate.py symbol(): the half circles are the sides of the cross, not on it."""
    paths = _node(tmp_path, _fn("_hubStencilPath")
                  + "console.log(JSON.stringify(['|', '—', '(', ')'].map(_hubStencilPath)));")
    assert paths == [
        "M0 -1.4V1.4", "M-2.05 0H2.05",
        "M-1.5 -1.4A2.05 2.05 0 0 0 -1.5 1.4", "M1.5 -1.4A2.05 2.05 0 0 1 1.5 1.4",
    ]
    assert "_hubStencilPath(" in _fn("_hubDrawing")


def test_both_views_number_every_spot_like_the_frame_and_stresses_the_used(
    tmp_path: Path,
) -> None:
    mark = {"spot": 9, "stroke": "|", "colour": {"hex": "#ff0000"}, "draw": False}
    outline, image = _node(tmp_path, "const escapeHtml = String;" + _fn("_hubSpotXY")
                           + _fn("_hubStencilPath") + _fn("_hubHex") + _fn("_hubNumbers")
                           + _fn("_hubDrawing") + f"const m = [{json.dumps(mark)}];"
                           "console.log(JSON.stringify([_hubDrawing(m, ''), _hubDrawing(m, 'x')]));")
    texts = re.findall(r'<text( class="used")? x="([-\d.]+)" y="([-\d.]+)">(\d+)</text>', outline)
    assert [int(t[3]) for t in texts] == list(range(1, 57))
    assert [t[3] for t in texts if t[0]] == ["9"]
    at = {int(t[3]): (float(t[1]), float(t[2])) for t in texts}
    assert at[1][1] < 0 and at[52][1] < 0 and at[24][1] > 90 and at[33][1] > 90
    assert at[6][0] > 65 and at[23][0] > 65 and at[34][0] < 0 and at[51][0] < 0
    assert re.findall(r"<text.*?</text>", image) == re.findall(r"<text.*?</text>", outline)
    assert outline.split(">")[0] == image.split(">")[0]


def test_full_neighbouring_spots_do_not_touch() -> None:
    scale = float(re.search(r'transform="scale\(([\d.]+)\)"', _fn("_hubDrawing")).group(1))
    halo = float(re.search(r"\.hub-face \.hub-halo \{[^}]*stroke-width: ([\d.]+)", CSS).group(1))
    assert scale * (2 * 2.05 + halo) < 5.92


def test_each_used_spot_is_enlarged_once_with_all_its_strokes(tmp_path: Path) -> None:
    marks = [
        {"deck_id": d, "name": d, "spot": spot, "stroke": s, "state": "marked", "draw": d == "c",
         "colour": {"name": "red", "hex": "#ff0000"}}
        for d, spot, s in (("a", 40, "|"), ("b", 9, "|"), ("c", 9, "("))
    ]
    got = _node(tmp_path, "const escapeHtml = String;" + _fn("_hubStencilPath") + _fn("_hubHex")
                + _fn("_hubZoom") + _fn("_hubMarkList")
                + f"console.log(JSON.stringify(_hubMarkList({json.dumps(marks)})));")
    assert got.count("<svg") == 2
    assert got.index(">9<") < got.index(">40<")
    assert got.split("</svg>")[0].count("hub-ink") == 2
    assert got.count("To draw") == 1 and got.count("data-hub-deck") == 3


def test_only_the_image_view_asks_for_a_card() -> None:
    assert HUB.count("/cards/named?exact=") == 1
    assert '_hubFace === "image"' in _fn("_hubPaintFace")


def test_deck_ids_are_not_taken_for_cards_by_the_hover_preview() -> None:
    assert "data-id=" not in HUB


def test_hub_is_its_own_section_with_two_menus() -> None:
    bar = re.search(r'class="segments" data-section="hub"(.*?)</div>', INDEX, re.S).group(1)
    assert re.findall(r'data-tab="(\w+)"[^>]*>(\w+)<', bar) == [("hub", "Pools"), ("hubcards", "Cards")]
    decks = re.search(r'class="segments" data-section="decks"(.*?)</div>', INDEX, re.S).group(1)
    assert "hub" not in decks
    # data-goto-tab on the sidebar item is what reopens the last used menu.
    assert re.search(r'class="nav-item" data-section="hub" data-goto-tab="hub"', INDEX)
    js = app_js()
    assert "hub: hubPaneEl" in js and "hubcards: hubCardsPaneEl" in js
    boot = js[js.index("function _bootFromUrl()"):]
    assert boot.index("_hubStateFromUrl(params") < boot.index("_setTab(tab)")
    sync = js[js.index("function _syncUrl()"):]
    assert "_hubUrlSuffix()" in sync[: sync.index("\n}")]


def test_cards_menu_uses_the_collection_layout() -> None:
    pane = INDEX[INDEX.index('id="hubCardsPane"'):]
    pane = pane[: pane.index("</section>\n\n")]
    for part in ('class="cards-filters inv-search"', 'data-filter-for="hubQ"', 'id="hubDeckSel"',
                 'id="hubSectionSel"', 'id="hubTodoBtn"', 'id="hubSort"', 'id="hubSortDir"',
                 'class="inv-summary"', 'class="cards-split hub-split"', "splitter", "detail-pane"):
        assert part in pane, part


def test_a_mark_chip_says_spot_stroke_and_pen_and_refuses_a_bad_colour(tmp_path: Path) -> None:
    deck = {"spot": 9, "stroke": "|", "colour": {"name": "red", "hex": '"><x'}}
    plain, named = _node(tmp_path, "const escapeHtml = String;" + _fn("_hubHex") + _fn("_hubChip")
                         + f"const d = {json.dumps(deck)};"
                         "console.log(JSON.stringify([_hubChip(d), _hubChip(d, true)]));")
    assert "9 |" in plain and "<x" not in plain
    assert 'visually-hidden"> red' in plain and "visually-hidden" not in named and "red" in named


HUB_DATA = {
    "decks": [
        {"deck_id": "t", "state": "marked"},
        {"deck_id": "k", "state": "marked"},
        {"deck_id": "old", "state": "retired"},
    ],
    "sections": {
        "shared": [{"oracle_id": "sol", "copies": [{"marks": ["t", "k", "old"]}, {"marks": ["k"]}]},
                   {"oracle_id": "isl", "copies": [{"marks": ["t", "k"]}, {"marks": ["t", "k"]}]}],
        "solo": [{"deck_id": "t", "cards": [{"oracle_id": "man", "copies": 1}]},
                 {"deck_id": "k", "cards": [{"oracle_id": "isl", "copies": 1}]}],
    },
    "missing": [{"oracle_id": "gone", "copies": 1, "deck_ids": ["t"]}],
    "unused": [{"oracle_id": "ink", "copies": 1}],
    "cards": {
        "sol": {"name": "Sol Ring", "place": "shared", "deck_id": None, "marks": ["t", "k", "old"], "draw": []},
        "man": {"name": "Academy Manufactor", "place": "solo", "deck_id": "t", "marks": [], "draw": []},
        "isl": {"name": "Island", "place": "shared", "deck_id": None, "marks": [], "draw": []},
        "gone": {"name": "Mana Drain", "place": "missing", "deck_id": None, "marks": [], "draw": []},
        "ink": {"name": "Opt", "place": "shared", "deck_id": None, "marks": ["old"], "draw": []},
        "new": {"name": "Ponder", "place": "solo", "deck_id": "p", "marks": ["p"], "draw": ["p"],
                "from": {"place": "collection", "deck_id": None},
                "slots": [{"place": "shared", "deck_id": None, "marks": ["p", "q"]},
                          {"place": "solo", "deck_id": "p", "marks": ["p"]}]},
    },
}  # fmt: skip


def _rows(tmp_path: Path, *filters: dict[str, Any]) -> list[list[list[Any]]]:
    return _node(tmp_path, _fn("_hubEntries") + _fn("_hubFiltered")
                 + f"const d = {json.dumps(HUB_DATA)}, e = _hubEntries(d);"
                 f"console.log(JSON.stringify({json.dumps(filters)}.map((f) => _hubFiltered(d.cards, e, "
                 "{ ...f, match: f.ids && new Set(f.ids) }).map((r) => [r.oracle_id, r.n]))));")


def test_deck_and_section_filters_combine_and_count_only_that_decks_copies(tmp_path: Path) -> None:
    got = _rows(tmp_path, {"deck": "t"}, {"deck": "t", "section": "shared"},
                {"deck": "k"}, {"section": "solo"}, {"deck": "p"},
                {"section": "missing"}, {"section": "unused"})
    assert got == [
        [["sol", 1], ["man", 1], ["isl", 2], ["gone", 1]],
        [["sol", 1], ["isl", 2]],
        [["sol", 2], ["isl", 3]],
        [["man", 1], ["isl", 1], ["new", 1]],
        [["new", 2]],
        [["gone", 1]],
        [["ink", 1]],
    ]


def test_no_filter_lists_every_card_with_all_its_copies(tmp_path: Path) -> None:
    [got] = _rows(tmp_path, {})
    assert dict(map(tuple, got)) == {"sol": 2, "man": 1, "isl": 3, "gone": 1, "ink": 1, "new": 2}


def test_text_filters_by_name_and_syntax_by_the_servers_matches(tmp_path: Path) -> None:
    got = _rows(tmp_path, {"q": " MANU "}, {"q": "t:artifact", "ids": ["sol"]})
    assert [[r[0] for r in g] for g in got] == [["man"], ["sol"]]


def test_a_to_do_row_is_filtered_by_either_end_of_its_move(tmp_path: Path) -> None:
    def act(oid: str, src: str, dst: str, deck: str | None = None, result: Any = ()) -> Any:
        return {"oracle_id": oid, "name": oid, "from": {"place": src, "deck_id": deck},
                "to": {"place": dst, "deck_id": None}, "result": list(result), "marks": []}

    actions = [act("man", "solo", "shared", "t", ["t", "k"]), act("sol", "shared", "shared", None, ["k"]),
               act("isl", "collection", "shared", None, ["t"])]
    got = _node(tmp_path, _fn("_hubActionShown")
                + f"const a = {json.dumps(actions)};"
                "console.log(JSON.stringify([{ deck: 't' }, { section: 'solo' }, { section: 'shared' }, "
                "{ q: 'SO' }].map((f) => a.filter((x) => _hubActionShown(x, f))"
                ".map((x) => x.oracle_id))));")
    assert got == [["man", "isl"], ["man"], ["man", "sol", "isl"], ["sol"]]


def test_a_tick_row_keeps_the_name_button_out_of_its_label(tmp_path: Path) -> None:
    action = {"oracle_id": "s", "name": "Sol Ring", "copies": 1, "of": 1, "new_sleeve": False,
              "ready_decks": [], "marks": []}
    got = _node(tmp_path, "const escapeHtml = String; const _hubChip = () => '';"
                + _fn("_hubCopies") + _fn("_hubName") + _fn("_hubActionRow")
                + f"console.log(JSON.stringify(_hubActionRow({json.dumps(action)}, 7, {{}})));")
    labels = re.findall(r"<label.*?</label>", got, re.S)
    assert labels and not any("<button" in label for label in labels)
    assert 'data-card="s"' in got and 'data-action="7"' in got and 'data-i="7"' in got


def test_done_lives_in_the_cards_bar_and_only_for_the_to_do_list() -> None:
    assert INDEX.count('data-hub="done"') == 1 and INDEX.count('data-hub="discard"') == 1
    assert "hubTodoActions" in _fn("_hubRenderCards")


def test_a_solo_card_shows_its_decks_tag_filled_once_marked(tmp_path: Path) -> None:
    decks = {"t": {"spot": 9, "stroke": "|", "colour": {"name": "red", "hex": "#ff0000"}}}
    base = {"oracle_id": "x", "name": "X", "n": 1, "commander_of": [], "draw": [], "ready_decks": []}
    cards = [{**base, "place": "solo", "deck_id": "t", "marks": []},
             {**base, "place": "solo", "deck_id": "t", "marks": ["t"]}]
    solo, marked = _node(tmp_path, "const escapeHtml = String; const _hubPick = null, hubSortEl = 0, "
                         "hubSortDirEl = 0; const _listSortInfo = () => '';"
                         + "".join(map(_fn, ("_hubHex", "_hubChip", "_hubPlace", "_hubPlaceText",
                                             "_hubMeta", "_hubCardChips", "_hubCardRow")))
                         + f"console.log(JSON.stringify({json.dumps(cards)}.map((c) => "
                         f"_hubCardRow(c, {{ t: 'Tivit' }}, {json.dumps(decks)}))));")
    assert solo.count("9 |") == 1 and "no-ink" in solo
    assert marked.count("9 |") == 1 and "no-ink" not in marked


def test_switch_is_a_list_when_several_decks_are_possible(tmp_path: Path) -> None:
    got = _node(tmp_path, "const escapeHtml = String;" + _fn("_hubButton") + _fn("_hubSwitchPick")
                + "const n = { a: 'Aminatou', k: 'Karn' };"
                "console.log(JSON.stringify([[], ['a'], ['a', 'k']].map((i) => _hubSwitchPick('from', i, n))));")
    none, one, several = got
    assert none == ""
    assert "<button" in one and "Switch from Aminatou" in one and 'data-switch="a"' in one
    assert several.count("<option") == 3 and "<button" not in several
    assert 'data-way="from"' in several and 'aria-label="Switch from"' in several
    deck = _fn("_hubDeckHtml")
    assert '_hubSwitchPick("from"' in deck and '_hubSwitchPick("to"' in deck


def test_switch_is_one_list_red_then_green(tmp_path: Path) -> None:
    def item(name: str, action: str, place: str, copies: int = 1) -> Any:
        return {"name": name, "action": action, "place": place, "copies": copies}

    items = [
        item("In", "add", "shared"), item("New", "add", "solo"),
        item("Own", "take_out", "solo", 2), item("Out", "take_out", "shared"),
        item("Island", "add", "shared", 3), item("Swamp", "take_out", "shared", 2),
        item("Held", "in_ready_deck", "shared"), item("Stay", "keep", "shared"),
        item("Plains", "keep", "shared", 4),
    ]
    got = _node(tmp_path, _fn("_hubSwitchPlan")
                + f"const p = _hubSwitchPlan({json.dumps(items)}, [{{ name: 'Gone', copies: 1 }}], (c) => c);"
                "console.log(JSON.stringify({ ...p, rows: p.rows.map((r) => [r.kind, r.name, r.copies]) }));")
    assert got == {
        "rows": [["out", "Out", 1], ["out", "Swamp", 2], ["out", "Own", 2],
                 ["add", "In", 1], ["add", "Island", 3], ["add", "New", 1],
                 ["held", "Held", 1], ["missing", "Gone", 1]],
        "out": 5, "add": 5, "stay": 5, "held": 1, "changes": 7,
    }  # fmt: skip


def test_switch_rows_say_add_or_remove_without_relying_on_colour() -> None:
    row = _fn("_hubSwapRow")
    assert '"−"' in row and '"+"' in row and "hub-swap-${" in row
    body = _fn("_hubRenderSwitch")
    assert "checkbox" not in body and "Switching from" in body
    assert "--diff-add-bg" in CSS[CSS.index(".hub-swap-add") :][:80]
    assert "--diff-del-bg" in CSS[CSS.index(".hub-swap-out") :][:80]


def test_switch_counts_come_from_the_list_the_screen_shows() -> None:
    assert "_hubSwitchPlan(" in _fn("_hubSwitchCount") and "_hubSwitchPlan(" in _fn("_hubRenderSwitch")


def test_changes_count_swapped_cards_once_and_cards_in_other_ready_decks(tmp_path: Path) -> None:
    def item(action: str, copies: int) -> Any:
        return {"name": action, "action": action, "place": "shared", "copies": copies}

    items = [item("take_out", 80), item("add", 40), item("in_ready_deck", 48), item("keep", 12)]
    got = _node(tmp_path, _fn("_hubSwitchPlan")
                + f"console.log(JSON.stringify(_hubSwitchPlan({json.dumps(items)}, [], (c) => c).changes));")
    assert got == 88
    assert "changes" in _fn("_hubSwitchCount")


def test_card_steps_follow_the_list_and_stop_at_its_ends(tmp_path: Path) -> None:
    got = _node(tmp_path, "let _hubList = [{ id: 'a' }, { id: 'b' }, { id: 'a' }];" + _fn("_hubAt")
                + "console.log(JSON.stringify([_hubAt({ id: 'b' }), _hubAt({ id: 'a', at: 2 }), "
                "_hubAt({ id: 'a', at: 1 }), _hubAt({ id: 'z' })]));")
    assert got == [1, 2, 0, -1]
    html = _node(tmp_path, "let _hubList = [{ id: 'a' }, { id: 'b' }];" + _fn("_hubStepsHtml")
                 + "console.log(JSON.stringify(_hubStepsHtml(0)));")
    assert 'aria-label="Previous card" disabled' in html and 'aria-label="Next card">' in html
    assert "1 / 2" in html


def test_cards_page_like_collection() -> None:
    for el in ("hubPager", "hubPageInfo", "hubPrev", "hubNext"):
        assert f'id="{el}"' in INDEX
    body = _fn("_hubRenderCards")
    assert "HUB_PAGE_SIZE" in body and "pagerRange(" in body


def test_arrow_keys_step_only_when_nothing_else_uses_them(tmp_path: Path) -> None:
    got = _node(tmp_path, "let steps = []; const _hubStep = (s, focus) => steps.push([s, focus]);"
                "let visible = true; let dialog = null; const document = { querySelector: () => dialog };"
                "const _hubPickPane = () => ({ querySelector: () => visible ? { offsetParent: {} } : null });"
                + _fn("_hubArrow")
                + "const press = (key, extra = {}, uses = false) => _hubArrow({ key, preventDefault() {}, "
                "target: { closest: () => uses }, ...extra });"
                "press('ArrowRight'); press('ArrowLeft'); press('ArrowUp'); press('ArrowLeft', { altKey: true });"
                "press('ArrowRight', {}, true); dialog = {}; press('ArrowRight'); dialog = null;"
                "visible = false; press('ArrowRight'); console.log(JSON.stringify(steps));")
    assert got == [[1, False], [-1, False]]
    # Up and down still switch Outline and Image, so left and right are free there.
    assert "[name=hubFace]" in _fn("_hubArrow")
    assert "checkbox" in _fn("_hubArrow") and "separator" in _fn("_hubArrow")


def test_the_to_do_list_keeps_a_filtered_decks_missing_cards(tmp_path: Path) -> None:
    missing = [{"oracle_id": "m1", "name": "Mana Drain", "deck_ids": ["t"]},
               {"oracle_id": "m2", "name": "Opt", "deck_ids": ["k"]}]
    filters = [{}, {"deck": "t"}, {"q": "opt"}, {"q": "t:x", "match": True}, {"section": "missing"}, {"section": "solo"}]
    got = _node(tmp_path, _fn("_hubMissingShown")
                + f"console.log(JSON.stringify({json.dumps(filters)}.map((f) => {json.dumps(missing)}"
                ".filter((m) => _hubMissingShown(m, { ...f, match: f.match && new Set(['m1']) })).map((m) => m.oracle_id))));")
    assert got == [["m1", "m2"], ["m1"], ["m2"], ["m1"], ["m1", "m2"], []]
    assert _fn("_hubTodoHtml").count("_hubMissingShown(") == 2


def test_card_detail_says_how_many_copies_each_deck_uses(tmp_path: Path) -> None:
    card = {"copies": 3, "slots": [{"marks": ["t", "k"]}, {"marks": ["t"]}, {"marks": ["t"]}]}
    got = _node(tmp_path, _fn("_hubUses") + f"const c = {json.dumps(card)};"
                "console.log(JSON.stringify(['t', 'k'].map((d) => _hubUses(c, d))));")
    assert got == [3, 1]
    assert "_hubUses(" in _fn("_hubPaintPick")
