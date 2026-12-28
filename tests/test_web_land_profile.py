"""Land profile in the UI: labels, the land build step, and the deck manabase line."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
CORE = (WEB / "js" / "00-core.js").read_text()
BUILD = (WEB / "js" / "90-build.js").read_text()
DECKS = (WEB / "js" / "80-decks.js").read_text()


def _fn(src: str, name: str) -> str:
    body = src[src.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_land_tags_are_visible_text() -> None:
    body = _fn(CORE, "landTags")
    assert "land-tag" in body and "title=" not in body  # no tooltip-only info


def test_card_detail_shows_land_tags() -> None:
    assert "landTags(card.land_profile)" in _fn(CORE, "renderDetail")


def test_build_rows_fetch_and_show_land_profile() -> None:
    assert "land_profile" in BUILD[BUILD.index("const _BUILD_LIST_PROJ") :][:200]
    rows = _fn(BUILD, "_buildCardRows")
    assert rows.count("_cardTags(c)") == 2 and "landTags(" in _fn(BUILD, "_cardTags")  # list and stack views


def test_land_step_reuses_the_recommendations_panel() -> None:
    step = _fn(BUILD, "_renderBuildStep6")
    assert '_buildSearchPanelHtml("t:land", true)' in step
    assert "_landFacetChipsHtml()" in step
    assert "Swap in a nonbasic" not in step and "/decks/manabase" not in step


def test_land_recommendations_offer_swap_next_to_add() -> None:
    rows = _fn(BUILD, "_buildCardRows")
    assert "_swapBtn(" in rows
    swap = _fn(BUILD, "_swapBtn")
    assert "_LAND_STEP" in swap and "_BASIC_NAMES" in swap
    assert "data-build-swap=" in swap and "data-build-swap-produces=" in swap
    assert "produced_mana" in BUILD[BUILD.index("const _BUILD_LIST_PROJ") :][:200]
    assert "_buildSwapRows" not in BUILD and "_buildSwapCards" not in BUILD


def test_land_facets_filter_the_search() -> None:
    assert "_landFacetQuery()" in _fn(BUILD, "_runBuildSearch")
    assert "land:${" in _fn(BUILD, "_landFacetQuery")
    assert "_landFacetChip" in _fn(BUILD, "_landFacetChipsHtml") and "data-land-facet=" in BUILD


def test_land_step_goal_line_uses_the_manabase_summary() -> None:
    assert "_buildLandGoalsHtml()" in _fn(BUILD, "_renderBuildStep6")
    assert "_buildAnalysis.lands" in _fn(BUILD, "_buildLandGoalsHtml")


def test_deck_stats_show_manabase() -> None:
    assert "_renderLandSummary(a.lands)" in _fn(DECKS, "_renderDeckStats")


def test_rows_with_role_tags_do_not_repeat_roles_as_land_chips() -> None:
    assert "landTags(c.land_profile, false)" in _fn(BUILD, "_cardTags")


def test_land_step_groups_lands_by_colours_like_card_types() -> None:
    assert "_LAND_GROUPS" in BUILD[BUILD.index("const _DECK_TYPE_ORDER") :][:300]
    bucket = _fn(BUILD, "_landBucket")
    assert "_LAND_STEP" in bucket and ".colors" in bucket and ".etb" not in bucket
    for label in ("5-color", "2-color", "Colorless", "No-mana"):
        assert f'"{label}' in BUILD
    assert "_landBucket(" in _fn(BUILD, "_dlTypeGroups")
    assert "_landBucket(" in _fn(BUILD, "_buildCardRows")


def test_fetch_lands_get_their_own_group_and_label() -> None:
    assert "fetch:" in CORE[CORE.index("const _LAND_UTIL_LABEL") :][:200]
    bucket = _fn(BUILD, "_landBucket")
    assert '"fetch"' in bucket and "Fetch lands" in BUILD
    order = BUILD[BUILD.index("const _LAND_GROUPS") :][:200]
    assert '["Fetch", ...' in order  # fetches lead the land groups


def test_land_facets_offer_fetch() -> None:
    # One list, shared by the land step and the filter popup (07-filter.js).
    shared = (WEB / "js" / "07-filter.js").read_text()
    assert "fetch" in shared[shared.index("const _LAND_FACETS") :][:800]
    assert "const _LAND_FACETS" not in BUILD


def test_land_target_comes_from_analyze() -> None:
    # One formula, server-side (decklist/evaluate.land_target); every view reads it.
    assert "land_target" in _fn(BUILD, "_buildLandTarget")
    decks = (WEB / "js" / "80-decks.js").read_text()
    assert "a.land_target" in decks
    for src in (BUILD, decks):
        assert "/ 38" not in src and "38 - lands" not in src


def test_land_mix_targets_by_colour_count() -> None:
    mix = BUILD[BUILD.index("const _LAND_MIX") :][:700]
    for n in range(1, 6):
        assert f"{n}: {{" in mix
    assert "_TAPLAND_CAP = 6" in BUILD
    goals = _fn(BUILD, "_buildLandGoalsHtml")
    assert "categories" in goals and "taplands" in goals and "mdfc" in goals


def test_land_step_opens_on_the_biggest_gap() -> None:
    gap = _fn(BUILD, "_buildLandGapFacets")
    assert "_LAND_GAP_FACETS" in gap and "_TAPLAND_CAP" in gap
    step = _fn(BUILD, "_renderBuildStep6")
    assert "_pickLandGap()" in step
    assert "_buildLandGapFacets(" in _fn(BUILD, "_pickLandGap")


CSS = (WEB / "style.css").read_text()


def test_list_rows_wrap_so_controls_stay_on_screen() -> None:
    rule = CSS[CSS.index(".build-cards li {") :][:200]
    assert "flex-wrap: wrap" in rule
    assert '"⇄ swap"' in _fn(BUILD, "_swapBtn")


def test_scoreboard_land_tile_uses_the_land_target() -> None:
    board = _fn(BUILD, "_renderBuildScoreboard")
    assert "land: _buildLandTarget()" in board


def test_stack_buttons_are_tappable() -> None:
    rule = CSS[CSS.index(".build-stack-qty, .build-stack-ctl button {") :][:300]
    assert "min-height: 28px" in rule and "min-width: 28px" in rule


def test_colourless_decks_get_no_colour_bars() -> None:
    assert "if (_colourless()) return;" in _fn(BUILD, "_renderLandColours")
    assert "sources ? `" in _fn(BUILD, "_renderReviewSummary")


def test_the_first_tap_on_a_pick_of_ours_clears_it() -> None:
    tap = BUILD[BUILD.index('const facet = e.target.closest("[data-land-facet]")') :][:600]
    assert "if (!_buildLandAuto || !_buildLandSel.delete(f)) _cycleSel(" in tap
    assert tap.index("_cycleSel(") < tap.index("_buildLandAuto = false")


def test_one_colour_lands_read_the_same_in_the_goal_and_the_chip() -> None:
    assert "_landKind(k)" in _fn(BUILD, "_buildLandGoalsHtml")
    assert "_landKind(k)" in _fn(DECKS, "_renderLandSummary")
    assert 'utility: ["mono"]' in BUILD
