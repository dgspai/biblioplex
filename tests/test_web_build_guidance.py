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
    js = facets + "const _buildLandDry = new Set();" + _fn(BUILD, "_advanceLandGap") + """
const _LAND_STEP = 5, _build = { step: 5 }, _buildLandSel = new Set(['dual']);
let _buildLandAuto = true, picks = 0, n = 11;
let _buildAnalysis = { lands: { categories: { dual: 11 } } };
const _buildLandMix = () => ({ dual: 12, fetch: 3, tri: 0, rainbow: 2, utility: 2, colorless: 3 });
const _repickLandGap = () => { picks++; }, _runBuildSearch = () => {}, buildPaneEl = { querySelector: () => null };
const log = []; const go = () => { _advanceLandGap(); log.push(picks); };
go(); _buildAnalysis.lands.categories.dual = 12; go(); _buildLandAuto = false; go();
_buildLandAuto = true; _buildAnalysis.lands.categories.dual = 0; _advanceLandGap(true); log.push(picks);
console.log(JSON.stringify([log, [..._buildLandDry]]));"""
    assert _run(js) == [[0, 1, 1, 2], ["dual"]]
    assert _fn(BUILD, "_runBuildSearch").count("_advanceLandGap(true)") == 3
    assert "!_buildLandDry.has(k)" in _fn(BUILD, "_buildLandGapFacets")


def test_cut_names_what_it_cut_and_always_offers_the_land_chip() -> None:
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
    assert (even, over) == (True, True)


def test_a_role_box_shows_its_count_against_a_fixed_target() -> None:
    src = SRC["20-deck-charts.js"]
    js = "const _DECK_LABEL_ORDER = ['ramp'];" + _fn(src, "_deltaClass") + _fn(src, "_renderDeckSlots") + """
console.log(JSON.stringify(_renderDeckSlots({ counts: { ramp: 24 }, deltas: { ramp: 12 }, targets: { ramp: 12 } })));"""
    html = _run(js)
    assert "24 / 12" in html and "+12" in html and "on theme" not in html
    classes = _run(_fn(src, "_deltaClass") + "console.log(JSON.stringify([-1, 0, 2, 5].map(_deltaClass)));")
    assert classes == ["under", "zero", "over", "far"]


def test_a_few_missing_cards_are_named_on_review() -> None:
    js = _fn(BUILD, "_missingText") + """
const m = (...names) => names.map((name) => ({ name }));
console.log(JSON.stringify([_missingText(1, m('Opt')), _missingText(4, m('a', 'b', 'c', 'd')), _missingText(0, [])]));"""
    assert _run(js) == ["missing Opt", "4 missing", "0 missing"]


def test_the_hub_filter_is_there_only_with_a_pool() -> None:
    assert '"bsHubOpt"${_hubHasDecks() ? "" : " hidden"}' in BUILD
    assert '_hubHasDecks() && $("#bsHub")' in _fn(BUILD, "_runBuildSearch")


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


def test_shared_cards_group_by_deck_worst_first() -> None:
    js = _fn(SRC["80-decks.js"], "_deckSharedHtml") + """
const deck = (x) => ({ id: x, name: x.toUpperCase() });
const card = (name, owned, ...ids) => ({ name, owned, decks: ids.map(deck) });
console.log(JSON.stringify([_deckSharedHtml([]), _deckSharedHtml([card('Two copies', 2, 'a')]),
  _deckSharedHtml([card('Skullclamp', 1, 'a', 'b', 'c', 'd'), card('Opt', 1, 'b')])]));"""
    none, spare, some = _run(js)
    assert none == "" and spare == ""
    assert some.index("B <span") < some.index("A <span") < some.index("1 more") < some.index("D <span")
    assert "Skullclamp, Opt" in some and "deck=b" in some


def test_a_saved_build_can_be_replaced_without_asking() -> None:
    js = _fn(BUILD, "_buildAsSaved") + """
let _build = { deck: { Opt: 1, Sol: 1 }, sideboard: {}, bracket: null };
const _buildCmdNames = () => ['Tivit'], _themes = () => [];
const saved = _buildAsSaved();
_build = { deck: { Sol: 1, Opt: 1, Gone: 0 } };
const same = _buildAsSaved() === saved;
_build.deck.Opt = 2;
console.log(JSON.stringify([same, _buildAsSaved() === saved]));"""
    assert _run(js) == [True, False]
    load = _fn(BUILD, "_loadSavedDeck")
    assert "_build.savedAs !== _buildAsSaved()" in load and BUILD.count("_build.savedAs = _buildAsSaved()") == 3


