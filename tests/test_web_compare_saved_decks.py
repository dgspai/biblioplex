"""Compare: either side can be a saved deck, picked instead of pasted."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "web" / "index.html").read_text()
JS = (ROOT / "web" / "js" / "30-compare.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_each_side_has_a_saved_deck_picker() -> None:
    for side in ("A", "B"):
        assert f'<select id="compare{side}Pick" data-compare-pick="compare{side}"' in HTML
        assert f'aria-label="Deck {side} list"' in HTML


def test_pickers_fill_when_the_tab_opens() -> None:
    assert "compare: () => _fillCompareDecks()" in CORE
    body = _fn("_fillCompareDecks")
    assert "/decks?limit=200" in body and "[data-compare-pick]" in body


def test_picking_loads_the_deck_text_into_its_side() -> None:
    body = JS[JS.index('closest("[data-compare-pick]")') :][:500]
    assert "/decks/${encodeURIComponent(" in body and ".decklist" in body
