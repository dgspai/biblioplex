"""Build deck-list rows stay readable in the narrow deck panel."""

from __future__ import annotations

from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text()


def test_deck_row_names_keep_room_before_chips_wrap() -> None:
    rule = CSS[CSS.index(".build-dl-name {") :].split("}", 1)[0]
    assert "flex: 1 1 8rem" in rule  # zero basis let "Evolving Wilds" shrink to "Evo…"
