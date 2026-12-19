"""The land slot uses the analyze payload's curve-based land target, not a fixed 38."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHARTS = (ROOT / "web" / "js" / "20-deck-charts.js").read_text()
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _const(src: str, name: str) -> str:
    start = src.index(f"const {name} ")
    return src[start : src.index(";\n", start) + 2]


def test_land_slot_reads_land_target() -> None:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    js = (
        _fn(CORE, "escapeHtml")
        + "const _DECK_LABEL_ORDER = ['land']; let _buildActiveSlot = null;"
        + "function _deltaClass(d) { return d ? 'off' : 'zero'; }"
        + _const(CHARTS, "_SLOT_HELP")
        + _fn(CHARTS, "_renderDeckSlots")
        + "process.stdout.write(_renderDeckSlots({counts: {land: 37}, land_target: 34}));"
    )
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout
    assert "37 / 34" in out and "+3" in out
    assert "38" not in CHARTS
