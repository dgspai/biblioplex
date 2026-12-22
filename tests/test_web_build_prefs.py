"""Build tab: search options (checkboxes + sort) persist across sessions."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = (Path(__file__).resolve().parent.parent / "web" / "js" / "90-build.js").read_text()


def _fn(name: str) -> str:
    body = JS[JS.index(f"function {name}(") :]
    return body[: body.index("\n}\n") + 2]


def _const(name: str) -> str:
    body = JS[JS.index(f"const {name} ") :]
    return body[: body.index(";\n") + 2]


def _load_prefs(stored: str | None) -> dict:
    node = shutil.which("node")
    if node is None:  # pragma: no cover
        pytest.skip("node not available")
    script = (
        f"const _stored = {json.dumps(stored)};\n"
        "global.localStorage = {getItem: () => _stored};\n"
        + _const("BUILD_PREFS_KEY")
        + _const("_BUILD_PREF_DEFAULTS")
        + _fn("_loadBuildPrefs")
        + "console.log(JSON.stringify(_loadBuildPrefs()));\n"
    )
    proc = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_fresh_profile_gets_the_defaults() -> None:
    p = _load_prefs(None)
    assert p["bsLegal"] is True and p["bsSlot"] is True and p["bsHide"] is True
    assert p["bsOwned"] is False and p["bsSort"] == "top"


def test_stored_choices_override_defaults() -> None:
    p = _load_prefs(json.dumps({"bsOwned": True, "bsSort": "usd"}))
    assert p["bsOwned"] is True and p["bsSort"] == "usd"
    assert p["bsLegal"] is True  # unstored key keeps its default


def test_the_old_sort_default_gives_way_but_a_later_choice_stays() -> None:
    assert _load_prefs(json.dumps({"bsSort": "edhrec"}))["bsSort"] == "top"
    assert _load_prefs(json.dumps({"bsSort": "edhrec", "v": 1}))["bsSort"] == "edhrec"


def test_the_role_filter_is_back_on_at_every_step() -> None:
    """Left off once, the Card advantage step recommended Sol Ring and lands."""
    assert _load_prefs(json.dumps({"bsSlot": False, "v": 1}))["bsSlot"] is True
    assert "_buildPrefs.bsSlot = true" in _fn("_renderBuildStep")


def test_corrupt_storage_falls_back_to_defaults() -> None:
    assert _load_prefs("{not json")["bsOwned"] is False


def test_search_panel_renders_from_prefs_not_hardcoded() -> None:
    body = _fn("_buildSearchPanelHtml")
    assert "_buildPrefs" in body
    assert " checked>" not in body  # no hardcoded checked state left


def test_changing_an_option_saves_it() -> None:
    body = JS[JS.index('addEventListener("change"') :]
    body = body[: body.index("\n});\n")]
    assert "_BUILD_PREF_DEFAULTS" in body and "_saveBuildPrefs()" in body
    assert "_runBuildSearch()" in body  # applies at once; there is no Search button
    assert "bsGo" not in JS


def test_wishlist_filters_on_its_own_and_widens_owned() -> None:
    assert _load_prefs("{}")["bsWish"] is False
    search = JS[JS.index("async function _runBuildSearch(") :]
    assert '["#bsOwned", "is:owned"], ["#bsWish", "is:wanted"]' in search
    assert "parts.push(_fAny(from))" in search
    assert 'id="bsWish"' in JS
