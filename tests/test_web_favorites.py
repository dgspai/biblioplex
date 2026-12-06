"""Favorites in the web UI: heart marker on every row, toggle in the detail pane."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "web" / "js"
CORE = (JS / "00-core.js").read_text()
CARDS = (JS / "10-cards.js").read_text()
INV = (JS / "50-inventory.js").read_text()
BUILD = (JS / "90-build.js").read_text()

FAV = "f1"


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


def _render(tmp_path: Path, call: str) -> str:
    out = _node(
        tmp_path,
        _fn(CORE, "escapeHtml")
        + "const ICON_BOX = '[box]', ICON_STAR = '[star]', ICON_HEART = '[heart]';\n"
        + f"let _ownedOracleIds = new Set(), _wantedOracleIds = new Set(), _favoriteOracleIds = new Set(['{FAV}']);\n"
        + _fn(INV, "_ownedBadge") + _fn(INV, "_favBtn")
        + f"console.log(JSON.stringify({call}));",
    )
    assert isinstance(out, str)
    return out


def test_favorite_shows_a_visible_heart_marker(tmp_path: Path) -> None:
    html = _render(tmp_path, f"_ownedBadge('{FAV}')")
    assert "[heart]" in html and "fav-icon" in html and 'aria-label="Favorite"' in html


def test_marker_wrapper_is_kept_even_when_empty_so_it_can_be_repainted(tmp_path: Path) -> None:
    html = _render(tmp_path, "_ownedBadge('other')")
    assert html.startswith('<span class="coll-icons" data-oracle="other">')
    assert "[heart]" not in html
    assert _render(tmp_path, "_ownedBadge('')") == ""


def test_toggle_reflects_and_names_the_state(tmp_path: Path) -> None:
    on = _render(tmp_path, f"_favBtn('{FAV}')")
    off = _render(tmp_path, "_favBtn('other')")
    assert 'aria-pressed="true"' in on and f'data-fav="{FAV}"' in on and "[heart]" in on
    assert 'aria-pressed="false"' in off
    assert _render(tmp_path, "_favBtn('')") == ""


def test_repaint_rewrites_every_marker_wrapper() -> None:
    body = _fn(INV, "_repaintOwnedBadges")
    assert ".coll-icons[data-oracle]" in body and "_ownedBadge(" in body
    assert ".owned-badge" not in body  # the old selector never matched the icons


def test_favorites_load_at_startup_and_toggle_writes_through_the_api() -> None:
    assert '"/favorites/oracle-ids"' in _fn(INV, "loadFavoriteOracleIds")
    assert "\nloadFavoriteOracleIds();" in INV
    toggle = _fn(INV, "_toggleFavorite")
    assert '"PUT"' in toggle and '"DELETE"' in toggle and "/api/favorites/" in toggle
    assert "_repaintOwnedBadges()" in toggle and "aria-pressed" in toggle


def test_detail_pane_has_the_toggle_in_its_header() -> None:
    assert "_favBtn(card.oracle_id)" in CORE
    assert "[data-fav]" in _fn(CARDS, "wireDetailClicks")


def test_builder_rows_show_the_marker_in_both_views() -> None:
    assert _fn(BUILD, "_buildCardRows").count("_ownedBadge(c.oracle_id)") == 2
