"""Build review: combos grouped by what you need, each one opening in the Combos tab."""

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


NEAR_COMBO = BUILD[BUILD.index("const _nearCombo = ") :].split("\nasync ", 1)[0]
PRESENT = [{"id": "p1", "cards": ["Basalt Monolith", "Rings of Brighthearth"], "results": ["Infinite colorless mana"]}]
NEAR = [
    {"id": "o1", "in_deck": ["Walking Ballista"], "gap": [{"name": "Heliod, Sun-Crowned", "id": "h", "owned": True}],
     "results": ["Infinite damage"]},
    {"id": "b1", "in_deck": ["Aetherflux Reservoir"], "gap": [{"name": "Karn's Touch", "id": "k", "owned": False}],
     "results": ["Infinite damage"]},
]


def _render(tmp_path: Path, present: list[object], near: list[object]) -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = tmp_path / "panel.js"
    script.write_text(
        _fn(CORE, "escapeHtml")
        + "const _build = { deck: { 'Walking Ballista': 1 } };\n"
        + _fn(BUILD, "_addBtn")
        + _fn(CORE, "_comboReqLabel")
        + _fn(BUILD, "_comboLink")
        + _fn(BUILD, "_comboGapReqs")
        + _fn(BUILD, "_comboAddBtn")
        + _fn(BUILD, "_renderComboPanel")
        + f"console.log(_renderComboPanel({json.dumps(present)}, {json.dumps(near)}));\n"
    )
    proc = subprocess.run([node, str(script)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_three_groups_in_order(tmp_path: Path) -> None:
    html = _render(tmp_path, PRESENT, NEAR)
    deck, owned, buy = html.index("In the deck"), html.index("From your collection"), html.index("Missing cards")
    assert deck < owned < buy
    assert html.index("Heliod") > owned and html.index("Heliod") < buy
    assert html.index("Karn&#39;s Touch") > buy or html.index("Karn's Touch") > buy


def test_every_combo_opens_in_the_combos_tab(tmp_path: Path) -> None:
    html = _render(tmp_path, PRESENT, NEAR)
    for cid in ("p1", "o1", "b1"):
        assert f'href="?tab=combos&amp;combo={cid}"' in html or f'href="?tab=combos&combo={cid}"' in html


def test_long_groups_count_everything_and_fold_after_three(tmp_path: Path) -> None:
    html = _render(tmp_path, [], [
        {**NEAR[0], "id": f"o{i}", "gap": [{"name": f"Card {i}", "id": "x", "owned": True}]} for i in range(30)])
    assert "From your collection · 30" in html and "<summary>27 more</summary>" in html
    assert html.index("combo=o2") < html.index("<details") < html.index("combo=o3")
    assert "limit=100" in NEAR_COMBO


def test_adding_a_card_updates_every_row_that_shows_it() -> None:
    sync = _fn(BUILD, "_syncAddBtns")
    assert "querySelectorAll" in sync and "data-build-add=" in sync and "data-build-remove=" in sync
    for sel in ("data-build-add", "data-build-remove"):
        handler = BUILD[BUILD.rindex(f'closest("[{sel}]")') :]
        assert "_syncAddBtns(nm)" in handler[: handler.index("return;\n  }")]


def test_only_owned_gaps_get_an_add_button(tmp_path: Path) -> None:
    html = _render(tmp_path, PRESENT, NEAR)
    assert 'data-build-add="Heliod, Sun-Crowned"' in html
    assert "data-build-add=\"Karn" not in html


def test_empty_groups_are_left_out(tmp_path: Path) -> None:
    html = _render(tmp_path, [], NEAR[1:])
    assert "In the deck" not in html and "From your collection" not in html
    assert "Missing cards" in html
    assert _render(tmp_path, [], []).strip() == ""


def test_one_card_away_combos_fetch_owned_and_missing_apart() -> None:
    body = _fn(BUILD, "_nearCombos")
    assert "missing = 1" in NEAR_COMBO and "owned=${owned}" in NEAR_COMBO
    assert "_nearCombo(decklist, true)" in body and "_nearCombo(decklist, false)" in body


def test_recommendations_step_suggests_combos_and_review_keeps_only_complete_ones() -> None:
    top = _fn(BUILD, "_renderBuildTopStep")
    assert "_nearCombos(" in top and "_renderComboPanel(present && present.combos, near)" in top
    assert "_combosWanted() ?" in top and "_build.bracket >= 4" in BUILD  # a lower target wants no combos
    review = _fn(BUILD, "_renderBuildStep7")
    assert "near-combos" not in review and "_nearCombos(" not in review
    assert "_renderComboPanel(combos && combos.combos, [])" in review


def test_owned_only_skips_combos_missing_unowned_cards() -> None:
    """With Owned only on, Recommendations still listed Ad Nauseam combos to buy."""
    body = _fn(BUILD, "_nearCombos")
    assert "_buildPrefs.bsOwned ? [] : _nearCombo(decklist, false)" in body


def test_combos_missing_the_same_card_fold_into_one_row(tmp_path: Path) -> None:
    same = [{**NEAR[0], "id": f"o{i}", "in_deck": [f"Piece {i}"]} for i in range(5)]
    html = _render(tmp_path, [], same)
    assert "From your collection · 5" in html
    assert "<summary>4 more with Heliod, Sun-Crowned</summary>" in html
    assert html.count("data-build-add=") == 1


def test_deck_combos_with_the_same_result_fold_into_one_row(tmp_path: Path) -> None:
    same = [{**PRESENT[0], "id": f"p{i}", "cards": ["Basalt Monolith", f"Piece {i}"]} for i in range(4)]
    other = {"id": "q", "cards": ["Mystic Forge"], "results": ["Infinite card draw"]}
    html = _render(tmp_path, [*same, other], [])
    assert "In the deck · 5" in html
    assert "<summary>3 more with the same result</summary>" in html
    assert html.index("Piece 0") < html.index("<details") < html.index("Piece 1")
    assert "more</summary>" not in html  # two rows, nothing left to unfold
