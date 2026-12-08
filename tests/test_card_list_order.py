"""Sort order for the inventory and wishlist lists."""

from __future__ import annotations

import pytest

from biblioplex.dsl.card_list_filter import card_list_order


@pytest.mark.parametrize(
    ("sort", "direction", "expected"),
    [
        ("name", "asc", "ORDER BY i.card_name ASC NULLS LAST, i.card_name ASC, i.id "),
        ("quantity", "desc", "ORDER BY i.quantity DESC NULLS LAST, i.card_name ASC, i.id "),
        ("usd", "desc", "ORDER BY price_usd DESC NULLS LAST, i.card_name ASC, i.id "),
        ("cmc", "asc", "ORDER BY c.cmc ASC NULLS LAST, i.card_name ASC, i.id "),
        ("edhrec", "asc", "ORDER BY c.edhrec_rank ASC NULLS LAST, i.card_name ASC, i.id "),
    ],
)
def test_card_list_order(sort: str, direction: str, expected: str) -> None:
    assert card_list_order(sort, direction, "i") == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("direction", ["asc; DROP TABLE inventory", "ASC", ""])
def test_card_list_order_rejects_unknown_direction(direction: str) -> None:
    with pytest.raises(KeyError):
        card_list_order("name", direction, "i")  # type: ignore[arg-type]
