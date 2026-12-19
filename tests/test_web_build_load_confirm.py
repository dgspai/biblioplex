"""Loading a saved deck into Build never silently discards the current build."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web" / "js"
BUILD = (WEB / "90-build.js").read_text()
DECKS = (WEB / "80-decks.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def test_load_saved_deck_confirms_before_replacing() -> None:
    body = _fn(BUILD, "_loadSavedDeck")
    assert body.index("_buildCount()") < body.index("confirm(") < body.index("api(path")
    assert "return false" in body and "return true" in body


def test_open_in_build_stays_put_when_declined() -> None:
    i = DECKS.index('closest("#deckToWizardBtn")')
    handler = DECKS[i : DECKS.index("return;", i)]
    assert "if (await _loadSavedDeck(" in handler
