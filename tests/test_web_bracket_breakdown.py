"""The bracket estimate opens onto the cards and combos behind it."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHARTS = (ROOT / "web" / "js" / "20-deck-charts.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()
DECKS = (ROOT / "web" / "js" / "80-decks.js").read_text()

PAYLOAD = {
    "bracket": 5,
    "signals": {"game_changers": 1, "tutors": 1, "combos": 2},
    "cards": {"game_changers": ["Rhystic Study"], "tutors": ["Mystical Tutor"], "fast_mana": []},
    "combos": [
        {"id": "1", "cards": ["Karn, the Great Creator", "Aetherflux Reservoir"],
         "produces": ["Infinite damage"], "prereqs": "A way to give lifelink.", "unchecked": False},
        {"id": "2", "cards": ["A", "B"], "produces": ["Win the game"], "prereqs": None, "unchecked": True},
    ],
    "notes": ["2 combos"],
}


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _render(payload: dict, total: int = 100, target: int | None = None) -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    js = (
        _fn(CORE, "escapeHtml")
        + "function bracketLabel(b, t) { return b && t >= 20 ? `Bracket ≈${b} (est.)` : ''; }"
        + CHARTS[CHARTS.index("const _BRACKET_SIGNALS") :][: CHARTS[CHARTS.index("const _BRACKET_SIGNALS") :].index(";\n") + 2]
        + _fn(CHARTS, "bracketHtml")
        + f"process.stdout.write(bracketHtml({json.dumps(payload)}, {total}, {json.dumps(target)}));"
    )
    return subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout


def test_bracket_is_a_disclosure_listing_each_signal() -> None:
    html = _render(PAYLOAD)
    assert html.startswith('<details class="deck-bracket">')
    assert "<summary>Bracket ≈5 (est.)</summary>" in html
    assert "Game changers" in html and "Rhystic Study" in html
    assert "Tutors" in html and "Mystical Tutor" in html
    assert "Fast mana" not in html  # empty signals stay out


def test_counted_combos_show_prereqs_and_the_unchecked_flag() -> None:
    html = _render(PAYLOAD)
    assert "Karn, the Great Creator + Aetherflux Reservoir" in html
    assert "A way to give lifelink." in html
    assert html.count("not checked") == 1
    assert "2 combos" in html


def test_passing_the_target_bracket_shows_on_the_estimate() -> None:
    assert '<summary class="over">Bracket ≈5 (est.) · target 4</summary>' in _render(PAYLOAD, target=4)
    assert "target" not in _render(PAYLOAD, target=5)


def test_no_estimate_renders_nothing() -> None:
    assert _render(PAYLOAD, total=5) == ""


def test_both_scoreboards_use_it_and_drop_the_hover_title() -> None:
    assert "bracketHtml(_buildBracket, _buildCount(), _build.bracket)" in BUILD
    assert "bracketHtml(b, total)" in DECKS
    assert "Rough estimate" not in BUILD + DECKS
    assert "_SLOT_HELP" not in CHARTS


def test_passing_the_target_shows_in_the_totals_and_moves_nothing() -> None:
    score = BUILD[BUILD.index("function _renderBuildScoreboard(") :].split("\n}\n")[0]
    assert "_buildBracket.bracket > _build.bracket" in score
    assert "Now bracket" not in BUILD
