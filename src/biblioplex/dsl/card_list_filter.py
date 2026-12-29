"""Filter for inventory and wishlist lists: search syntax or plain name text.

A query using at least one known search key ("t:dragon usd<2") runs through the
DSL. Anything else, or a DSL query that does not compile, stays a card-name
substring, so names like "Circle of Protection: Red" or "Fire // Ice" still match.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol

import sqlalchemy as sa

from biblioplex.dsl.cards_table import CARDS
from biblioplex.dsl.compiler import ALL_KNOWN_KEYS, compile_ast
from biblioplex.dsl.parser import And, Expr, KeyValue, Not, Or, parse
from biblioplex.errors import UserError

ListSort = Literal["name", "quantity", "usd", "cmc", "edhrec"]
ListDirection = Literal["asc", "desc"]

# `price_usd` is the listing's SELECT alias; the rest need `cards c` joined.
_SORT_COLUMN = {
    "name": "{a}.card_name",
    "quantity": "{a}.quantity",
    "usd": "price_usd",
    "cmc": "c.cmc",
    "edhrec": "c.edhrec_rank",
}
# Allowlist, not .upper(): only literal SQL reaches the ORDER BY.
_SORT_DIRECTION = {"asc": "ASC", "desc": "DESC"}


class _Connection(Protocol):
    async def execute(self, statement: Any, parameters: Any = None) -> Any: ...


def _uses_known_key(node: Expr) -> bool:
    if isinstance(node, KeyValue):
        return node.key.lower() in ALL_KNOWN_KEYS
    if isinstance(node, Not):
        return _uses_known_key(node.child)
    if isinstance(node, And | Or):
        return any(_uses_known_key(c) for c in node.children)
    return False


def dsl_where(q: str) -> Any | None:
    """Condition on CARDS for `q`, or None when `q` is name text."""
    try:
        ast = parse(q)
        return compile_ast(ast, CARDS) if _uses_known_key(ast) else None
    except ValueError:
        return None


def dsl_error(q: str) -> str | None:
    """Why `q` is not valid search syntax, if it looks like some."""
    try:
        parse(q)
    except UserError as exc:
        return exc.details
    return None


def dsl_select(q: str, table: str) -> sa.Select[Any] | None:
    """Oracle ids in `table` matching `q`, or None when `q` is name text."""
    where = dsl_where(q)
    if where is None:
        return None
    listed: sa.Select[Any] = sa.select(sa.column("oracle_id")).select_from(sa.table(table))
    return sa.select(CARDS.c.oracle_id).where(where, CARDS.c.oracle_id.in_(listed))


async def card_list_where(
    conn: _Connection, q: str | None, alias: str, table: str, params: dict[str, Any]
) -> str:
    """WHERE clause for `table AS alias`; adds its bind values to `params`."""
    q = (q or "").strip()
    if not q:
        return ""
    stmt = dsl_select(q, table)
    if stmt is None:
        params["q"] = f"%{q}%"
        return f"WHERE {alias}.card_name ILIKE :q "
    params["ids"] = list((await conn.execute(stmt)).scalars().all())
    return f"WHERE {alias}.oracle_id = ANY(CAST(:ids AS uuid[])) "


def card_list_order(sort: ListSort, direction: ListDirection, alias: str) -> str:
    """ORDER BY for `table AS alias`; name then id keep pages stable."""
    column = _SORT_COLUMN[sort].format(a=alias)
    order = _SORT_DIRECTION[direction]
    return f"ORDER BY {column} {order} NULLS LAST, {alias}.card_name ASC, {alias}.id "
