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


def test_mark_draws_every_stroke_and_refuses_a_bad_colour(tmp_path: Path) -> None:
    html = _node(tmp_path, "const escapeHtml = (s) => String(s);\n"
                 + _fn("_hubSpotXY") + _fn("_hubStrokePath") + _fn("_hubHex") + _fn("_hubMark")
                 + "console.log(JSON.stringify(['|', '—', '(', ')'].map((stroke) => _hubMark("
                 "{ spot: 9, stroke, colour: { name: 'red', hex: '\"><x' } }))));")
    assert len({re.search(r' d="([^"]+)"', h).group(1) for h in html}) == 4
    assert all("<x" not in h and "red" in h for h in html)
    assert "9 |" in html[0] and "9 —" in html[1]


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


def test_switch_list_stacks_solo_and_nets_basics(tmp_path: Path) -> None:
    def item(name: str, action: str, place: str, copies: int = 1, basic: bool = False) -> Any:
        return {"name": name, "action": action, "place": place, "copies": copies, "basic": basic}

    items = [
        item("Out", "take_out", "shared"), item("Own", "take_out", "solo", 2),
        item("In", "add", "shared"), item("New", "add", "solo"),
        item("Island", "add", "shared", 3, True), item("Swamp", "take_out", "shared", 2, True),
        item("Held", "in_ready_deck", "shared"), item("Stay", "keep", "shared"),
        item("Plains", "keep", "shared", 4, True),
    ]
    got = _node(tmp_path, _fn("_hubSwitchPlan")
                + f"const p = _hubSwitchPlan({json.dumps(items)});"
                "console.log(JSON.stringify(Object.fromEntries(Object.entries(p)"
                ".map(([k, v]) => [k, v.map((i) => [i.name, i.copies])]))));")
    assert got == {
        "outShared": [["Out", 1]], "outSolo": [["Own", 2]],
        "addShared": [["In", 1]], "addSolo": [["New", 1]],
        "basics": [["Island", 3], ["Swamp", -2]],
        "ready": [["Held", 1]], "keep": [["Stay", 1], ["Plains", 4]],
    }


def test_cards_in_other_ready_decks_fold_into_one_line_per_deck(tmp_path: Path) -> None:
    items = [
        {"name": n, "copies": 1, "ready_decks": ids}
        for n, ids in (("Sol Ring", ["a"]), ("Opt", ["b"]), ("Duress", ["a"]))
    ]
    got = _node(tmp_path, "const escapeHtml = String; const _hubSorted = (c) => c;"
                + _fn("_hubFold") + _fn("_hubName") + _fn("_hubCardList") + _fn("_hubHeld")
                + f"const h = _hubHeld({json.dumps(items)}, {{ a: 'Karn', b: 'Tivit' }});"
                "console.log(JSON.stringify(h));")
    assert got.count("<details") == 2 and "checkbox" not in got
    assert got.count("In Karn") == got.count('data-fold="In Karn"') + 1 == 2
    assert 'In Karn <span class="chip-count">2</span>' in got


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


def test_hub_is_its_own_deep_linkable_section() -> None:
    bar = re.search(r'class="segments" data-section="decks"(.*?)</div>', INDEX, re.S).group(1)
    assert re.findall(r'data-tab="([a-z]+)"', bar) == ["decks", "build", "compare"]
    js = app_js()
    assert '_setTab("hub")' in js and "hub: hubPaneEl" in js and "hub: () => _hubLoad()" in js
    boot = js[js.index("function _bootFromUrl()"):]
    assert boot.index("_hubStateFromUrl(params)") < boot.index("_setTab(tab)")
    sync = js[js.index("function _syncUrl()"):]
    assert "_hubUrlSuffix()" in sync[: sync.index("\n}")]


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
    assert got == ["lbsw", "lswb", "wbsl", "lbsw", "lsbw"]


def test_a_to_do_row_sorts_by_the_marks_it_will_have(tmp_path: Path) -> None:
    rows = [{**CARDS[0], "result": []}, {**CARDS[1], "result": ["a", "b"]}]
    got = _node(tmp_path, _sorting() + f"const c = {json.dumps(rows)}, f = {json.dumps(FACTS)};"
                'console.log(JSON.stringify(_hubSorted(c, "marks", f).map((x) => x.oracle_id)));')
    assert got == ["b", "s"]


def test_sorted_to_do_rows_keep_their_own_tick_box() -> None:
    assert "_hubSorted(g.indices" in _fn("_hubRenderTodo")


def test_a_tick_row_keeps_the_name_button_out_of_its_label(tmp_path: Path) -> None:
    action = {"oracle_id": "s", "name": "Sol Ring", "copies": 1, "of": 1, "new_sleeve": False,
              "ready_decks": [], "marks": []}
    got = _node(tmp_path, "const escapeHtml = String; const _hubMark = () => '';"
                + _fn("_hubCopies") + _fn("_hubName") + _fn("_hubRow") + _fn("_hubActionRow")
                + f"console.log(JSON.stringify(_hubActionRow({json.dumps(action)}, 7, {{}})));")
    labels = re.findall(r"<label.*?</label>", got, re.S)
    assert labels and not any("<button" in label for label in labels)
    assert 'data-card="s"' in got and 'data-action="7"' in got and 'data-i="7"' in got


def test_search_finds_part_of_a_name_in_any_case(tmp_path: Path) -> None:
    cards = {o["oracle_id"]: {"name": o["name"]} for o in CARDS}
    got = _node(tmp_path, _fn("_hubHits") + f"const c = {json.dumps(cards)};"
                'console.log(JSON.stringify([_hubHits(c, " IN "), _hubHits(c, " ")]'
                ".map((h) => h.map((x) => x.oracle_id))));")
    assert got == [["s", "b"], []]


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


def test_the_outline_numbers_every_spot_like_the_frame_and_stresses_the_used(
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
    assert "<text" not in image
    assert outline.split(">")[0] == image.split(">")[0]


def test_full_neighbouring_spots_do_not_touch() -> None:
    scale = float(re.search(r'transform="scale\(([\d.]+)\)"', _fn("_hubDrawing")).group(1))
    halo = float(re.search(r"#hubCardFace \.hub-halo \{[^}]*stroke-width: ([\d.]+)", CSS).group(1))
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
    assert '_hubFace === "image"' in _fn("_hubPaintCard")
    assert 'id="hubCardDialog"' in INDEX and 'id="hubSearch"' in INDEX


def test_deck_ids_are_not_taken_for_cards_by_the_hover_preview() -> None:
    assert "data-id=" not in HUB
