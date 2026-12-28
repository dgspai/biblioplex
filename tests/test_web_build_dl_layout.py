"""Build deck-list rows stay readable in the narrow deck panel."""

from __future__ import annotations

from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text()


def test_deck_row_names_keep_room_before_chips_wrap() -> None:
    rule = CSS[CSS.index(".build-dl-name {") :].split("}", 1)[0]
    assert "flex: 1 1 5rem" in rule  # zero basis let "Evolving Wilds" shrink to "Evo…"


BUILD = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def test_row_tail_wraps_as_one_right_aligned_group() -> None:
    # A row is one line, or the name above its tags+cost+× — never an orphan ×.
    row = BUILD[BUILD.index("function _dlRow(") :]
    row = row[: row.index("\n}\n")]
    end = row[row.index('<span class="build-dl-end">') :]
    assert end.index("${tags}") < end.index("build-dl-cost") < end.index("${rm}") < end.index("</span>${_hubWhereTag(")
    rule = CSS[CSS.index(".build-dl-end {") :].split("}", 1)[0]
    assert "margin-left: auto" in rule and "nowrap" in rule


def test_deck_header_wraps_instead_of_clipping_the_view_toggle() -> None:
    rule = CSS[CSS.index(".build-decklist-head { display: flex") :].split("}", 1)[0]
    assert "flex-wrap: wrap" in rule
