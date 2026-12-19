"""The Library deck header wraps its actions instead of squeezing them at 390px."""

from __future__ import annotations

from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text()


def test_deck_head_wraps_and_buttons_keep_one_line() -> None:
    rule = CSS[CSS.index(".deck-head { display: flex") :].split("}", 1)[0]
    assert "flex-wrap: wrap" in rule
    btn = CSS[CSS.index(".deck-head .btn {") :].split("}", 1)[0]
    assert "white-space: nowrap" in btn
