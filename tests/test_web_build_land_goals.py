"""Build tab, lands step: the goal line and fill button follow every add."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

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


def test_goals_show_only_what_is_short(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    lands = {"categories": {"basic": 16, "fetch": 11, "dual": 5}, "basic_searchers": 25}
    script = tmp_path / "t.js"
    script.write_text(
        f"const _buildAnalysis = {{ lands: {json.dumps(lands)} }}, _TAPLAND_CAP = 6;\n"
        "const _buildLandMix = () => ({ basic: 15, fetch: 3, dual: 12 });\n"
        "const escapeHtml = String, _LAND_LABEL = {}, _LAND_GAP_FACETS = {};\n"
        "const _buildLandTarget = () => 37, _buildLandsHave = () => 32;\n"
        "const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;\n"
        + _fn("_buildLandGoalsHtml") + "\n}\n"
        + "console.log(_buildLandGoalsHtml().replace(/<[^>]+>/g, ''));"
    )
    out = subprocess.run([node, str(script)], capture_output=True, text=True, check=True).stdout
    assert "basic 16 · fetch 11 · dual 5/12" in out
    assert "25 cards search for 16 basics" in out
