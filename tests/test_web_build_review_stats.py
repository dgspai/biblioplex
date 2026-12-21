"""Review step stats: sample hand, land odds, mana by turn, cost to finish."""

from __future__ import annotations

import json
import shutil
import subprocess
from math import comb
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _node(tmp_path: Path, js: str) -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = tmp_path / "t.js"
    script.write_text(js)
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_land_odds_are_exact_hypergeometric(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn(BUILD, "_landOdds")
                + "console.log(JSON.stringify(_landOdds(99, 37)));")
    want = [comb(37, k) * comb(62, 7 - k) / comb(99, 7) for k in range(8)]
    assert len(got) == 8
    assert all(abs(g - w) < 1e-12 for g, w in zip(got, want, strict=True))


def test_mini_bars_scale_label_mute_and_mark(tmp_path: Path) -> None:
    html = _node(tmp_path, _fn(CORE, "escapeHtml") + _fn(BUILD, "_miniBars")
                 + "console.log(JSON.stringify(_miniBars(["
                 + "{label: 'T1', value: 2, text: '2.0'}, {label: 'T2', value: 4, text: '4.0', muted: true}"
                 + "], 'Mana by turn', 3)));")
    assert isinstance(html, str)
    assert 'aria-label="Mana by turn"' in html
    assert ">T1<" in html and ">4.0<" in html
    assert 'style="height: 50%"' in html and 'style="height: 100%"' in html
    assert html.count("is-muted") == 1
    assert html.count('class="deck-curve-target" style="bottom: 75%"') == 2


def test_hand_comes_from_the_deck_without_the_commander(tmp_path: Path) -> None:
    got = _node(
        tmp_path,
        'const _build = { commander: "Cmd", deck: { "Island": 3, "Sol Ring": 1 } };\n'
        + "let _buildHand = null;\n"
        + _fn(BUILD, "_buildLibrary") + _fn(BUILD, "_shuffled") + _fn(BUILD, "_newHand")
        + "let s = 1; const rng = () => (s = (s * 16807) % 2147483647) / 2147483647;\n"
        + "_newHand(rng); const a = _buildHand.library.slice();\n"
        + "s = 1; _newHand(rng);\n"
        + "console.log(JSON.stringify({lib: a.slice().sort(), same: a.join() === _buildHand.library.join(),"
        + " drawn: _buildHand.drawn}));",
    )
    assert got == {"lib": ["Island", "Island", "Island", "Sol Ring"], "same": True, "drawn": 7}


def test_missing_cards_become_a_price_list(tmp_path: Path) -> None:
    got = _node(tmp_path, _fn(BUILD, "_missingDecklist")
                + "console.log(JSON.stringify(_missingDecklist(["
                + "{name: 'Sol Ring', qty_missing: 1}, {name: 'Island', qty_missing: 2}])));")
    assert got == "1 Sol Ring\n2 Island"


def test_review_draws_charts_instead_of_sentences() -> None:
    review = _fn(BUILD, "_renderBuildStep7")
    assert "/decks/mulligan" not in review and "Keepable" not in review
    assert "_renderLandOdds(" in review and "avg_mana_by_turn" in review
    assert "_buildAnalyze()" in review and "goldfish?turns=7" in review
    assert "_renderSampleHand()" in review and "_buildHand = null" in review
    assert 'data-build-hand="new"' in _fn(BUILD, "_renderSampleHand")
    assert 'data-build-hand="draw"' in _fn(BUILD, "_renderSampleHand")
    assert '"/decks/price"' in _fn(BUILD, "_renderFinishCost")


def test_mana_sources_ignore_colours_outside_identity(tmp_path: Path) -> None:
    # Exotic Orchard lists WUBRG in produced_mana; a GUR deck can't use W or B.
    stubs = """
const _BASIC_NAMES = new Set(["Island"]);
const _COLOR_OF_BASIC = { Island: "U" };
const _build = { deck: { "Island": 2, "Exotic Orchard": 1 } };
const _buildCmdNames = () => [];
const _buildCI = () => ["U", "R", "G"];
const _buildPost = async () => ({ data: [
  { name: "Exotic Orchard", produced_mana: ["W", "U", "B", "R", "G"] },
] });
"""
    got = _node(tmp_path, stubs + "async " + _fn(BUILD, "_buildManaSources")
                + "_buildManaSources().then((c) => console.log(JSON.stringify(c)));")
    assert got == {"W": 0, "U": 3, "B": 0, "R": 1, "G": 1, "C": 0}


def test_sample_hand_fetches_images_for_cards_cached_without_them(tmp_path: Path) -> None:
    """A deck loaded from Decks caches meta without `imgs`; the hand showed bare names."""
    got = _node(
        tmp_path,
        "const _buildPrefs = { dlView: 'list' };\n"
        "const _cardMetaCache = { 'sol ring': { type_line: 'Artifact' } };\n"
        "const posted = [];\n"
        "const _cardImgs = (c) => [c.name + '.jpg'];\n"
        "async function _buildPost(_p, body) { posted.push(...body.identifiers.map((i) => i.name));\n"
        "  return { data: [{ name: 'Sol Ring', type_line: 'Artifact' }] }; }\n"
        + "async " + _fn(BUILD, "_ensureCardMeta")
        + "_ensureCardMeta(['Sol Ring'], true).then(() => console.log(JSON.stringify("
        + "{ posted, imgs: _cardMetaCache['sol ring'].imgs })));",
    )
    assert got == {"posted": ["sol ring"], "imgs": ["Sol Ring.jpg"]}


def test_sample_hand_asks_for_images() -> None:
    assert "_ensureCardMeta(hand, true)" in _fn(BUILD, "_renderSampleHand")
