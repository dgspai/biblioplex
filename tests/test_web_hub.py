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
INVENTORY = (ROOT / "web" / "js" / "50-inventory.js").read_text()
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
    return {"key": name, "name": name, "from": where(src), "to": where(dst),
            "ready_decks": [], "to_ready": None}


def test_rows_are_grouped_by_from_and_to(tmp_path: Path) -> None:
    actions = [
        _action("a", ("collection", None), ("shared", None)),
        _action("b", ("collection", None), ("solo", "d1")),
        _action("c", ("collection", None), ("shared", None)),
        _action("d", ("shared", None), ("shared", None)),
    ]
    got = _node(tmp_path, _fn("_hubPlace") + _fn("_hubMove") + _fn("_hubGroups")
                + f"console.log(JSON.stringify(_hubGroups({json.dumps(actions)}, {{ d1: 'Tivit' }})"
                ".map((g) => [g.title, g.actions.map((a) => a.key)])));")
    assert got == [
        ["Collection → Shared", ["a", "c"]],
        ["Collection → Solo · Tivit", ["b"]],
        ["Shared", ["d"]],
    ]


def test_a_ready_decks_cards_are_looked_for_in_that_deck(tmp_path: Path) -> None:
    shared, back = ("shared", None), ("collection", None)
    actions = [
        {**_action("stays", shared, shared), "ready_decks": ["t"], "to_ready": "t"},
        {**_action("leaves", shared, back), "ready_decks": ["t"]},
        {**_action("joins", back, shared), "to_ready": "t"},
        _action("free", shared, shared),
    ]
    got = _node(tmp_path, _fn("_hubPlace") + _fn("_hubMove") + _fn("_hubGroups")
                + f"console.log(JSON.stringify(_hubGroups({json.dumps(actions)}, {{ t: 'Tivit' }}).map((g) => g.title)));")
    assert got == ["Ready · Tivit", "Ready · Tivit → Collection", "Collection → Ready · Tivit", "Shared"]


def test_a_card_has_one_place_and_does_not_repeat_its_own_deck(tmp_path: Path) -> None:
    base = {"deck_id": None, "from": None, "ready_decks": [], "to_ready": None}
    held = {**base, "place": "shared", "ready_decks": ["t"], "to_ready": "t"}
    solo = {**base, "place": "solo", "deck_id": "t"}
    rows = [[held, None], [held, "t"], [solo, None], [solo, "t"], [{**base, "place": "missing"}, None],
            [{**solo, "from": {"place": "collection", "deck_id": None}}, "t"]]
    got = _node(tmp_path, _fn("_hubPlace") + _fn("_hubMove") + _fn("_hubPlaceText")
                + f"console.log(JSON.stringify({json.dumps(rows)}.map(([v, own]) => "
                "_hubPlaceText(v, { t: 'Tivit' }, own))));")
    assert got == ["Ready · Tivit", "", "Solo · Tivit", "Solo", "Missing", "Collection → Solo · Tivit"]


def test_missing_copies_of_a_card_are_one_row(tmp_path: Path) -> None:
    missing = [{"oracle_id": "i", "name": "Island", "copy": n, "deck_ids": d} for n, d in ((3, ["a"]), (4, ["a", "b"]))]
    got = _node(tmp_path, "const _hubCardList = (cards) => cards;" + _fn("_hubMissing")
                + f"console.log(JSON.stringify(_hubMissing({json.dumps(missing)}, {{}})));")
    assert [(c["copies"], c["deck_ids"]) for c in got] == [(2, ["a", "b"])]


def test_a_second_tap_on_a_group_gives_back_the_ticks_made_by_hand(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn("_hubGroupKeys") + """
const mine = new Set(), rows = ["a", "b", "c"].map((key) => ({ key, ticked: key === "a" }));
const tap = (value) => { const keys = _hubGroupKeys(mine, rows, value);
  for (const r of rows) if (keys.includes(r.key)) r.ticked = value; return keys; };
console.log(JSON.stringify([tap(true), tap(false), rows.map((r) => r.ticked), tap(true), tap(false), tap(true)]));""")
    assert got == [["b", "c"], ["b", "c"], [True, False, False], ["b", "c"], ["b", "c"], ["b", "c"]]
    # All ticked by hand: one tap clears them.
    got = _node(tmp_path, _fn("_hubGroupKeys") + "console.log(JSON.stringify("
                "_hubGroupKeys(new Set(), [{ key: 'a', ticked: true }], false)));")
    assert got == ["a"]


def test_dialogs_open_from_either_hub_menu() -> None:
    for pane in ("hubPane", "hubCardsPane"):
        start = INDEX.index(f'<section id="{pane}"')
        assert "<dialog" not in INDEX[start : INDEX.index("\n  </section>", start)]
    assert 'id="hubAddDialog"' in INDEX and 'id="hubMarkDialog"' in INDEX


def test_copies_are_numbered_only_when_there_are_several(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn("_hubCopies")
                + "console.log(JSON.stringify([[1, 1], [2, 4]].map(([copy, of]) => _hubCopies({ copy, of }))));")
    assert got == ["", "2 of 4"]


def _queue(tmp_path: Path, body: str) -> Any:
    """`server` answers like PATCH /hub/draft/ticks; `down` makes it unreachable."""
    return _node(tmp_path, _fn("_hubTickQueue") + """
const plain = (t) => Object.fromEntries(t), log = [], sent = [];
let stored = {}, release = [], down = false, gone = false, refuse = [], rev = 10;
const store = { read: () => stored, write: (t) => { stored = JSON.parse(JSON.stringify(t)); } };
const send = (ticks, seen) => new Promise((ok, no) => {
  sent.push([ticks, seen]);
  release.push(() => {
    if (down) no(new Error("Bad Gateway"));
    else if (gone) no(Object.assign(new Error("There is no draft"), { status: 404 }));
    else ok({ ticks: [], rev: ++rev, refused: refuse });
  });
});
const on = { saved: (a) => log.push(["saved", a.refused]), failed: () => log.push(["failed"]), lost: (n) => log.push(["lost", n]) };
const open = () => _hubTickQueue(send, store, on);
const step = async () => { await new Promise(setImmediate); release.shift()?.(); await new Promise(setImmediate); };
(async () => {
  const q = open();
  q.see(10);""" + body + """
  console.log(JSON.stringify({ sent, log, stored }));
})();""")


