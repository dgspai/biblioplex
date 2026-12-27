"""Sort controls on the Inventory and Wishlist lists."""

from __future__ import annotations

import re
from pathlib import Path
from typing import get_args

import pytest

from biblioplex.dsl.card_list_filter import ListSort
from tests.web_assets import app_js

INDEX = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text()


@pytest.fixture(scope="module")
def js() -> str:
    return app_js()


def _fn(js: str, name: str) -> str:
    start = js.index(f"function {name}(")
    return js[start : js.index("\n}\n", start) + 3]


@pytest.mark.parametrize("prefix", ["inv", "wl"])
def test_each_list_offers_every_server_sort_key(prefix: str) -> None:
    start = INDEX.index(f'<select id="{prefix}Sort">')
    block = INDEX[start : INDEX.index("</select>", start)]
    assert re.findall(r'value="(\w+)"', block) == list(get_args(ListSort))
    assert f'<select id="{prefix}SortDir">' in INDEX


def test_every_key_has_a_default_direction(js: str) -> None:
    table = js[js.index("const _LIST_SORT_DIR") :].split("};", 1)[0]
    assert re.findall(r"(\w+): \"(?:asc|desc)\"", table) == [
        *get_args(ListSort), "colour", "type", "marks",  # the last three are the Hub's
    ]


@pytest.mark.parametrize(
    ("refresh", "els"),
    [("refreshInventoryView", "invSortEl, invSortDirEl"), ("refreshWishlistView", "wlSortEl, wlSortDirEl")],
)
def test_sort_goes_to_the_server(js: str, refresh: str, els: str) -> None:
    """Paginated lists: sorting the visible page would strand rows on later pages."""
    assert f"_listSortParams(params, {els})" in _fn(js, refresh)


def test_sort_params_use_the_api_names(js: str) -> None:
    body = _fn(js, "_listSortParams")
    assert 'params.set("sort"' in body and 'params.set("direction"' in body


@pytest.mark.parametrize("view", ["inventory", "wishlist"])
def test_changing_sort_restarts_at_page_one(js: str, view: str) -> None:
    line = next(ln for ln in js.splitlines() if ln.startswith(f'_wireListSort("{view}"'))
    assert "Page = 1" in line
