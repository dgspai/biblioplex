"""Build: what is on screen follows the deck, and phones start at the suggestions."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
BUILD = (WEB / "js" / "90-build.js").read_text()
CORE = (WEB / "js" / "00-core.js").read_text()
CSS = (WEB / "style.css").read_text()


def _fn(name: str, src: str = BUILD) -> str:
    body = src[src.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_adding_a_card_refreshes_type_counts_and_the_colour_chart() -> None:
    analyze = _fn("_buildAnalyze")
    assert analyze.index("await _renderDeckPanel()") < analyze.index("_renderTypeChips()")
    assert "_renderLandColours()" in _fn("_refreshLandGoals")


def test_saving_clears_the_newer_version_banner() -> None:
    for sel in ("#buildSaveDeck", "#buildSaveVersion"):
        handler = BUILD[BUILD.index(f'closest("{sel}")') :]
        assert "_showDrift(null)" in handler[: handler.index("return;\n  }")]
    assert "el.hidden = !_buildDriftDeck" in _fn("_showDrift")


def test_typing_or_leaving_the_role_drops_only_the_facets_we_picked() -> None:
    assert BUILD.count("_dropAutoFacets();") == 2
    drop = _fn("_dropAutoFacets")
    assert "if (!_buildLandAuto) return;" in drop and "_clearLandFacets()" in drop
    facet = BUILD[BUILD.index('closest("[data-land-facet]")') :]
    assert "_buildLandAuto = false" in facet[: facet.index("return;")]


def test_lands_show_no_role() -> None:
    tags = _fn("_cardTags")
    assert "_isLandType(" in tags and "? landTags(c.land_profile)" in tags


def test_phone_scoreboard_is_one_line_until_tapped() -> None:
    assert "data-build-score" in _fn("_renderBuildScoreboard")
    phone = CSS[CSS.index(".build-sidenav { flex-direction: row;") :]
    assert "#buildScoreboard:not(.open) > :not(.build-score-line) { display: none; }" in phone


def test_card_detail_lists_the_saved_decks_holding_the_card() -> None:
    assert "loadDecksInto(card.oracle_id" in _fn("renderDetail", CORE)
    assert "/decks?card=" in _fn("loadDecksInto", CORE)
