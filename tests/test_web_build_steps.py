"""Build tab: eight steps, the commander's text on the first."""

from __future__ import annotations

import re
from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()
CSS = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text()


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


def _steps() -> list[str]:
    block = JS[JS.index("const BUILD_STEPS = [") :]
    block = block[: block.index("];")]
    return re.findall(r'"([^"]+)"', block)


def test_keyword_analysis_folds_into_commander() -> None:
    assert _steps() == [
        "Commander", "Card advantage", "Ramp", "Interaction",
        "Lands", "Recommendations", "Cut", "Review",
    ]
    assert "_renderBuildStep2" not in JS
    assert "const _LAND_STEP = 5;\nconst _TOP_STEP = 6;\nconst _CUT_STEP = 7;" in JS


def test_steps_carry_no_hover_only_guidance() -> None:
    assert "blurb" not in JS
    nav = _fn("_renderBuild")
    assert "title=" not in nav[nav.index("BUILD_STEPS.map") : nav.index("pane.innerHTML")]


def test_commander_step_shows_its_text_with_line_breaks() -> None:
    assert "_renderCmdText()" in _fn("_renderBuildStep1")
    body = _fn("_renderCmdText")
    assert 'class="oracle"' in body and "oracle_text" in body
    assert ".build-step .oracle" in CSS


def test_saved_builds_from_nine_steps_move_back_one() -> None:
    """A build saved on old step 3 (Card advantage) reopens on Card advantage (2)."""
    body = _fn("_loadBuild")
    assert "s.v !== 2" in body and "(s.step || 1) - 1" in body and "s.v = 2" in body
    assert "v: 2" in _fn("_resetBuild")
