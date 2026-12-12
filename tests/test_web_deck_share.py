"""Decks tab: a selected deck is deep-linkable and the header can share it."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tests.web_assets import app_js

JS = app_js()


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n") + 2]


def _share_url(deck_id: str) -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = (
        'const location = { origin: "https://bp.local", pathname: "/" };\n'
        + _fn("_deckShareUrl")
        + f"console.log(JSON.stringify(_deckShareUrl({json.dumps(deck_id)})));\n"
    )
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_share_url_opens_the_deck() -> None:
    assert _share_url("abc") == "https://bp.local/?tab=decks&deck=abc"


def test_share_url_encodes_the_id() -> None:
    assert _share_url("a b&c") == "https://bp.local/?tab=decks&deck=a%20b%26c"


def test_url_bar_mirrors_selected_deck() -> None:
    assert "_deckSelectedId" in _fn("_syncUrl")
    assert "_syncUrl()" in _fn("_loadDeck")


def test_boot_opens_deck_from_url() -> None:
    boot = _fn("_bootFromUrl")
    assert 'params.get("deck")' in boot
    assert "_loadDeck(" in boot


def test_header_has_share_button() -> None:
    assert 'id="deckShareBtn"' in _fn("_renderDeckDetail")
    assert "#deckShareBtn" in JS
    assert "navigator.share" in JS
