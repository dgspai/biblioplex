"""Build wizard Deck list: sort rows within each type group."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD = (ROOT / "web" / "js" / "90-build.js").read_text()

ENTRIES = [
    {"name": "Cultivate", "meta": {"cmc": 3, "usd": "0.50"}},
    {"name": "Arcane Signet", "meta": {"cmc": 2, "usd": "1.20"}},
    {"name": "Mana Crypt", "meta": {"cmc": 0}},
    {"name": "Birds", "meta": {"cmc": 1, "usd": "9.00"}},
]


def _sort_src() -> str:
    start = BUILD.index("const _byName ")
    return BUILD[start : BUILD.index("\n};\n", start) + 4]


def _order(key: str) -> list[str]:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    js = (
        _sort_src()
        + f"const l = {json.dumps(ENTRIES)};\n"
        + f"l.sort(_DL_SORT[{json.dumps(key)}].cmp);\n"
        + "process.stdout.write(JSON.stringify(l.map((e) => e.name)));\n"
    )
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_mana_value_is_the_default_order() -> None:
    assert '"cmc"' in BUILD[BUILD.index("const _BUILD_PREF_DEFAULTS") :].split("\n")[0]
    assert _order("cmc") == ["Mana Crypt", "Birds", "Arcane Signet", "Cultivate"]


def test_name_sorts_alphabetically() -> None:
    assert _order("name") == ["Arcane Signet", "Birds", "Cultivate", "Mana Crypt"]


def test_price_sorts_priciest_first_unpriced_last() -> None:
    assert _order("usd") == ["Birds", "Arcane Signet", "Cultivate", "Mana Crypt"]


def test_type_groups_use_the_chosen_sort() -> None:
    start = BUILD.index("function _dlTypeGroups(")
    assert "_DL_SORT[" in BUILD[start : BUILD.index("\n}\n", start)]
