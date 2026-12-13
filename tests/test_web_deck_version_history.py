"""Version history: one accordion, each open row diffs against its base."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.web_assets import app_js


@pytest.fixture(scope="module")
def js() -> str:
    return app_js()


def _fn(js: str, name: str) -> str:
    start = js.index(f"function {name}(")
    return js[start : js.index("\n}\n", start) + 3]


def test_rows_are_one_native_exclusive_accordion(js: str) -> None:
    fn = _fn(js, "_renderVersionRows")
    assert "<details" in fn and 'name="deck-versions"' in fn
    assert "<summary>" in fn


def test_open_row_defaults_to_the_same_branch_base(js: str) -> None:
    assert "o.version === v.base_version" in _fn(js, "_renderVersionRows")


def test_row_actions_live_inside_the_open_row_not_the_summary(js: str) -> None:
    fn = _fn(js, "_renderVersionRows")
    summary = fn[fn.index("<summary>") : fn.index("</summary>")]
    assert "deck-restore" not in summary and "download" not in summary
    assert "deck-restore" in fn and "/download" in fn


def test_separate_compare_form_is_gone(js: str) -> None:
    assert "deckDiffForm" not in js
    assert "Compare versions" not in js


def test_opening_and_rebasing_load_the_diff(js: str) -> None:
    start = js.index("if (deckDetailEl)")
    block = js[start : js.index("\nif (tabDecksEl)", start)]
    assert '"toggle"' in block and "_loadVersionDiff" in block
    assert "deck-version-base" in block


def test_branch_filter_hidden_with_a_single_branch(js: str) -> None:
    assert "< 2" in _fn(js, "_renderTimelineFilterChips")


def test_open_version_is_deep_linkable(js: str) -> None:
    assert "&v=" in _fn(js, "_syncUrl")
    assert "_deckOpenVersion = openVersion" in _fn(js, "_loadDeck")
    assert 'params.get("v")' in js


def test_change_counts_render_signs_and_hide_zeros(js: str, tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = tmp_path / "changes.js"
    script.write_text(
        f"""
const plural = (n, w) => n + " " + w + (n === 1 ? "" : "s");
{_fn(js, "_deckChangesHtml")}
const fail = (m) => {{ console.error(m); process.exit(1); }};
const a = _deckChangesHtml({{ changes: {{ added: 3, removed: 0, changed: 1 }} }});
if (!a.includes("+3") || !a.includes("~1") || a.includes("−")) fail("zeros must hide: " + a);
if (!_deckChangesHtml({{ changes: {{ added: 0, removed: 0, changed: 0 }} }}).includes("no changes")) fail("empty");
if (!_deckChangesHtml({{ changes: null, total_cards: 100 }}).includes("100 cards")) fail("no base");
"""
    )
    proc = subprocess.run([node, str(script)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
