"""Build tab, lands step: the goal line and fill button follow every add."""

from __future__ import annotations

from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def test_analyze_refreshes_the_land_goals() -> None:
    """`+ add` only re-analyzes; without this the step kept saying "lands 0 / 37"."""
    assert "_refreshLandGoals();" in _fn("_buildAnalyze")
    body = _fn("_refreshLandGoals")
    assert "#buildLandGoals" in body and "_fillBasicsHtml()" in body


def test_land_step_renders_goals_and_fill_from_the_shared_helpers() -> None:
    body = _fn("_renderBuildStep6")
    assert 'id="buildLandGoals"' in body and "_fillBasicsHtml()" in body


def test_tapped_count_matches_the_deck_view() -> None:
    """The deck view says "2 tapped"; the step shows the same count, red over the cap."""
    body = _fn("_buildLandGoalsHtml")
    assert "etb" in body and "tapped ${" in body
    assert "taplands ${" not in body and "≤${_TAPLAND_CAP}" not in body
