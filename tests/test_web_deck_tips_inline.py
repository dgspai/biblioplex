"""Deck view: the guide's tips sit under the scoreboard; no second Evaluation section."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DECKS = (ROOT / "web" / "js" / "80-decks.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()


def _fn(name: str) -> str:
    body = DECKS[DECKS.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_no_evaluation_section_or_button() -> None:
    assert "<h3>Evaluation</h3>" not in DECKS and "deckEvalBtn" not in DECKS
    assert "function _renderDeckEval(" not in DECKS  # its slot table repeated the slot boxes


def test_scoreboard_loads_tips_with_everything_else() -> None:
    body = _fn("_renderDeckStats")
    assert "Promise.all(" in body
    assert "/evaluate`" in body and "_deckTipsHtml(" in body


def test_tips_render_by_severity() -> None:
    body = _fn("_deckTipsHtml")
    assert 'class="deck-eval-tip deck-eval-${escapeHtml(t.severity)}"' in body


def test_decks_tab_reentry_refreshes_the_scoreboard() -> None:
    """F15: ownership changes elsewhere left stale numbers until a reload."""
    loader = CORE[CORE.index("const _TAB_LOADERS") :]
    assert "_renderDeckStats(_deckDetailData)" in loader[: loader.index("};")]
