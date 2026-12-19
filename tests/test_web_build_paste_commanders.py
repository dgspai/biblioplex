"""Pasting an exported list keeps its Commander section as the build's commanders."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

BUILD = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    start = BUILD.index(f"function {name}(")
    return BUILD[start : BUILD.index("\n}\n", start) + 3]


def _commanders(text: str) -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    js = _fn("_listCommanders") + f"console.log(JSON.stringify(_listCommanders({json.dumps(text)})));"
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_commander_section_names_both_partners() -> None:
    text = "Commander\n1 Haldan, Avid Arcanist\n1 Pako, Arcane Retriever\n\nDeck\n1 Sol Ring\n"
    assert _commanders(text) == ["Haldan, Avid Arcanist", "Pako, Arcane Retriever"]


def test_list_without_commander_section_has_none() -> None:
    assert _commanders("1 Sol Ring\n1 Island\n") == []


def test_paste_takes_the_lists_commanders() -> None:
    i = BUILD.index('closest("#buildLoadPaste")')
    handler = BUILD[i : BUILD.index("return;", BUILD.index("_renderBuildStep()", i))]
    assert "_listCommanders(txt)" in handler
    assert handler.index("_build.commander =") < handler.index("_pullCommanderFromDeck()")