def test_adding_basics_says_how_many_lands_it_leaves() -> None:
    js = _fn(BUILD, "_fillBasicsHtml") + """
let need = 17, have = 10;
const _basicsNeed = () => need, _pipBasicAllocation = (n) => ({ Island: n });
const _buildLandTarget = () => 36, _buildLandsHave = () => have, plural = (n, w) => `${n} ${w}s`;
const first = _fillBasicsHtml(); need = 9; have = 27;
console.log(JSON.stringify([first, _fillBasicsHtml()]));"""
    first, second = _run(js)
    assert "Add 17 Island · 9 lands left<" in first and "Add 9 Island<" in second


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


def test_lands_at_target_wait_behind_the_land_chip() -> None:
    js = _fn(BUILD, "_cutList") + """
const _buildPrefs = { cutSort: 'cmc' }, _DL_SORT = {};
const cuts = (n) => ({ ranked: [{ name: 'Opt' }, { name: 'Swamp' }], slots: [{ slot: 'land', count: n, target: 36, cards: ['Swamp'] }] });
const names = (n, inc = []) => _cutList(cuts(n), new Set(inc), new Set()).map((c) => c.name);
console.log(JSON.stringify([names(36), names(36, ['land']), names(37)]));"""
    assert _run(js) == [["Opt"], ["Swamp"], ["Opt", "Swamp"]]


def test_a_combo_adds_all_its_missing_pieces_at_once() -> None:
    js = _fn(BUILD, "_comboAddBtn") + """
const _addBtn = (n) => `one ${n}`, _build = { deck: { 'Pili-Pala': 1 } };
console.log(JSON.stringify([['X'], ['A', 'B'], ['Pili-Pala', 'B'], ['Pili-Pala', 'Pili-Pala'], []].map(_comboAddBtn)));"""
    one, two, left, done, none = _run(js)
    assert none == "" and one == "one X" and "+ add 2" in two
    assert left == "one B"
    assert "disabled" in done


def test_a_typed_search_is_never_narrowed_by_full_roles() -> None:
    assert '!slotPred && !q && s.key === "similar"' in _fn(BUILD, "_runBuildSearch")


def test_role_steps_list_spells_and_can_split_two_roles() -> None:
    assert "(-t:land or is:mdfc)" in _fn(BUILD, "_renderBuildStepSlots")
    chips = _fn(BUILD, "_renderTypeChips") + _fn(BUILD, "_selClass") if "function _selClass(" in BUILD else _fn(BUILD, "_renderTypeChips") + _line(BUILD, "_selClass")
    js = chips + """
const el = {}, $ = () => el, _cardMetaCache = {}, _BUILD_TYPES = ['instant', 'land'], _buildAnalysis = { counts: { mass_disrupt: 4 } };
const BUILD_STEP_SLOTS = { 3: ['ramp'], 4: ['targeted_disrupt', 'mass_disrupt'] }, _build = { step: 4, deck: {} };
const [_buildRoleSel, _buildRoleNot, _buildTypeSel, _buildTypeNot] = [0, 0, 0, 0].map(() => new Set());
_renderTypeChips(); const two = el.innerHTML; _build.step = 3; _renderTypeChips();
console.log(JSON.stringify([two, el.innerHTML]));"""
    two, one = _run(js)
    assert 'data-build-role="mass_disrupt">mass disrupt <span class="chip-count">4<' in two
    assert "data-build-role" not in one and 'data-build-type="land"' not in one
    assert "_buildRoleSel" in _fn(BUILD, "_clearFocusSel") and "_buildRoleSel" in _fn(BUILD, "_runBuildSearch")


def test_the_commander_step_shows_its_owned_combos() -> None:
    assert 'id="buildCmdCombos"' in _fn(BUILD, "_renderBuildStep1")
    combos = _fn(BUILD, "_renderCmdCombos")
    assert "true, 2)" in combos and "_combosWanted()" in combos


def test_combo_filters_apply_at_once() -> None:
    src = SRC["40-combos.js"]
    assert "for (const el of [combosOwnedEl, combosSortEl])" in src and "requestSubmit()" in src
    assert "|| names[0] || typed" in src
