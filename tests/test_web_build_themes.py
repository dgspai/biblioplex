"""Build themes: chosen once, saved with the build, at work on every step."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()


def _fn(name: str, src: str = BUILD) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _const(name: str) -> str:
    start = BUILD.index(f"const {name} ")
    return BUILD[start : BUILD.index(";\n", start) + 2]


def _run(tmp_path: Path, expr: str, **state: object) -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    names = ("_themes", "_themeLabel", "_THEME_MAX_CARDS", "_THEME_IDEAS", "_FOCUS_META_TAGS",
             "_tagReadability", "_selClass")
    js = (
        f"const _build = {{themes: {json.dumps(state.get('themes', []))}}};\n"
        f"const _buildThemeCards = {json.dumps(state.get('cards', {}))};\n"
        f"const _buildIdeas = {json.dumps(state.get('ideas', {}))};\n"
        f"const _buildOtagSel = new Set({json.dumps(state.get('inc', []))});\n"
        f"const _buildOtagNot = new Set({json.dumps(state.get('exc', []))});\n"
        + _fn("escapeHtml", CORE)
        + "".join(map(_const, names))
        + _fn("_themeMatch") + _fn("_themeChip") + _fn("_themeIdeas")
        + f"console.log(JSON.stringify({expr}));"
    )
    script = tmp_path / "t.js"
    script.write_text(js)
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_ideas_skip_junk_and_generic_tags_and_lead_with_the_rarest(tmp_path: Path) -> None:
    total = {"draw": 4617, "alliteration": 4580, "funny ruling": 18, "dnd": 40, "alt-commander": 166,
             "voting": 37, "repeatable-treasures": 223, "drain-life": 50, "life drain": 50, "gone": 0}
    ideas = {"tags": list(total), "owned": {}, "total": total}
    got = _run(tmp_path, "_themeIdeas()", ideas=ideas)
    assert got == ["voting", "life drain", "repeatable-treasures"]  # synonyms show once
    assert _run(tmp_path, "_themeIdeas()", ideas=ideas, themes=["voting"]) == got[1:]


def test_chip_counts_deck_cards_and_can_be_removed(tmp_path: Path) -> None:
    html = str(_run(tmp_path, "_themeChip('synergy-treasure')", inc=["synergy-treasure"],
                    cards={"synergy-treasure": ["A", "B"]}))
    assert 'class="chip build-theme selected"' in html
    assert "synergy treasure" in html and ">2<" in html
    assert 'data-build-theme-rm="synergy-treasure" aria-label="Remove synergy treasure"' in html


@pytest.mark.parametrize(
    ("inc", "exc", "want"),
    [([], [], [True, True, True]), (["t"], [], [True, False, False]),
     (["t", "c"], [], [True, True, False]), ([], ["t"], [False, True, True])],
)
def test_tapped_themes_filter_deck_cards(
    tmp_path: Path, inc: list[str], exc: list[str], want: list[bool]
) -> None:
    got = _run(tmp_path, "['A', 'B', 'C'].map(_themeMatch)", inc=inc, exc=exc,
               cards={"t": ["A"], "c": ["B"]})
    assert got == want


def test_the_row_is_on_every_step_and_keeps_what_is_being_typed() -> None:
    assert 'step === 1 ? "" : _THEMES_HTML' in _fn("_renderBuild")
    assert "${_THEMES_HTML}<div id=\"buildThemeIdeas\"" in _fn("_renderBuildStep1")  # next to the ideas
    row = _fn("_renderThemes")
    assert 'if (!el.querySelector("#buildThemeChips"))' in row
    assert "/tags?q=" in BUILD


def test_themes_are_saved_with_the_build_and_outlive_a_step_change() -> None:
    save = _fn("_setThemes")
    assert "_build.themes = themes" in save and "_saveBuild()" in save
    assert "themes" not in _fn("_clearFocusSel")
    assert "_build.themes = []" in _fn("_resetFocus")


def test_themes_reach_recommendations_and_cut() -> None:
    assert "focus: _themes()" in _fn("_fetchCuts")
    assert BUILD.count('"/decks/cuts"') == 1
    assert "focus: _themes()" in _fn("_runBuildSearch")


def test_a_tapped_theme_filters_the_cut_list_and_the_deck_panel() -> None:
    assert "_themeMatch(c.name)" in _fn("_renderBuildCutStep")
    assert "_themeMatch(e.name)" in _fn("_renderDeckPanel")


def test_loading_a_saved_deck_of_the_same_commander_keeps_themes_and_target() -> None:
    load = _fn("_loadSavedDeck")
    keep = load.index("before.cmd === _build.commander")
    assert load.index("_resetFocus()") < keep
    assert "_build.themes = before.themes; _build.bracket = before.bracket" in load[keep:]
