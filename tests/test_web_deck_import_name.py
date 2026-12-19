"""Import dialog shows the name the server will derive from the file."""

from __future__ import annotations

from pathlib import Path

DECKS = (Path(__file__).resolve().parents[1] / "web" / "js" / "80-decks.js").read_text()


def test_picking_a_file_shows_its_stem_as_the_name_placeholder() -> None:
    i = DECKS.index('deckFileEl.addEventListener("change"')
    handler = DECKS[i : DECKS.index("});", i)]
    assert "deckNameEl.placeholder" in handler
    assert ".replace(/\\.[^.]+$/, \"\")" in handler
