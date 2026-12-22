"""F5 — the builder resolves the commander when it is set.

Static pins over web/js/*.js (app.js has no JS unit harness). An
unresolved name used to be accepted, ticked as done, and only fail two steps
later with recommendations that ignored the commander's colour identity.
"""

from __future__ import annotations

from pathlib import Path

from tests.web_assets import app_js

ROOT = Path(__file__).resolve().parent.parent
JS = app_js()


def _set_handler() -> str:
    start = JS.index("async function _setCommander(")
    return JS[start : JS.index("\n}\n", start)]


def test_enter_or_picking_a_suggestion_sets_the_commander() -> None:
    assert 'e.target.id === "buildCmdInput") _setCommander(e.target.value)' in JS
    step = JS[JS.index("function _renderBuildStep1(") :]
    step = step[: step.index("\n}\n")]
    assert "    _setCommander);" in step
    assert "buildSetCmd" not in JS


def test_setting_the_commander_checks_for_a_saved_deck() -> None:
    assert "_checkBuildDrift()" in _set_handler()


def test_set_commander_resolves_via_fuzzy_lookup() -> None:
    assert "/cards/named?fuzzy=" in _set_handler()


def test_failed_resolution_shows_inline_error_and_keeps_old_commander() -> None:
    h = _set_handler()
    assert "_cmdError(`" in h and "return;" in h
    # The commander is only assigned from the resolved card, never the raw text.
    assert "_build.commander = v" not in h
    assert "card.name" in h


def test_step1_markup_has_the_error_slot() -> None:
    assert 'id="buildCmdError"' in JS


def test_search_filters_colourless_commander_to_colourless_cards() -> None:
    """Empty identity means colourless: push `id<=c`, not skip the filter."""
    start = JS.index("async function _runBuildSearch")
    body = JS[start : JS.index("const slotChk", start)]
    assert 'id<=c"' in body
    assert "if (ci) parts.push" not in body


def test_slot_steps_lean_on_the_scoreboard() -> None:
    """The slot boxes above already show "ramp 2 / 12 -10"; a goal line repeated it."""
    assert "_buildSlotGoalsHtml" not in JS and "_refreshSlotGoals" not in JS
    assert "Happy with it?" not in JS


def _load_saved_deck() -> str:
    start = JS.index("async function _loadSavedDeck")
    return JS[start : JS.index("function _renderBuild", start)]


def test_saved_deck_load_uses_stored_commander_and_no_duplicate() -> None:
    h = _load_saved_deck()
    assert "meta.commander" in h  # fetched, so the step-1 picker gets it too
    # Commander slot is decremented out of the main deck, never double-counted.
    assert "_pullCommanderFromDeck()" in h


def test_saved_deck_load_carries_sideboard() -> None:
    h = _load_saved_deck()
    assert "_build.sideboard[r.name]" in h
    assert 'r.section === "sideboard") continue' not in h
    dl = JS[JS.index("function _buildDecklist") : JS.index("function _buildCount")]
    assert '"Sideboard"' in dl


def test_commander_never_also_counts_in_the_99() -> None:
    """A pasted list naming the commander, then Set commander, counted it twice
    and left an un-removable second copy. Every path that sets the commander
    or replaces the deck pulls one copy out of the 99."""
    h = JS[JS.index("function _pullCommanderFromDeck") :]
    h = h[: h.index("\n}\n")]
    assert "toLowerCase()" in h  # pasted casing need not match the canonical name
    assert "_pullCommanderFromDeck()" in _set_handler()
    use = JS[JS.index("const useCmd = e.target.closest") : JS.index("#buildLoadPaste")]
    assert "_setCommander(" in use
    paste = JS[JS.index('e.target.closest("#buildLoadPaste")') : JS.index("#buildLoadDeckBtn")]
    assert "_pullCommanderFromDeck()" in paste
    assert "_pullCommanderFromDeck()" in _load_saved_deck()
    restore = JS[JS.index("function _loadBuild") : JS.index("function _saveBuild")]
    assert "_pullCommanderFromDeck" in restore  # heals builds already saved doubled
