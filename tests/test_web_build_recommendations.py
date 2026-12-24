"""Build wizard Top score: the shared Recommendations panel, sectioned and scored."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _const(src: str, name: str) -> str:
    start = src.index(f"const {name} ")
    return src[start : src.index(";\n", start) + 2]


def _node(tmp_path: Path, js: str) -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = tmp_path / "t.js"
    script.write_text(js)
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


TOP = {
    "sections": [
        {"key": "commander", "cards": [{"id": "1", "name": "Goblin Matron", "score": 61}]},
        {"key": "similar", "cards": []},
        {"key": "staples", "cards": [{"id": "2", "name": "Sol Ring", "score": 40}]},
    ],
}


def _sections(tmp_path: Path, top: object) -> str:
    return _node(
        tmp_path,
        _fn(CORE, "escapeHtml")
        + "let _buildLastCards = [];\n"
        + "function _buildCardRows(cards) { _buildLastCards = cards;"
        + " return '[' + cards.map((c) => c.name).join(',') + ']'; }\n"
        + _const(BUILD, "_TOP_SECTIONS")
        + _fn(BUILD, "_topSectionsHtml")
        + f"process.stdout.write(_topSectionsHtml({json.dumps(top)})"
        + " + '|' + _buildLastCards.map((c) => c.id).join(','));\n",
    )


def test_sections_in_order_with_the_shared_rows_and_empty_ones_hidden(tmp_path: Path) -> None:
    html, last = _sections(tmp_path, TOP).split("|")
    assert html.index("For your commander") < html.index("[Goblin Matron]")
    assert html.index("[Goblin Matron]") < html.index("Staples") < html.index("[Sol Ring]")
    assert "Like your deck" not in html
    assert last == "1,2"  # role edits and view switches see every shown card


def test_the_section_with_the_best_card_comes_first(tmp_path: Path) -> None:
    top = {"sections": [
        {"key": "favorites", "cards": [{"id": "f", "name": "Fav", "score": 5}]},
        {"key": "commander", "cards": [{"id": "c", "name": "Cmd", "score": 41}]},
        {"key": "staples", "cards": [{"id": "s", "name": "Sol Ring", "score": 45}]},
    ]}
    assert _sections(tmp_path, top).split("|")[1] == "f,s,c"


def test_nothing_to_suggest(tmp_path: Path) -> None:
    html, _ = _sections(tmp_path, {"sections": [{"key": "staples", "cards": []}]}).split("|")
    assert 'class="empty"' in html


def test_score_chip_is_visible_text(tmp_path: Path) -> None:
    out = _node(
        tmp_path,
        _fn(BUILD, "_scoreChip")
        + "process.stdout.write(_scoreChip({score: 87}) + '|' + _scoreChip({name: 'x'}));\n",
    )
    chip, none = out.split("|")
    assert ">87<" in chip and 'class="build-score"' in chip and none == ""


def test_both_views_show_score_and_reason() -> None:
    rows = _fn(BUILD, "_buildCardRows")
    assert rows.count("_scoreChip(c)") == 2  # list row and stack card
    assert "c.reason" in rows


def test_every_panel_offers_top_score_and_the_step_preselects_it() -> None:
    assert '["top", "Top score"]' in _fn(BUILD, "_buildSearchPanelHtml")
    assert '_buildSearchPanelHtml(null, true, "top")' in _fn(BUILD, "_renderBuildTopStep")


def test_top_sort_asks_recommendations_with_the_panel_filter() -> None:
    run = _fn(BUILD, "_runBuildSearch")
    assert '`/decks/recommendations?limit=' in run and "q: parts.join" in run
    assert "_topSectionsHtml(" in run


def test_view_switch_rerenders_sections() -> None:
    click = BUILD[BUILD.index('const view = e.target.closest("[data-build-view]")') :][:900]
    assert "_buildLastTop" in click


def test_favorites_section_leads_and_panel_can_filter_to_favorites() -> None:
    sections = _const(BUILD, "_TOP_SECTIONS")
    assert sections.index('favorites: "Favorites"') < sections.index("commander:")
    assert 'id="bsFav"' in _fn(BUILD, "_buildSearchPanelHtml")
    assert 'parts.push("is:favorite")' in _fn(BUILD, "_runBuildSearch")
    assert "bsFav: false" in _const(BUILD, "_BUILD_PREF_DEFAULTS")
