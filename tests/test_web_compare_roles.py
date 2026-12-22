"""Compare lists cards by role, with the same badges as everywhere else."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CORE = (ROOT / "web" / "js" / "00-core.js").read_text()
COMPARE = (ROOT / "web" / "js" / "30-compare.js").read_text()


def _fn(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    return src[start : src.index("\n}\n", start) + 3]


def _const(name: str) -> str:
    start = CORE.index(f"const {name} ")
    return CORE[start : CORE.index(";\n", start) + 2]


def test_cards_group_by_first_role_with_badges() -> None:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    cards = [
        {"id": "1", "qty": 1, "name": "Swamp", "is_land": True, "predicted_labels": ["ramp"]},
        {"id": "2", "qty": 1, "name": "Brainstorm", "predicted_labels": ["card_advantage"]},
        {"id": "3", "qty": 1, "name": "Sol Ring", "predicted_labels": ["ramp", "card_advantage"]},
        {"id": "4", "qty": 1, "name": "Vanilla", "predicted_labels": []},
    ]
    js = (
        _fn(CORE, "escapeHtml") + _const("PRED_LABELS") + _const("_ROLE_CODE") + _fn(CORE, "roleTags")
        + _fn(COMPARE, "_renderCompareCardList")
        + f"console.log(_renderCompareCardList('Added', {json.dumps(cards)}));"
    )
    html = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout
    order = [html.index(x) for x in ("ramp · 1", "Sol Ring", "card advantage · 1", "Brainstorm",
                                     "land · 1", "Swamp", "other · 1", "Vanilla")]
    assert order == sorted(order)
    assert html.count("Sol Ring") == 1 and "[card_advantage" not in html
    assert html.count('class="role-tags"') == 2  # a land's ramp label isn't its role
