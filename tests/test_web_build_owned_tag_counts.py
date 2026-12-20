"""Build Focus chips show deck count / owned-in-identity count per tag."""

from __future__ import annotations

from pathlib import Path

BUILD = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    body = BUILD[BUILD.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_owned_counts_fetched_once_per_commander_identity() -> None:
    body = _fn("_renderThemeChips")
    cached = body[body.index("_buildCmdTagsFor !== cmdKey") :]
    cached = cached[: cached.index("_buildCmdTagsFor = cmdKey")]
    assert "/cards/identity-tag-counts?identity=" in cached
    assert "_buildCI()" in cached


def test_focus_chip_shows_one_number_owned_in_colours() -> None:
    """Three slash-separated counts needed a hover legend; owned is the actionable one."""
    body = _fn("_renderThemeChips")
    assert '<span class="chip-count">${own}</span>' in body
    assert "_buildOwnedTagCounts[t]" in body
    assert "title=" not in body


def test_synonym_and_structural_tags_are_hidden() -> None:
    """drain-life / life drain etc. tag the same cards; unique-type-line is no theme."""
    body = _fn("_focusPool")
    assert "_FOCUS_META_TAGS" in body and "_buildTotalTagCounts" in body
    assert "for (const t of [..._buildOtagSel, ..._buildOtagNot])" in body  # a selected chip never disappears
