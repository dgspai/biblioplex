"""Decks tab: export a deck as all cards or as the cards still to buy."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = (Path(__file__).resolve().parent.parent / "web" / "js" / "80-decks.js").read_text()

CARDS = [
    {"section": "main", "name": "Sol Ring", "qty": 1, "qty_missing": 0},
    {"section": "commander", "name": "Iroh, Grand Lotus", "qty": 1, "qty_missing": 0},
    {"section": "main", "name": "Island", "qty": 3, "qty_missing": 2},
    {"section": "sideboard", "name": "Windfall", "qty": 1, "qty_missing": 1},
]


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n") + 2]


def _const(name: str) -> str:
    body = JS[JS.index(f"const {name} ") :]
    return body[: body.index(";\n") + 2]


def _export(to_buy: bool) -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = (
        _const("_DECK_SECTION_ORDER")
        + _fn("_deckExportText")
        + f"console.log(JSON.stringify(_deckExportText({json.dumps(CARDS)}, {json.dumps(to_buy)})));\n"
    )
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_all_cards_export_is_sectioned_for_reimport() -> None:
    assert _export(False) == (
        "Commander\n1 Iroh, Grand Lotus\n\nDeck\n3 Island\n1 Sol Ring\n\nSideboard\n1 Windfall\n"
    )


def test_to_buy_export_lists_only_missing_copies() -> None:
    assert _export(True) == "2 Island\n1 Windfall\n"


def test_header_offers_both_exports() -> None:
    assert 'id="deckExportSel"' in JS
    assert ">All cards<" in JS
    assert ">Cards to buy<" in JS
