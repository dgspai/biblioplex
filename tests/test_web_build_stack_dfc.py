"""Build tab Stack view: double-faced cards show their front and can flip."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
JS = (WEB / "js" / "90-build.js").read_text()
HELPERS = (WEB / "helpers.js").read_text()

FRONT = "https://img/front.jpg"
BACK = "https://img/back.jpg"
# Shape the search projection returns for a transform card: the top-level
# image object exists but is null-valued.
PROJECTED_DFC = {
    "name": "Malevolent Hermit // Benevolent Geist",
    "image_uris": {"normal": None},
    "card_faces": [{"image_uris": {"normal": FRONT}}, {"image_uris": {"normal": BACK}}],
}
PROJECTED_SINGLE = {
    "name": "Sol Ring",
    "image_uris": {"normal": FRONT},
    "card_faces": [{"image_uris": {"normal": None}}],
}


def _fn(name: str) -> str:
    start = JS.index(f"function {name}(")
    return JS[start : JS.index("\n}\n", start) + 3]


def _run(expr: str) -> object:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = (
        "const window = {};\n"
        + HELPERS
        + "\nconst escapeHtml = (s) => String(s);\n"
        + JS[JS.index("const _cardImgs") :].split(";\n", 1)[0]
        + ";\n"
        + _fn("_stackCard")
        + f"console.log(JSON.stringify({expr}));"
    )
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_projected_dfc_yields_both_faces() -> None:
    assert _run(f"_cardImgs({json.dumps(PROJECTED_DFC)})") == [FRONT, BACK]


def test_single_face_yields_one_image() -> None:
    assert _run(f"_cardImgs({json.dumps(PROJECTED_SINGLE)})") == [FRONT]


def test_two_faced_stack_card_offers_a_flip() -> None:
    html = _run(f"_stackCard({{name: 'x', imgs: {json.dumps([FRONT, BACK])}, ctl: ''}})")
    assert f'src="{FRONT}"' in html and f'data-back="{BACK}"' in html
    assert "data-build-flip" in html


def test_single_faced_stack_card_has_no_flip() -> None:
    html = _run(f"_stackCard({{name: 'x', imgs: {json.dumps([FRONT])}, ctl: ''}})")
    assert "data-build-flip" not in html and "data-back" not in html


def test_flip_click_swaps_faces() -> None:
    click = JS[JS.index('closest("[data-build-flip]")') :][:400]
    assert "dataset.back" in click


def test_search_projection_fetches_the_back_face() -> None:
    proj = JS[JS.index("const _BUILD_LIST_PROJ") :].split(";\n", 1)[0]
    assert "card_faces.1.image_uris.normal" in proj
