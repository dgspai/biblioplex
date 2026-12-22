"""Build wizard Cut step: free cuts, slot surplus and ranked suggestions."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _const(src: str, name: str) -> str:
    start = src.index(f"const {name} ")
    return src[start : src.index(";\n", start) + 2]


CUTS = {
    "over": 3,
    "flags": [
        {"name": "Junk Diver", "reason": "over_max_copies", "detail": "5 copies, max 1", "cut": 4},
        {"name": "Command Tower", "reason": "no_usable_mana", "detail": "x", "cut": 1},
    ],
    "slots": [
        {"slot": "ramp", "count": 16, "target": 12, "cards": ["Sol Ring", "Mind Stone"]},
        {"slot": "plan", "count": 29, "target": 30, "cards": ["Wincon"]},
    ],
    "ranked": [
        {"name": f"Card {i}", "score": 10 - i,
         "reasons": [{"code": "not_owned", "text": "not owned", "weight": 2},
                     {"code": "combo", "text": "combo piece", "weight": -5}]}
        for i in range(30)
    ],
}


META = {
    "card 0": {"id": "id-0", "imgs": ["https://img/0.jpg"], "cmc": 5, "usd": "0.10"},
    "card 1": {"id": "id-1", "cmc": 1, "usd": "9.00"},
}


def _sort_src() -> str:
    start = BUILD.index("const _byName ")
    return BUILD[start : BUILD.index("\n}\n", BUILD.index("function _dlSortSelect(")) + 3]


def _render(
    tmp_path: Path, cuts: object, slot: str | list[str] | None = None, view: str = "list", sort: str = "score",
    undo: list[list[object]] | None = None,
) -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    sel = [slot] if isinstance(slot, str) else slot or []
    inc = [x for x in sel if not x.startswith("-")]
    exc = [x[1:] for x in sel if x.startswith("-")]
    script = tmp_path / "cuts.js"
    script.write_text(
        _fn(CORE, "escapeHtml")
        + _const(CORE, "PRED_LABELS")
        + _const(CORE, "_ROLE_CODE")
        + _fn(CORE, "roleTags")
        + f"const _buildPrefs = {{dlView: {json.dumps(view)}, cutSort: {json.dumps(sort)}}};\n"
        + _sort_src()
        + f"const _cardMetaCache = {json.dumps(META)};\n"
        + _fn(BUILD, "_viewToggle")
        + _fn(BUILD, "_stackCard")
        + _const(BUILD, "_CUT_FLAG_LABEL")
        + _fn(BUILD, "_cutVs")
        + _fn(BUILD, "_cutRow")
        + _fn(BUILD, "_cutRows")
        + _fn(BUILD, "_cutList")
        + _fn(BUILD, "_cutPlan")
        + _const(BUILD, "_planCount")
        + _fn(BUILD, "_cutPanelHtml")
        + f"process.stdout.write(_cutPanelHtml({json.dumps(cuts)}, new Set({json.dumps(inc)}), new Set({json.dumps(exc)}), {json.dumps(undo)}));\n"
    )
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_free_cut_removes_all_extra_copies_at_once(tmp_path: Path) -> None:
    html = _render(tmp_path, CUTS)
    assert 'data-build-cut="Junk Diver" data-n="4"' in html
    assert "−4" in html
    assert "no usable mana" in html


def test_surplus_is_a_filter_chip_not_a_card_list(tmp_path: Path) -> None:
    html = _render(tmp_path, CUTS)
    assert 'data-build-cut-slot="ramp" aria-pressed="false"' in html
    assert "16 / 12" in html and "RAMP" in html
    assert "Mind Stone" not in html  # surplus cards only show when filtered


def test_every_role_gets_a_chip_under_target_ones_muted(tmp_path: Path) -> None:
    html = _render(tmp_path, CUTS)
    assert 'class="chip" data-build-cut-slot="ramp"' in html
    assert 'class="chip cut-slot-under" data-build-cut-slot="plan"' in html
    assert "29 / 30" in html


def test_slot_filter_lists_only_that_slots_cards_uncapped(tmp_path: Path) -> None:
    cuts = {**CUTS, "ranked": [*CUTS["ranked"], {"name": "Mind Stone", "score": -1, "reasons": []}]}
    html = _render(tmp_path, cuts, "ramp")
    assert 'aria-pressed="true"' in html
    assert 'data-build-cut="Mind Stone" data-n="1"' in html
    assert "Card 0" not in html


def test_excluded_slot_lists_every_other_card(tmp_path: Path) -> None:
    """Second tap on a slot chip: the ranked cards that are NOT in that slot."""
    cuts = {**CUTS, "ranked": [*CUTS["ranked"], {"name": "Mind Stone", "score": -1, "reasons": []}]}
    html = _render(tmp_path, cuts, "-ramp")
    assert 'chip not" data-build-cut-slot="ramp" aria-pressed="true"' in html
    assert 'data-build-cut="Card 0"' in html
    assert 'data-build-cut="Mind Stone"' not in html


def _multi_cuts() -> dict:
    return {**CUTS, "slots": [*CUTS["slots"], {"slot": "card_advantage", "count": 12, "target": 12, "cards": ["Card 1"]}],
            "ranked": [*CUTS["ranked"], {"name": "Mind Stone", "score": -1, "reasons": []}]}


def test_several_slots_can_be_excluded_at_once(tmp_path: Path) -> None:
    html = _render(tmp_path, _multi_cuts(), ["-ramp", "-card_advantage"])
    assert html.count(' not" data-build-cut-slot=') == 2
    assert 'data-build-cut="Mind Stone"' not in html and 'data-build-cut="Card 1"' not in html
    assert 'data-build-cut="Card 0"' in html


def test_included_slots_are_or_ed(tmp_path: Path) -> None:
    html = _render(tmp_path, _multi_cuts(), ["ramp", "card_advantage"])
    assert 'data-build-cut="Mind Stone"' in html and 'data-build-cut="Card 1"' in html
    assert 'data-build-cut="Card 0"' not in html


def test_ranked_lists_every_card_with_visible_reason_chips(tmp_path: Path) -> None:
    html = _render(tmp_path, CUTS)
    assert "3 to cut" in html
    assert "Card 0" in html and "not owned" in html and "combo piece" in html
    assert 'class="cut-why keep"' in html  # protective reasons read differently
    # Any card can be cut from here, not just the top few (no hover-only ×).
    assert 'data-build-cut="Card 29"' in html


def test_nothing_to_cut_says_so(tmp_path: Path) -> None:
    html = _render(tmp_path, {"over": 0, "flags": [], "slots": [], "ranked": []})
    assert html == '<p class="empty">Nothing to cut.</p>'
    # The decklist sits right beside it; the step used to repeat all 100 cards.
    assert "_dlTypeGroups" not in _fn(BUILD, "_renderBuildCutStep")


def test_one_tap_cuts_down_to_100_free_cuts_first(tmp_path: Path) -> None:
    cuts = {**CUTS, "over": 8}  # 5 free copies, then the 3 top suggestions
    assert "data-build-cut-all>Cut top 8<" in _render(tmp_path, cuts)
    # A filter narrows what it cuts to what is shown.
    assert "data-build-cut-all>Cut top 5<" in _render(tmp_path, cuts, "ramp")


def test_one_tap_cut_can_be_undone(tmp_path: Path) -> None:
    done = {"over": 0, "flags": [], "slots": [], "ranked": []}
    html = _render(tmp_path, done, undo=[["Junk Diver", 4], ["Card 0", 1]])
    assert "data-build-cut-undo>Undo 5 cuts<" in html
    undo = BUILD[BUILD.index('closest("[data-build-cut-undo]")') :][:300]
    assert "(_build.deck[name] || 0) + n" in undo  # keeps whatever was added since
    assert "_buildLastCut = null" in _fn(BUILD, "_renderBuildStep")


def test_list_rows_carry_the_card_id_for_the_hover_preview(tmp_path: Path) -> None:
    html = _render(tmp_path, CUTS)
    assert 'class="cut-row" data-id="id-0"' in html


def test_cut_list_offers_the_deck_view_toggle(tmp_path: Path) -> None:
    assert 'data-build-view="dlView"' in _render(tmp_path, CUTS)


def test_stack_view_shows_cut_suggestions_as_card_images(tmp_path: Path) -> None:
    html = _render(tmp_path, CUTS, view="stack")
    assert '<div class="build-stacks cut-stacks">' in html
    assert 'src="https://img/0.jpg"' in html
    assert 'data-build-cut="Card 0" data-n="1"' in html  # the cut control survives
    assert "combo piece" in html  # and so do the reasons


def test_cut_list_defaults_to_cut_score_order(tmp_path: Path) -> None:
    html = _render(tmp_path, CUTS)
    assert html.index("Card 0") < html.index("Card 1")
    assert 'data-build-cut-sort' in html and '<option value="score" selected>' in html


def test_cut_list_sort_reorders_the_suggestions(tmp_path: Path) -> None:
    by_mv = _render(tmp_path, CUTS, sort="cmc")
    assert by_mv.index('data-build-cut="Card 1"') < by_mv.index('data-build-cut="Card 0"')
    assert 'data-build-cut="Card 29"' in by_mv  # every card, just reordered
    by_price = _render(tmp_path, CUTS, sort="usd")
    assert by_price.index('data-build-cut="Card 1"') < by_price.index('data-build-cut="Card 0"')


def test_deck_row_remove_is_visible_without_hover() -> None:
    css = (ROOT / "web" / "style.css").read_text()
    i = css.index("@media (hover: none)")
    assert ".build-dl-rm" in css[i : css.index("}", css.index("{", i) + 1) + 2]


def test_ranked_row_names_its_kept_alternatives(tmp_path: Path) -> None:
    ranked = [
        {"name": "Card 0", "score": 3, "reasons": [],
         "vs": [{"name": "Card 1", "why": "staple"}, {"name": "Card 2", "why": ""}]},
    ]
    html = _render(tmp_path, {**CUTS, "ranked": ranked})
    vs = html[html.index('class="cut-vs"') :]
    assert vs.index("Card 1") < vs.index("staple") < vs.index("Card 2")
    assert 'class="cut-vs-name" data-id="id-1"' in vs  # tap opens it, hover previews it
    assert "Card 2 ·" not in vs  # no edge, no separator
    assert vs.count('class="cut-vs-alt"') == 2  # each alternative wraps as one piece


def test_rows_without_alternatives_have_no_vs_line(tmp_path: Path) -> None:
    assert "cut-vs" not in _render(tmp_path, CUTS)


def test_vs_word_stays_with_the_first_alternative(tmp_path: Path) -> None:
    ranked = [{"name": "Card 0", "score": 3, "reasons": [], "vs": [{"name": "Card 1", "why": "x"}]}]
    html = _render(tmp_path, {**CUTS, "ranked": ranked})
    assert '<span class="cut-vs"><span class="cut-vs-alt">vs <span class="cut-vs-name"' in html


def test_comma_ends_the_previous_alternative(tmp_path: Path) -> None:
    ranked = [{"name": "Card 0", "score": 3, "reasons": [],
               "vs": [{"name": "Card 1", "why": "x"}, {"name": "Card 2", "why": "y"}]}]
    html = _render(tmp_path, {**CUTS, "ranked": ranked})
    assert "· x,</span> <span class=\"cut-vs-alt\"><span class=\"cut-vs-name\"" in html
    assert "· y</span></span>" in html  # no trailing comma


def test_the_land_slot_has_a_visible_label(tmp_path: Path) -> None:
    slot = {"slot": "land", "count": 42, "target": 38, "cards": ["Card 0"]}
    assert "LAND 42 / 38" in _render(tmp_path, {**CUTS, "slots": [slot]})