def test_quick_ticks_are_sent_one_request_at_a_time_and_none_is_lost(tmp_path: Path) -> None:
    got = _queue(tmp_path, """
  q.set({ a: true }); q.set({ b: true }); q.set({ a: false }); q.set({ c: true });
  await step(); await step(); await step(); await q.idle();""")
    # Taking back its own tick has seen that tick; the others have not seen it.
    assert got["sent"] == [[{"a": True}, 10], [{"b": True, "c": True}, 10], [{"a": False}, 11]]
    assert got["stored"] == {}


def test_ticks_made_offline_stay_on_the_device_and_are_sent_later(tmp_path: Path) -> None:
    got = _queue(tmp_path, """
  down = true; q.set({ a: true }); await step();
  q.set({ b: true }); await step();
  log.push([q.stuck(), q.value("a"), q.value("b")]);
  down = false; q.see(30); const again = open(); again.see(30); again.set({ c: true });
  await step(); await step(); await again.idle();
  log.push([again.stuck()]);""")
    assert got["log"] == [["failed"], ["failed"], [2, True, True], ["saved", []], ["saved", []], [0]]
    # Late ones still say what they had seen, so the server can refuse them.
    assert got["sent"][-2:] == [[{"a": True, "b": True}, 10], [{"c": True}, 30]]
    assert got["stored"] == {}


def test_a_refused_tick_is_not_sent_again(tmp_path: Path) -> None:
    got = _queue(tmp_path, """
  refuse = ["a"]; q.set({ a: true }); await step(); await q.idle();""")
    assert got["log"] == [["saved", ["a"]]] and got["stored"] == {} and len(got["sent"]) == 1


def test_ticks_for_a_list_that_is_gone_are_reported(tmp_path: Path) -> None:
    got = _queue(tmp_path, """
  gone = true; q.set({ a: true, b: true }); await step(); await q.idle();""")
    assert got["log"] == [["lost", 2]] and got["stored"] == {}
    assert "finished or discarded on another device" in HUB


def test_unsent_ticks_are_said_until_they_are_sent(tmp_path: Path) -> None:
    got = _node(tmp_path, "let stuck = 2, said; const $ = (id) => id, plural = (n, w) => `${n} ${w}s`;"
                "const _hubTicks = { stuck: () => stuck }, _deckStatus = (id, msg) => { said = msg; };"
                + _fn("_hubSay") + """
const out = [];
for (const [n, msg] of [[2, ""], [2, "Other"], [0, ""]]) { stuck = n; _hubSay(msg); out.push(said); }
console.log(JSON.stringify(out));""")
    assert got == ["2 ticks not sent yet. Kept on this device.", "Other", ""]


def _load(tmp_path: Path, script: str, tab: str = "hubcards") -> Any:
    return _node(tmp_path, f"""
let _hubSeq = 0, _hubRead = "", _hubView = "main", _hubTodoOn = true, _hubData, _hubDraft, _hubSwap, _hubSwitchCounts;
const _currentTab = "{tab}", hubQEl = {{ value: "" }}, _HUB_SYNTAX = /:/, log = [];
let server = {{ pending: 2, draft: null }}, down = false;
const api = async () => {{ if (down) throw new Error("Bad Gateway"); return {{ ...server }}; }};
const _hubFetchDraft = async () => ({{ rev: 1, actions: [] }});
let seen = 0;
const _hubChangeDraft = async () => {{ log.push("draft made"); server.draft = {{}}; }};
const _hubTicks = {{ idle: async () => {{}}, answers: () => 0, see() {{}}, seen: () => seen, start() {{}} }};
const _hubSetTicks = () => {{}}, _hubRender = () => log.push(`shown ${{_hubData.pending}} ${{_hubTodoOn}}`), _hubSay = (m) => log.push(m);
""" + "async " + _fn("_hubLoad") + "(async () => {" + script + "console.log(JSON.stringify(log)); })();")


def test_the_to_do_address_opens_the_list_when_work_is_left(tmp_path: Path) -> None:
    assert _load(tmp_path, "await _hubLoad();") == ["draft made", "shown 2 true"]
    assert _load(tmp_path, "server.pending = 0; await _hubLoad();") == ["shown 0 false"]
    # Looking at the pools never makes a draft.
    assert _load(tmp_path, "await _hubLoad();", tab="hub") == ["shown 2 false"]


def test_coming_back_shows_only_what_changed_and_is_silent_offline(tmp_path: Path) -> None:
    got = _load(tmp_path, "await _hubLoad(); await _hubLoad(true); server.pending = 1; await _hubLoad(true);"
                "down = true; await _hubLoad(true); await _hubLoad();")
    assert got == ["draft made", "shown 2 true", "shown 1 true", "Error: Bad Gateway"]
    got = _load(tmp_path, "await _hubLoad(); seen = 5; server.pending = 9; await _hubLoad();")
    assert got[-1] == "shown 2 true"  # an old copy from the cache does not replace the screen
    body = _fn("_hubReturn")
    assert "dialog[open]" in body and "_hubLoad(true)" in body
    for event in ('"visibilitychange", _hubReturn', '"focus", _hubReturn', '"pageshow"'):
        assert event in HUB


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
    assert body.index("_hubTicks.start()") < body.index("_hubTicks.stuck()") < body.index('"/hub/draft/done"')
    assert body.index("_hubShown(_hubDraft)") < body.index("_hubTicks.start()")  # what was on screen when pressed
    assert "409" in body and "confirm(" not in body
    paint = _fn("_hubPaintTicks")
    assert "done.disabled = actions.length > 0 && !ticked" in paint and "Done · ${ticked}" in paint
    assert "confirm(" in _fn("_hubDiscard")


def test_done_sends_what_the_screen_shows(tmp_path: Path) -> None:
    draft = {"base_version": 3, "list_id": "abc", "added": [],
             "actions": [{"key": "a", "ticked": True}, {"key": "b", "ticked": False}]}
    got = _node(tmp_path, _fn("_hubShown") + f"console.log(JSON.stringify(_hubShown({json.dumps(draft)})));")
    assert got == {"base_version": 3, "list_id": "abc", "ticks": ["a"]}
    assert "list_id: _hubSwap.list_id" in _fn("_hubSwitched")


