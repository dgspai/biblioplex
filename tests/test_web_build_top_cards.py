"""Build wizard Top cards step: one image grid per section, reason under each card."""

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


def _card(name: str, reason: str = "") -> dict[str, object]:
    return {"id": f"id-{name}", "name": name, "reason": reason,
            "image_uris": {"normal": f"https://img/{name}.jpg"}}


TOP = {
    "object": "top_cards",
    "sections": [
        {"key": "commander", "cards": [_card("Goblin Matron", "goblin synergy, typal goblin")]},
        {"key": "similar", "cards": []},
        {"key": "staples", "cards": [_card("Sol Ring"), _card("<b>x</b>", "like <i>")]},
    ],
}


def _render(tmp_path: Path, top: object, deck: dict[str, int] | None = None) -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = tmp_path / "top.js"
    script.write_text(
        _fn(CORE, "escapeHtml")
        + f"const _build = {{ deck: {json.dumps(deck or {})} }};\n"
        + "function _buildMaxed(n) { return !!_build.deck[n]; }\n"
        + _const(BUILD, "_cardImg")
        + _fn(BUILD, "_stackCard")
        + _fn(BUILD, "_addBtn")
        + _const(BUILD, "_TOP_SECTIONS")
        + _fn(BUILD, "_topCardsHtml")
        + f"process.stdout.write(_topCardsHtml({json.dumps(top)}));\n"
    )
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_sections_in_order_and_empty_ones_hidden(tmp_path: Path) -> None:
    html = _render(tmp_path, TOP)
    assert html.index("For your commander") < html.index("Staples")
    assert "Like your deck" not in html


def test_card_is_its_image_with_add_and_reason_caption(tmp_path: Path) -> None:
    html = _render(tmp_path, TOP)
    assert 'src="https://img/Goblin Matron.jpg"' in html
    assert 'data-build-add="Goblin Matron"' in html
    assert "<figcaption>goblin synergy, typal goblin</figcaption>" in html


def test_no_reason_means_no_caption_and_text_is_escaped(tmp_path: Path) -> None:
    html = _render(tmp_path, TOP)
    assert html.count("<figcaption>") == 2
    assert "<b>x</b>" not in html and "like &lt;i&gt;" in html


def test_card_already_in_deck_shows_remove(tmp_path: Path) -> None:
    html = _render(tmp_path, TOP, {"Sol Ring": 1})
    assert 'data-build-remove="Sol Ring"' in html


def test_nothing_to_suggest(tmp_path: Path) -> None:
    html = _render(tmp_path, {"sections": [{"key": "staples", "cards": []}]})
    assert 'class="empty"' in html


def test_top_cards_step_sits_between_lands_and_cut() -> None:
    titles = [s.split('"')[0] for s in BUILD.split('{ title: "')[1:10]]
    assert titles[5:9] == ["Lands", "Top cards", "Cut", "Review"]
    assert "const _TOP_STEP = 7;" in BUILD and "const _CUT_STEP = 8;" in BUILD
