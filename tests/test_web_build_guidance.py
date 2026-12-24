"""Build, Cut, Compare and the deck page say what they mean without a second look."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
SRC = {p.name: p.read_text() for p in (WEB / "js").glob("*.js")}
BUILD = SRC["90-build.js"]


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    if src[max(0, start - 6) : start] == "async ":
        start -= 6
    return src[start : src.index("\n}\n", start) + 3]


def _line(src: str, name: str) -> str:
    start = src.index(f"const {name} ")
    return src[start : src.index("\n", start) + 1]


def _run(js: str) -> Any:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    pre = _fn(SRC["00-core.js"], "escapeHtml") + "const renderSymbols = (s) => s;\n"
    out = subprocess.run([node, "-e", pre + js], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_colour_bars_show_only_the_decks_colours() -> None:
    js = _fn(BUILD, "_renderColourBars") + """
let ci = ['U', 'B']; const _buildCI = () => ci;
const two = _renderColourBars({ U: 1, B: 3 }, { U: 10, B: 10, R: 5 });
ci = ['B']; console.log(JSON.stringify([two, _renderColourBars({ B: 9 }, { B: 9 })]));"""
    two, one = _run(js)
    assert "{U}" in two and "{B}" in two and "{R}" not in two
    assert "costs 25%" in two and "sources 50%" in two
    assert one == ""  # nothing to balance


def test_the_land_step_takes_lands_and_spell_lands_only() -> None:
    js = _fn(BUILD, "_isLandType") + _line(BUILD, "_playsAsLand") + """
console.log(JSON.stringify([
  { type_line: 'Land — Island' }, { type_line: 'Sorcery // Land', layout: 'modal_dfc' },
  { type_line: 'Legendary Artifact // Legendary Artifact Land', layout: 'transform' },
].map(_playsAsLand)));"""
    assert _run(js) == [True, True, False]


def test_like_your_deck_skips_full_roles_while_another_is_short() -> None:
    js = _fn(BUILD, "_onlyFullRoles") + """
let _buildAnalysis = { deltas: { ramp: 1, targeted_disrupt: 0, plan: -14 } };
const is = (...r) => _onlyFullRoles({ predicted_labels: r });
const short = [is('ramp'), is('ramp', 'plan'), is('plan'), is()];
_buildAnalysis = { deltas: { ramp: 1, plan: 0 } };
console.log(JSON.stringify([short, is('ramp')]));"""
    assert _run(js) == [[True, False, False, False], False]


def test_our_land_pick_moves_on_when_its_goal_is_met_and_never_yours() -> None:
    start = BUILD.index("const _LAND_GAP_FACETS")
    facets = BUILD[start : BUILD.index("};\n", start) + 3]
    js = facets + _fn(BUILD, "_advanceLandGap") + """
const _LAND_STEP = 5, _build = { step: 5 }, _buildLandSel = new Set(['dual']);
let _buildLandAuto = true, picks = 0, n = 11;
let _buildAnalysis = { lands: { categories: { dual: 11 } } };
const _buildLandMix = () => ({ dual: 12, fetch: 3, tri: 0, rainbow: 2, utility: 2, colorless: 3 });
const _pickLandGap = () => { picks++; }, _runBuildSearch = () => {}, buildPaneEl = { querySelector: () => null };
const log = []; const go = () => { _advanceLandGap(); log.push(picks); };
go(); _buildAnalysis.lands.categories.dual = 12; go(); _buildLandAuto = false; go();
console.log(JSON.stringify(log));"""
    assert _run(js) == [0, 1, 1]


def test_cut_names_what_it_cut_and_offers_land_only_when_lands_can_go() -> None:
    js = _line(BUILD, "_planCount") + _fn(BUILD, "_cutPlan") + _fn(BUILD, "_cutPanelHtml") + """
const _cutList = (c) => c.ranked, _dlSortSelect = () => '', _viewToggle = () => '';
const _cutRows = () => '', _cutRow = () => '', roleTags = String;
const done = _cutPanelHtml({ over: 0 }, new Set(), new Set(), [['Entomb', 1], ['Swamp', 2]]);
const cuts = { over: 1, flags: [], ranked: [{ name: 'Opt', reasons: [] }],
  slots: [{ slot: 'plan', count: 1, target: 0, cards: ['Opt'] }, { slot: 'land', count: 40, target: 40, cards: ['Swamp'] }] };