def test_deck_screen_offers_the_pool_and_warns_before_retiring_a_mark() -> None:
    assert 'id="deckHubBtn"' in DECKS and "_hubDeckButton(" in DECKS
    assert "_hubDeleteNote(" in DECKS and "mark will be retired" in _fn("_hubDeleteNote")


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
    got = _node(tmp_path, _sorting() + f"const f = {json.dumps(FACTS)}, c = {json.dumps(CARDS)}.map((x) => ({{ ...x, marks: f[x.oracle_id].marks }}));"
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
    sync = js[js.index("function _tabUrl(tab)"):]
    assert "_hubUrlSuffix(tab)" in sync[: sync.index("\n}")]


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


def _copy(place: str, decks: list[str], n: int = 1, **more: Any) -> dict[str, Any]:
    return {"copy": n, "place": place, "decks": decks, "marks": decks, "from": None, **more}


HUB_CARDS = {
    "sol": {"name": "Sol Ring", "copies": [_copy("shared", ["t", "k"], marks=["t", "k", "old"])]},
    "man": {"name": "Academy Manufactor", "copies": [_copy("solo", ["t"])]},
    "isl": {"name": "Island", "copies": [_copy("shared", ["t", "k"]), _copy("shared", ["t", "k"], 2),
                                         _copy("solo", ["k"], 3)]},
    "gone": {"name": "Mana Drain", "copies": [_copy("missing", ["t"], marks=[])]},
    "ink": {"name": "Opt", "copies": [_copy("shared", [], marks=["old"])]},
    "out": {"name": "Ponder", "copies": [
        _copy("collection", ["t"], marks=[], **{"from": {"place": "solo", "deck_id": "t"}})]},
}


def _rows(tmp_path: Path, *filters: dict[str, Any]) -> list[list[Any]]:
    return _node(tmp_path, _fn("_hubSection") + _fn("_hubIsIn") + _fn("_hubFiltered")
                 + f"console.log(JSON.stringify({json.dumps(filters)}.map((f) => _hubFiltered("
                 f"{json.dumps(HUB_CARDS)}, {{ ...f, match: f.ids && new Set(f.ids) }})"
                 ".map((r) => r.oracle_id + r.copy + '/' + r.of))));")


def test_each_copy_is_a_row_found_by_its_own_decks_and_section(tmp_path: Path) -> None:
    got = _rows(tmp_path, {"deck": "t"}, {"deck": "t", "section": "shared"}, {"deck": "k"},
                {"section": "solo"}, {"section": "missing"})
    assert got == [
        ["sol1/1", "man1/1", "isl1/3", "isl2/3", "gone1/1", "out1/1"],
        ["sol1/1", "isl1/3", "isl2/3"],
        ["sol1/1", "isl1/3", "isl2/3", "isl3/3"],
        ["man1/1", "isl3/3", "out1/1"],
        ["gone1/1"],
    ]


def test_no_filter_lists_every_copy_once(tmp_path: Path) -> None:
    [got] = _rows(tmp_path, {})
    assert len(got) == len(set(got)) == 8


def test_text_filters_by_name_and_syntax_by_the_servers_matches(tmp_path: Path) -> None:
    got = _rows(tmp_path, {"q": " MANU "}, {"q": "t:artifact", "ids": ["sol"]})
    assert got == [["man1/1"], ["sol1/1"]]


def test_a_to_do_row_is_filtered_by_either_end_of_its_move(tmp_path: Path) -> None:
    def act(oid: str, src: str, dst: str, deck: str | None = None, result: Any = ()) -> Any:
        return {"oracle_id": oid, "name": oid, "from": {"place": src, "deck_id": deck},
                "to": {"place": dst, "deck_id": None}, "result": list(result), "marks": [], "dropped": [],
                "ready_decks": ["t"] if oid == "man" else []}

    actions = [act("man", "solo", "shared", "t", ["t", "k"]), act("sol", "shared", "shared", None, ["k"]),
               act("isl", "collection", "shared", None, ["t"])]
    got = _node(tmp_path, _fn("_hubIsIn") + _fn("_hubActionShown")
                + f"const a = {json.dumps(actions)};"
                "console.log(JSON.stringify([{ deck: 't' }, { section: 'solo' }, { section: 'shared' }, "
                "{ q: 'SO' }, { deck: 't', section: 'away' }, { deck: 't', section: 'here' }].map((f) => a.filter((x) => _hubActionShown(x, f))"
                ".map((x) => x.oracle_id))));")
    assert got == [["man", "isl"], ["man"], ["man", "sol", "isl"], ["sol"], ["isl"], ["man"]]


def test_a_tick_row_keeps_the_name_button_out_of_its_label(tmp_path: Path) -> None:
    action = {"oracle_id": "s", "name": "Sol Ring", "copy": 1, "of": 1, "new_sleeve": False,
              "ready_decks": [], "marks": []}
    got = _node(tmp_path, "const escapeHtml = String; const _hubTodoChips = () => '';"
                + _fn("_hubVersion") + _fn("_hubCopies") + _fn("_hubName") + _fn("_hubActionRow")
                + f"console.log(JSON.stringify(_hubActionRow({json.dumps(action)}, 7, {{}})));")
    labels = re.findall(r"<label.*?</label>", got, re.S)
    assert labels and not any("<button" in label for label in labels)
    assert 'data-card="s"' in got and 'data-copy="1"' in got and 'data-i="7"' in got


def test_a_to_do_row_shows_every_mark_and_stresses_the_new_one(tmp_path: Path) -> None:
    decks = {i: {"deck_id": i, "spot": n, "stroke": "|", "colour": {"name": "red", "hex": "#ff0000"}}
             for n, i in enumerate("tkn", 1)}
    action = {"oracle_id": "s", "name": "Sol Ring", "copy": 1, "of": 1, "new_sleeve": False,
              "ready_decks": [], "to": {"place": "shared"}, "result": ["t", "k", "n"], "marks": [decks["n"]]}
    away = {**action, "to": {"place": "collection"}, "result": ["t"], "marks": []}
    got, gone = _node(tmp_path, "const escapeHtml = String;" + "".join(map(_fn, (
        "_hubHex", "_hubChip", "_hubTags", "_hubVersion", "_hubCopies", "_hubName", "_hubTodoChips", "_hubActionRow")))
        + f"console.log(JSON.stringify({json.dumps([action, away])}.map((a) => "
        f"_hubActionRow(a, 0, {{}}, {json.dumps(decks)}))));")
    assert [got.count(f">{n} |") for n in (1, 2, 3)] == [1, 1, 1]
    assert got.count("hub-to-draw") == 1 and got.index("hub-to-draw") < got.index(">1 |")
    assert "hub-tag" not in gone


def test_a_retired_mark_says_how_many_cards_need_a_sleeve(tmp_path: Path) -> None:
    cards = {
        "both": {"name": "Both", "copies": [_copy("shared", ["k", "n"], marks=["old", "k", "n"])]},
        "wrong": {"name": "Wrong", "copies": [_copy("shared", ["k"], marks=["old", "k"])]},
        "away": {"name": "Away", "copies": [_copy("collection", ["t"], marks=["old"])]},
        "due": {"name": "Due", "copies": [_copy("shared", ["k"], marks=["k"])]},
    }
    actions = [{"oracle_id": "due", "copy": 1, "ink": ["n", "old"]}]  # already gets a new sleeve
    got = _node(tmp_path, _fn("_hubInPool") + _fn("_hubSleeves")
                + f"console.log(JSON.stringify(_hubSleeves({json.dumps(cards)}, {json.dumps(actions)}, 'old', 'n')));")
    assert got == 2


def test_the_cost_of_a_mark_counts_the_cards_without_its_ink(tmp_path: Path) -> None:
    cards = {
        "old": {"name": "Old", "copies": [_copy("solo", ["k"], marks=["was", "k"])]},
        "new": {"name": "New", "copies": [_copy("shared", ["k", "t"], marks=["k", "t"])]},
        "due": {"name": "Due", "copies": [_copy("shared", ["k"], marks=["k"])]},
        "other": {"name": "Other", "copies": [_copy("solo", ["t"], marks=["t"])]},
        "gone": {"name": "Gone", "copies": [_copy("missing", ["k"], marks=[])]},
    }
    actions = [{"oracle_id": "due", "copy": 1, "ink": []}]  # the draft still has to draw it
    got = _node(tmp_path, _fn("_hubInPool") + _fn("_hubToDraw")
                + f"const n = (ids) => _hubToDraw({json.dumps(cards)}, {json.dumps(actions)}, ids, 'k');"
                "console.log(JSON.stringify([n([]), n(['was']), n(['k'])]));")
    assert got == [3, 2, 1]


def test_a_mark_change_draws_beside_the_old_one_unless_told_otherwise() -> None:
    dialog = _fn("_hubOpenMark")
    assert 'deck.new_sleeves ? "sleeve" : "keep"' in dialog
    assert dialog.index('"Draw beside"') < dialog.index('"New sleeve"')


def test_old_marks_are_one_count_in_a_list(tmp_path: Path) -> None:
    red = {"name": "red", "hex": "#ff0000"}
    decks = {i: {"deck_id": i, "spot": n, "stroke": "|", "colour": red, "state": s}
             for n, (i, s) in enumerate((("o", "retired"), ("k", "marked"), ("p", "retired")), 1)}
    html = _node(tmp_path, "const escapeHtml = String;" + "".join(map(_fn, (
        "_hubHex", "_hubChip", "_hubTags", "_hubCardChips")))
        + f"console.log(JSON.stringify(_hubCardChips({{ marks: ['o', 'k', 'p'], decks: ['k'] }}, {json.dumps(decks)})));")
    assert html.index(">2 |") < html.index(">+2 old<") and ">1 |" not in html and ">3 |" not in html
    assert ".hub-tag.hub-old" in CSS


def test_a_change_without_work_is_saved_right_away(tmp_path: Path) -> None:
    def sent(draft: dict[str, Any]) -> Any:
        return _node(tmp_path, f"const draft = {json.dumps(draft)}, calls = [];"
                     "const _hubTicks = { idle: async () => {} }, api = async () => ({ draft: null });"
                     "const _hubFetchDraft = async () => null, _hubDraftBody = () => ({});"
                     "const _deckApiSend = async (path, how) => { calls.push(`${how} ${path}`); return draft; };"
                     "let _hubChain = Promise.resolve();" + _fn("_hubShown") + _fn("_hubChangeDraft")
                     + "_hubChangeDraft({}).then((done) => console.log(JSON.stringify([done, calls.slice(1)])));")

    draft: dict[str, Any] = {"base_version": 3, "added": [{}], "retired": [], "actions": [{}]}
    assert sent(draft) == [False, []]
    assert sent({**draft, "actions": []}) == [True, ["POST /hub/draft/done"]]
    assert sent({**draft, "actions": [], "added": []}) == [False, ["DELETE /hub/draft"]]


def test_the_pool_and_its_sections_count_the_same_rows(tmp_path: Path) -> None:
    leaves = _copy("collection", ["k"], **{"from": {"place": "solo", "deck_id": "k"}})
    cards = {"a": {"name": "A", "copies": [_copy("shared", ["k"]), _copy("missing", ["k"], 2)]},
             "b": {"name": "B", "copies": [leaves]}}
    got = _node(tmp_path, f"const _hubData = {{ cards: {json.dumps(cards)} }};"
                + "".join(map(_fn, ("_hubSection", "_hubIsIn", "_hubFiltered", "_hubBoxed")))
                + "const n = (section) => _hubFiltered(_hubData.cards, { section }).length;"
                "console.log(JSON.stringify([_hubBoxed().length, n('shared') + n('solo')]));")
    assert got == [2, 2]
    assert "current.has(i)" in _fn("_hubPoolHtml")


def test_a_deck_built_in_part_counts_what_is_in_it(tmp_path: Path) -> None:
    copies = [{**_copy("shared", ["k"], n), "ready_decks": ["k"] if n < 3 else []} for n in range(1, 6)]
    cards = {"a": {"name": "A", "copies": [*copies, {**_copy("missing", ["k"], 6), "ready_decks": []}]}}
    sections = HUB[HUB.index("const HUB_SECTIONS") : HUB.index("\n", HUB.index("const HUB_SECTIONS"))]

    def counts(ready: list[dict[str, Any]]) -> list[list[str]]:
        html = _node(tmp_path, sections + f"const _hubData = {{ cards: {json.dumps(cards)}, ready: {json.dumps(ready)} }},"
                     " escapeHtml = String;"
                     + "".join(map(_fn, ("_hubSection", "_hubIsIn", "_hubFiltered", "_hubReady", "_hubSections", "_hubCounts")))
                     + "console.log(JSON.stringify(_hubCounts('k')));")
        return [list(m) for m in re.findall(r'class="name">([^<]+)</span><span class="help">(\d+)', html)]

    assert counts([{"deck_id": "k", "cards": 2, "of": 6}]) == [["In the deck", "2"], ["Not in the deck", "4"], ["Missing", "1"]]
    assert counts([{"deck_id": "k", "cards": 6, "of": 6}]) == counts([]) == [["Shared", "5"], ["Missing", "1"]]


def test_search_syntax_hides_nothing_until_it_is_matched(tmp_path: Path) -> None:
    got = _node(tmp_path, "const _HUB_SYNTAX = /[:<>=]/, _hubFilter = {}; let _hubMatch = null;"
                "const hubQEl = { value: '' };" + _fn("_hubActiveFilter")
                + "console.log(JSON.stringify(['sol', 't:(('].map((q) => { hubQEl.value = q; return _hubActiveFilter().q; })));")
    assert got == ["sol", ""]


def test_the_pools_menu_leaves_the_switch_screen() -> None:
    assert re.search(r'#tabHub"\)\.addEventListener\("click", \(\) => \{ _hubView = "main";', HUB)
    core = (ROOT / "web" / "js" / "00-core.js").read_text()
    assert 'b.dataset.section === "hub") _hubView = "main"' in core
    # On a phone an open card has its own Back.
    assert '#hubPane:has(#hubSwitch.detail-open) #hubSwapBar [data-hub="back"] { display: none; }' in CSS


def test_add_decks_without_any_offers_a_way_to_get_one() -> None:
    assert 'data-hub-new="build"' in _fn("_hubOpenAdd") and 'data-hub-new="decks"' in _fn("_hubOpenAdd")


def test_the_card_view_says_it_needs_a_new_sleeve_first() -> None:
    assert "a.new_sleeve" in _fn("_hubPaintPick") and "New sleeve" in _fn("_hubPaintPick")


def test_a_version_is_named_only_when_there_is_a_choice(tmp_path: Path) -> None:
    def card(*printings: tuple[str, str]) -> dict[str, Any]:
        return {"printings": [{"id": s + n, "set_name": s, "collector_number": n} for s, n in printings]}

    rows = [(card(("Alpha", "1")), "Alpha1"), (card(("Alpha", "1"), ("Beta", "2")), "Beta2"),
            (card(("Alpha", "1"), ("Alpha", "7"), ("Beta", "2")), "Alpha7"),
            (card(("Alpha", "1"), ("Beta", "2")), None), (None, None)]
    got = _node(tmp_path, _fn("_hubVersion")
                + f"console.log(JSON.stringify({json.dumps(rows)}.map(([c, id]) => _hubVersion(c, id))));")
    assert got == ["", "Beta", "Alpha #7", "", ""]


def test_the_language_and_condition_of_owned_copies_are_said(tmp_path: Path) -> None:
    def card(*copies: tuple[int, str | None, str | None, int]) -> dict[str, Any]:
        keys = ("quantity", "language", "condition", "foil_quantity")
        return {"printings": [{"id": "a", "set_name": "Alpha", "collector_number": "1",
                               "owned": {"copies": [dict(zip(keys, c, strict=True)) for c in copies]}}]}

    cards = [card((2, "Portuguese", "Good (Lightly Played)", 0), (1, "English", "Near Mint", 1)),
             card((1, "Portuguese", "Played", 0)), card((3, "English", "Mint", 0)), card((1, None, None, 0))]
    helpers = INVENTORY[INVENTORY.index("function _copyCondition(") : INVENTORY.index("function _renderInvList(")]
    got = _node(tmp_path, "const escapeHtml = String;" + helpers + _fn("_hubVersion") + _fn("_hubOwnedLines")
                + f"console.log(JSON.stringify({json.dumps(cards)}.map((c) => [_hubVersion(c, 'a'), _hubOwnedLines(c.printings[0])])));")
    assert got == [
        ["Portuguese or English", ["2 × Portuguese · Lightly Played", "1 × English · Near Mint · 1 foil"]],
        ["Portuguese", ["1 × Portuguese · Played"]],
        ["", ["3 × English · Mint"]],
        ["", []],  # imported before these were kept
    ]


def test_the_card_detail_offers_the_versions_owned(tmp_path: Path) -> None:
    card = {"printings": [{"id": "a"}, {"id": "b"}]}
    got = _node(tmp_path, "const _printingThumb = (p, on) => `[${p.id}${on ? '*' : ''}]`;" + _fn("_hubOwnedLines") + _fn("_hubVersionsHtml")
                + f"const card = {json.dumps(card)}, one = {{ printings: card.printings.slice(1) }};"
                "console.log(JSON.stringify([[card, { id: 1, printing: 'b' }], [one, { id: 1, printing: 'b' }],"
                " [card, { id: null }]].map(([c, v]) => _hubVersionsHtml(c, v))));")
    assert "[a][b*]" in got[0] and "[b*]" in got[1]  # one version too, so every card looks the same
    assert got[2] == ""  # a missing card has no copy to put in the sleeve
    assert "_hubVersion(" in _fn("_hubSwapRow") and "_hubVersion(" in _fn("_hubActionRow")
    # A data-card on the pane itself would take every tap in it.
    assert "dataset.card" not in _fn("_hubPaintPick") and "_hubPickVersion(" in _fn("_hubClick")


def test_an_old_mark_is_named_and_not_listed_as_a_retired_deck(tmp_path: Path) -> None:
    assert "!d.mark_of" in _fn("_hubRenderList") and "Old mark" in _fn("_hubMarkList")


def test_the_deck_page_shows_the_other_marks_faded_and_changes_its_own(tmp_path: Path) -> None:
    html = _deck_page(tmp_path, {}, [])
    assert 'data-hub="mark"' in html and "Change mark<" in html
    assert "Change mark" not in _deck_page(tmp_path, {"state": "retired"}, [])
    mark = {"spot": 9, "stroke": "|", "colour": {"name": "red", "hex": "#ff0000"}}
    new = {**mark, "spot": 12, "deck_id": "k", "state": "updating", "saved_mark": mark}
    decks = [new, {**mark, "deck_id": "r", "state": "retired", "mark_of": None, "spot": 3},
             {**mark, "deck_id": "t", "state": "marked", "mark_of": None, "spot": 4},
             {**mark, "deck_id": "g", "state": "retired", "mark_of": "k"}]
    got = _node(tmp_path, f"const _hubData = {{ decks: {json.dumps(decks)} }};" + _fn("_hubSameMark")
                + _fn("_hubOthers") + "console.log(JSON.stringify(_hubOthers(_hubData.decks[0])"
                ".map((d) => [d.deck_id, d.other])));")
    assert got == [["t", True], ["r", True]]  # its own saved mark is free to go back to


def test_a_changed_mark_of_a_deck_outside_the_draft_joins_it(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn("_hubDraftBody") + "console.log(JSON.stringify(_hubDraftBody("
                "{ added: [], retired: ['r'] }, { mark: { deck_id: 'k', spot: 3, old_ink: 'keep' } })));")
    assert got == {"added": [{"deck_id": "k", "spot": 3, "old_ink": "keep"}], "retired": ["r"]}


def test_adding_decks_asks_for_their_marks() -> None:
    for path in ("_hubEdit", "_hubFromLibrary"):
        assert "_hubAdd(" in _fn(path)
    assert "_hubOpenMark(" in _fn("_hubAdd")


def test_done_lives_in_the_cards_bar_and_only_for_the_to_do_list() -> None:
    assert INDEX.count('data-hub="done"') == 1 and INDEX.count('data-hub="discard"') == 1
    assert "hubTodoActions" in _fn("_hubRenderCards")


def _deck_page(tmp_path: Path, deck: dict[str, Any], ready: list[dict[str, Any]],
               cards: list[dict[str, Any]] | None = None) -> str:
    base = {"deck_id": "k", "name": "Karn", "state": "marked", "ready": bool(ready), "cards": 83, "update": None,
            "commanders": [], "spot": 9, "stroke": "|", "colour": {"name": "red", "hex": "#ff0000"}, "deleted": False, "to_do": 0}
    data = {"decks": [{**base, **deck}], "ready": ready, "unresolved": []}
    return _node(tmp_path, "const escapeHtml = String, plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;"
                 f"const _hubData = {json.dumps(data)}, _hubNames = () => ({{ u: 'Urza', t: 'Tivit' }});"
                 f"const _hubFiltered = () => {json.dumps(cards or [])};"
                 "const _hubBoxed = () => [], _hubOthers = () => [], _hubUnresolved = () => '', _hubDrawing = () => '', _hubCounts = () => '', _hubDeckCards = () => '';"
                 + "".join(map(_fn, ("_hubButton", "_hubSwitchPick", "_hubInPool", "_hubFree", "_hubReady", "_hubDeckSize", "_hubFold", "_hubDeckHtml")))
                 + "console.log(JSON.stringify(_hubDeckHtml(_hubData.decks[0])));")


def test_a_ready_deck_says_what_it_holds_and_can_take_the_rest(tmp_path: Path) -> None:
    html = _deck_page(tmp_path, {}, [{"deck_id": "k", "cards": 83, "of": 100, "can_add": 17}])
    assert "83 of 100 cards" in html and "Complete · 17 cards" in html and "Take apart" in html
    full = _deck_page(tmp_path, {}, [{"deck_id": "k", "cards": 100, "of": 100, "can_add": 0}])
    assert "Complete" not in full and " of " not in full


def test_a_planned_change_leaves_a_ready_deck_playable(tmp_path: Path) -> None:
    ready = [{"deck_id": "k", "cards": 83, "of": 100, "can_add": 17}]
    html = _deck_page(tmp_path, {"state": "updating", "to_do": 2}, ready)
    for label in ("To do 2", "Complete · 17 cards", "Take apart", "Discard change"):
        assert f"{label}<" in html
    assert "Build<" in _deck_page(tmp_path, {"state": "updating", "to_do": 2}, [])
    assert "Retire<" not in _deck_page(tmp_path, {"state": "updating"}, [])


def test_a_deck_with_work_left_leads_with_it(tmp_path: Path) -> None:
    html = _deck_page(tmp_path, {"to_do": 80}, [])
    assert "To do 80<" in html and "Build<" in html and html.count("btn--primary") == 1
    assert html.index("btn--primary") < html.index("To do 80") < html.index("Build<")
    assert "To do" not in _deck_page(tmp_path, {}, [])


def test_switch_leads_when_a_ready_deck_has_most_of_the_cards(tmp_path: Path) -> None:
    ready = [{"deck_id": i, "cards": 100, "of": 100, "can_add": 0} for i in ("t", "u")]

    def page(**held: int) -> str:
        cards = [{"place": "shared", "ready_decks": [i]} for i, n in held.items() for _ in range(n)]
        cards += [{"place": "solo", "ready_decks": []}] * (9 - len(cards)) + [{"place": "missing", "ready_decks": []}]
        return _deck_page(tmp_path, {"ready": False}, ready, cards)

    html = page(u=6, t=1)
    assert html.index("btn--primary") < html.index("Switch from Urza<") < html.index("Build · 2 of 10<")
    assert "Switch from Tivit<" in html and html.count("btn--primary") == 1
    html = page(u=5)
    assert html.index("btn--primary") < html.index("Build · 4 of 10<") and "Switch from…" in html


def test_a_deleted_deck_only_offers_its_cards_to_put_away(tmp_path: Path) -> None:
    gone = {"state": "retired", "deleted": True}
    html = _deck_page(tmp_path, {**gone, "to_do": 4}, [])
    assert "To do 4<" in html and html.count("<button") == 1 and "Open deck" not in html
    assert "<button" not in _deck_page(tmp_path, gone, [])


def test_a_newer_version_is_offered_on_the_deck(tmp_path: Path) -> None:
    html = _deck_page(tmp_path, {"update": {"version": 3, "cards": 1}}, [])
    assert "Update · 1 change<" in html and html.count("btn--primary") == 1
    assert "Update" not in _deck_page(tmp_path, {}, [])


def test_a_solo_stack_is_one_row_to_swap(tmp_path: Path) -> None:
    rows = [{"kind": "out", "place": "shared", "name": "a"},
            *[{"kind": "out", "place": "solo", "deck_id": "t", "name": n} for n in "bc"],
            {"kind": "add", "place": "solo", "deck_id": "k", "name": "d"}]
    html = _node(tmp_path, "const escapeHtml = String, plural = (n, w) => `${n} ${w}s`;"
                 "const _hubSwapRow = (r) => `[${r.name}]`;" + _fn("_hubPlace") + _fn("_hubButton") + _fn("_hubSwapList")
                 + f"console.log(JSON.stringify(_hubSwapList({json.dumps(rows)}, {{ t: 'Tivit' }}, {{}})));")
    assert html.count("<details") == 1 and "Solo · Tivit" in html and "2 cards" in html
    assert "[b][c]" in html and html.index("[a]") < html.index("<details") < html.index("[d]")


def test_crossing_out_a_row_or_a_stack_saves_nothing(tmp_path: Path) -> None:
    got = _node(tmp_path, "const _hubCrossed = new Set(), out = []; const _hubPaintCrossed = () => out.push([..._hubCrossed].sort().join(''));"
                + _fn("_hubCross") + """
const rows = ["a", "b", "c"].map((cross) => ({ dataset: { cross } }));
_hubCross([rows[0]]); _hubCross(rows); _hubCross([rows[1]]); _hubCross(rows); _hubCross(rows);
console.log(JSON.stringify(out));""")
    assert got == ["a", "abc", "ac", "abc", ""]
    assert "_hubCrossed" not in _fn("_hubSwitched") and "_hubCrossed.clear()" in _fn("_hubGo")
    assert "data-cross" in _fn("_hubSwapRow") and "_hubName(item)" in _fn("_hubSwapRow")


def test_a_deck_tag_is_filled_once_its_mark_is_drawn(tmp_path: Path) -> None:
    decks = {"t": {"spot": 9, "stroke": "|", "colour": {"name": "red", "hex": "#ff0000"}}}
    base = {"oracle_id": "x", "name": "X", "copy": 2, "of": 5, "commander_of": [], "draw": [],
            "ready_decks": [], "from": None, "deck_id": "t", "place": "solo", "decks": ["t"], "to_ready": None}
    cards = [{**base, "marks": []}, {**base, "marks": ["t"]}]
    bare, marked = _node(tmp_path, "const escapeHtml = String; const _hubPick = null, hubSortEl = 0, "
                         "hubSortDirEl = 0; const _listSortInfo = () => '';"
                         + "".join(map(_fn, ("_hubHex", "_hubChip", "_hubPlace", "_hubMove", "_hubPlaceText", "_hubCopies",
                                             "_hubMeta", "_hubSame", "_hubTags", "_hubCardChips", "_hubCardRow")))
                         + f"console.log(JSON.stringify({json.dumps(cards)}.map((c) => "
                         f"_hubCardRow(c, {{ t: 'Tivit' }}, {json.dumps(decks)}))));")
    assert bare.count("9 |") == 1 and "no-ink" in bare
    assert marked.count("9 |") == 1 and "no-ink" not in marked
    assert "2 of 5" in marked and 'data-copy="2"' in marked and "×" not in marked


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
    def item(name: str, action: str, place: str) -> Any:
        return {"name": name, "action": action, "place": place}

    items = [
        item("In", "add", "shared"), item("New", "add", "solo"),
        item("Own", "take_out", "solo"), item("Out", "take_out", "shared"),
        item("Held", "in_ready_deck", "shared"), item("Stay", "keep", "shared"),
    ]
    got = _node(tmp_path, _fn("_hubSwitchPlan")
                + f"const p = _hubSwitchPlan({json.dumps(items)}, [{{ name: 'Gone' }}], (c) => c);"
                "console.log(JSON.stringify({ ...p, rows: p.rows.map((r) => [r.kind, r.name]) }));")
    assert got == {
        "rows": [["out", "Out"], ["out", "Own"], ["add", "In"], ["add", "New"],
                 ["held", "Held"], ["missing", "Gone"]],
        "out": 2, "add": 2, "stay": 1, "held": 1, "changes": 4,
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
    counts = {"take_out": 80, "add": 40, "in_ready_deck": 48, "keep": 12}
    items = [{"name": a, "action": a, "place": "shared"} for a, n in counts.items() for _ in range(n)]
    got = _node(tmp_path, _fn("_hubSwitchPlan")
                + f"console.log(JSON.stringify(_hubSwitchPlan({json.dumps(items)}, [], (c) => c).changes));")
    assert got == 88
    assert "changes" in _fn("_hubSwitchCount")


def test_card_steps_follow_the_list_and_stop_at_its_ends(tmp_path: Path) -> None:
    got = _node(tmp_path, "let _hubList = [{ id: 'a', copy: 1 }, { id: 'b', copy: 1 }, { id: 'a', copy: 2 }];"
                + _fn("_hubSame") + _fn("_hubAt")
                + "console.log(JSON.stringify([_hubAt({ id: 'b', copy: 1 }), _hubAt({ id: 'a', copy: 2 }), "
                "_hubAt({ id: 'z', copy: 1 })]));")
    assert got == [1, 2, -1]
    html = _node(tmp_path, "let _hubList = [{ id: 'a' }, { id: 'b' }];" + _fn("_hubStepsHtml")
                 + "console.log(JSON.stringify(_hubStepsHtml(0)));")
    assert 'aria-label="Previous card" disabled' in html and 'aria-label="Next card">' in html
    assert "1 / 2" in html


def test_a_tick_on_the_cards_page_goes_to_the_next_card_without_one(tmp_path: Path) -> None:
    actions = [{"oracle_id": i, "copy": 1, "ticked": i == "b"} for i in "abc"]
    got = _node(tmp_path, f"const _hubDraft = {{ actions: {json.dumps(actions)} }}, _currentTab = 'hubcards', _hubTodoOn = true;"
                "const _hubList = _hubDraft.actions.map((a) => ({ id: a.oracle_id, copy: 1 })), $ = () => null, seen = [];"
                "let _hubPick = _hubList[0];"
                "const _hubTick = ([i], value) => { _hubDraft.actions[i].ticked = value; };"
                "const _hubStep = (n) => { _hubPick = _hubList[_hubAt(_hubPick) + n]; };"
                + "".join(map(_fn, ("_hubSame", "_hubAt", "_hubPickAction", "_hubTickPick"))) + """
const tap = () => { _hubTickPick(); seen.push(_hubPick.id); };
tap(); tap(); tap(); _hubPick = _hubList[0]; tap(); _hubPick = _hubList[2]; tap();
console.log(JSON.stringify([seen, _hubDraft.actions.map((a) => a.ticked)]));""")
    # Over the ticked "b", stays on the last one, unticks without moving, and from the end back to the top.
    assert got == [["c", "c", "c", "a", "a"], [False, True, True]]
    head = _fn("_hubPaintPick")
    assert head.index("_hubTodoHead(") < head.index('class="hub-face"')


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


def test_a_finished_deck_says_so_in_the_to_do_list(tmp_path: Path) -> None:
    def shown(**filters: str) -> str:
        return str(_node(tmp_path, f"const filter = {json.dumps({'q': '', 'section': '', 'deck': '', **filters})};" + """
const _hubNames = () => ({ t: "Tivit" }), _hubActiveFilter = () => filter, _hubData = { decks: [] };
const _hubDraft = { actions: [], missing: [], unresolved: [] }, _hubDraftDecks = () => "", _hubFold = () => "";
const _hubMissing = () => "", _hubUnresolved = () => "", _hubGroups = () => [], emptyStateHtml = (a, b) => `${a}. ${b}`;
""" + _fn("_hubTodoHtml") + "console.log(JSON.stringify(_hubTodoHtml()));"))

    assert shown(deck="t") == "Nothing to do. Tivit is finished."
    assert shown(q="zzz").startswith("No matches")


def test_a_deck_lists_its_cards_by_type_with_the_commander_first(tmp_path: Path) -> None:
    cards = [
        {"oracle_id": "isl", "name": "Island", "copy": 1, "type_line": "Basic Land — Island", "commander_of": []},
        {"oracle_id": "isl", "name": "Island", "copy": 2, "type_line": "Basic Land — Island", "commander_of": []},
        {"oracle_id": "urz", "name": "Urza", "copy": 1, "type_line": "Legendary Creature", "commander_of": ["u"]},
        {"oracle_id": "kar", "name": "Karn", "copy": 1, "type_line": "Legendary Creature", "commander_of": ["k"]},
    ]
    order = BUILD[BUILD.index("const _DECK_TYPE_ORDER") : BUILD.index("];", BUILD.index("const _DECK_TYPE_ORDER")) + 2]
    start = BUILD.index("function _typeBucket(")
    bucket = BUILD[start : BUILD.index("\n}\n", start) + 3]
    got = _node(tmp_path, "const _LAND_GROUPS = [];" + order + bucket + _fn("_hubByType")
                + f"console.log(JSON.stringify(_hubByType({json.dumps(cards)}, 'u')"
                ".map(([label, rows]) => [label, rows.map((r) => r.name + r.copy)])));")
    assert got == [["Commander", ["Urza1"]], ["Creatures", ["Karn1"]], ["Lands", ["Island1", "Island2"]]]


def test_a_card_in_the_deck_list_opens_in_the_cards_menu() -> None:
    assert "_hubDeckCards(" in _fn("_hubDeckHtml")
    assert "_hubFiltered(_hubData.cards, { deck" in _fn("_hubDeckCards")
    assert re.search(r"_hubShowCards\(\{ deck: _hubDeck \}, false, \{ id:", _fn("_hubClick"))


def _where(tmp_path: Path, *cards: list[dict[str, Any]]) -> list[str]:
    return _node(tmp_path, _fn("_hubInPool") + _fn("_hubWhere")
                 + f"console.log(JSON.stringify({json.dumps(cards)}.map((c) => "
                 "_hubWhere({ copies: c }, { t: 'Tivit', k: 'Karn' }, 'mine'))));")


def test_the_builder_says_where_a_card_is(tmp_path: Path) -> None:
    def copy(place: str, deck: str | None = None, ready: list[str] | None = None) -> dict[str, Any]:
        return {"place": place, "deck_id": deck, "ready_decks": ready or []}

    assert _where(
        tmp_path,
        [copy("shared")],
        [copy("solo", "t")],
        [copy("shared", ready=["k"])],
        [copy("solo", "k", ["k"])],
        [copy("shared", ready=["k"]), copy("shared")],  # the free copy wins
        [copy("shared", ready=["k"]), copy("solo", "t")],
        [copy("missing")],
        [copy("collection")],
        [copy("solo", "mine")],  # the deck being edited already has it
        [copy("shared", ready=["mine"]), copy("solo", "t")],
    ) == ["Shared", "Solo · Tivit", "Ready · Karn", "Ready · Karn", "Shared", "Solo · Tivit", "", "", "", ""]


def test_other_sections_point_at_the_hub() -> None:
    core = (ROOT / "web" / "js" / "00-core.js").read_text()
    assert "_hubPlaceInto(card, " in core and "_hubWhere(" in _fn("_hubPlaceInto")
    assert "_hubMissingHtml()" in (ROOT / "web" / "js" / "50-inventory.js").read_text()
    assert "_hubAddButton(deck.id)" in BUILD


def test_builder_labels_use_the_commander_unless_two_decks_share_it(tmp_path: Path) -> None:
    def deck(i: str, name: str, *commanders: str) -> dict[str, Any]:
        return {"deck_id": i, "name": name, "commanders": [{"name": c} for c in commanders]}

    decks = [deck("t", "Tivit Treasures (playtest)", "Tivit, Seller of Secrets"),
             deck("p", "Dogs", "Pako, Arcane Retriever", "Haldan, Avid Arcanist"),
             deck("a", "Urza one", "Urza, Chief Artificer"), deck("b", "Urza two", "Urza, Lord High Artificer"),
             deck("n", "No commander")]
    got = _node(tmp_path, _fn("_hubShortNames")
                + f"console.log(JSON.stringify(_hubShortNames({json.dumps(decks)})));")
    assert got == {"t": "Tivit", "p": "Pako & Haldan", "a": "Urza one", "b": "Urza two", "n": "No commander"}


def test_the_builder_counts_only_the_copies_the_hub_has(tmp_path: Path) -> None:
    cards = {
        "isl": {"copies": [{"place": "shared"}, {"place": "solo"}, {"place": "missing"}]},
        "sol": {"copies": [{"place": "shared"}]},
        "gone": {"copies": [{"place": "missing"}]},
    }
    got = _node(tmp_path, _fn("_hubInPool") + _fn("_hubHas")
                + f"console.log(JSON.stringify(_hubHas({json.dumps(cards)}, "
                "[['isl', 9], ['sol', 1], ['gone', 1], ['new', 1], [undefined, 1]])));")
    assert got == 3


def test_every_builder_list_shows_where_cards_are() -> None:
    assert BUILD.count("_hubWhereTag(") == 5
    assert "_hubLoadPool()" in (ROOT / "web" / "js" / "00-core.js").read_text()
