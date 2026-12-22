"""Build recommendations: card-type chips filter like the theme chips."""

from __future__ import annotations

from pathlib import Path

BUILD = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    body = BUILD[BUILD.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_type_chips_render_with_deck_counts() -> None:
    body = _fn("_renderTypeChips")
    assert "buildTypeChips" in body and "data-build-type" in body
    assert "_buildTypeSel" in body and "chip-count" in body


def test_selected_types_are_or_ed_into_the_search() -> None:
    body = _fn("_runBuildSearch")
    assert "_buildTypeSel" in body and "t:" in body
    # Hidden on type-slot steps (land), so it must not filter there either.
    assert '!slotPred.startsWith("t:") && _fChips(_buildSel(_buildTypeSel' in body


def test_type_chip_click_toggles_and_searches() -> None:
    handler = BUILD[BUILD.index('closest("[data-build-type]")') :]
    handler = handler[: handler.index("return;")]
    assert "_buildTypeSel" in handler and "_runBuildSearch" in handler


def test_reset_clears_type_selection() -> None:
    assert "_resetFocus()" in _fn("_resetBuild")
    reset = _fn("_resetFocus")
    for s in ("_buildTypeSel", "_buildOtagSel"):
        assert f"{s} = new Set()" in reset


def test_chips_include_then_exclude() -> None:
    """Off -> include -> exclude -> off; excluded chips reach the query as `-term`."""
    body = _fn("_runBuildSearch")
    assert "_fChips(_buildSel(_buildOtagSel, _buildOtagNot)" in body
    assert "_fChips(_buildSel(_buildTypeSel, _buildTypeNot)" in body


def test_chip_taps_cycle() -> None:
    for attr in ("[data-build-type]", "[data-build-otag]", "[data-land-facet]"):
        handler = BUILD[BUILD.index(f'closest("{attr}")') :]
        handler = handler[: handler.index("return;")]
        assert "_cycleSel(" in handler


def test_land_facets_negate_per_group() -> None:
    body = _fn("_landFacetQuery")
    assert "_buildSel(_buildLandSel, _buildLandNot)" in body and "_fChips(" in body


def test_cut_slot_second_tap_shows_the_rest() -> None:
    handler = BUILD[BUILD.index('closest("[data-build-cut-slot]")') :]
    handler = handler[: handler.index("return;")]
    assert "_cycleSel(_buildCutInc, _buildCutNot" in handler


def test_focus_resets_when_the_step_changes() -> None:
    """A theme picked on one step silently narrowed every later step's search."""
    body = _fn("_renderBuildStep")
    assert "if (entering) {" in body and "_clearFocusSel();" in body
    clear = _fn("_clearFocusSel")
    for name in ("_buildOtagSel", "_buildTypeSel", "_buildOtagNot", "_buildTypeNot"):
        assert name in clear