const even = _cutPanelHtml(cuts, new Set(), new Set());
cuts.ranked.push({ name: 'Swamp', reasons: [] });
console.log(JSON.stringify([done, even.includes('LAND'), _cutPanelHtml(cuts, new Set(), new Set()).includes('LAND')]));"""
    done, even, over = _run(js)
    assert "Cut Entomb, 2 Swamp." in done and "Undo 3 cuts" in done
    assert (even, over) == (False, True)


def test_a_role_raised_by_the_theme_says_so() -> None:
    src = SRC["20-deck-charts.js"]
    js = "const _DECK_LABEL_ORDER = ['ramp', 'targeted_disrupt'];" + _fn(src, "_deltaClass") + _fn(src, "_renderDeckSlots") + """
console.log(JSON.stringify(_renderDeckSlots({ counts: { ramp: 12, targeted_disrupt: 14 }, deltas: { ramp: 0, targeted_disrupt: 0 },
  targets: { ramp: 12, targeted_disrupt: 14 }, flexed: { targeted_disrupt: 12 } })));"""
    html = _run(js)
    assert html.count("on theme") == 1 and "+2 on theme" in html


def test_compare_leads_with_the_summary_and_uses_deck_names() -> None:
    src = SRC["30-compare.js"]
    fns = "".join(_fn(src, f) for f in (
        "_renderCompareCardList", "_renderCompareChangedQty", "_renderCompareShared",
        "_renderCompareDeltas", "renderCompare"))
    js = fns + """
const PRED_LABELS = ['ramp'], roleTags = () => '', compareResultEl = {};
const c = (name) => ({ id: name, name, qty: 1, predicted_labels: ['ramp'] });
renderCompare({ diff: { added: [c('Opt')], removed: [c('Duress')], shared: [c('Sol Ring')], changed_qty: [],
  counts_delta: { ramp: 1 }, curve_delta: {}, pips_delta: {} } }, ['Tivit', 'Krenko']);
console.log(JSON.stringify(compareResultEl.innerHTML));"""
    html = _run(js)
    order = [html.index(x) for x in ("Krenko against Tivit", "Roles", "Only in Tivit", "Duress",
                                     "Only in Krenko", "Opt", "In both (1)", "Sol Ring")]
    assert order == sorted(order)


def test_shared_cards_fold_and_link_their_decks() -> None:
    js = _fn(SRC["80-decks.js"], "_deckSharedHtml") + """
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const decks = ['a', 'b', 'c', 'd'].map((x) => ({ id: x, name: x.toUpperCase() }));
console.log(JSON.stringify([_deckSharedHtml([]), _deckSharedHtml([{ name: 'Skullclamp', owned: 1, decks }])]));"""
    none, some = _run(js)
    assert none == ""
    assert "<details" in some and "1 card other decks need too" in some
    assert "own 1" in some and "deck=a" in some and "deck=d" not in some and "+1" in some


@pytest.mark.parametrize(("yes", "kind", "sent"), [
    (True, "inventory", ["/api/uploads/7/download", "/api/inventory/sync/upload"]),
    (True, "wishlist", ["/api/uploads/7/download", "/api/wishlist/sync/upload"]),
    (False, "inventory", []),
])
def test_restore_asks_then_imports_the_stored_file(yes: bool, kind: str, sent: list[str]) -> None:
    js = _fn(SRC["70-settings.js"], "_restoreUpload") + f"""
const calls = [], File = class {{}}, window = {{ confirm: () => {json.dumps(yes)} }};
const fetch = async (u) => (calls.push(u), {{ ok: true, blob: async () => new Blob(['x']) }});
const _csvUploadForm = () => null, _runInventorySync = (s) => s(false), _runWishlistSync = (s) => s(false);
_restoreUpload({{ uploadRestore: '7', kind: '{kind}', name: 'a.csv', when: 'x' }}).then(() => console.log(JSON.stringify(calls)));"""
    assert _run(js) == sent


def test_a_creature_type_theme_reads_as_the_type() -> None:
    js = _line(BUILD, "_themeLabel") + "console.log(JSON.stringify([_themeLabel('typal-zombie'), _themeLabel('self-mill')]));"
    assert _run(js) == ["zombie", "self mill"]


def test_enter_in_the_colours_box_suggests() -> None:
    assert 'e.target.id === "buildCmdColors"' in BUILD
