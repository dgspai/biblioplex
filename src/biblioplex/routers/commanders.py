"""Commander discovery — D17.2 `GET /commanders/suggest`.

Closes the "I want an Aristocrats commander in Mardu" gap for MCP
agents. Filter `cards.is_commander = true`; optional `colors` (WUBRG
string) enforces `color_identity <@ :ci`; optional `tags` (comma-list
of Scryfall Tagger slugs) ANDs one `EXISTS` per slug against the
`oracle_tags` side table. Order by `edhrec_rank ASC NULLS LAST`,
secondary `id ASC`.

Response: Scryfall `List` envelope (no `total_cards` — the caller
usually wants the top-N and paginates via `limit`, not `page`).

The DSL near-equivalent is
`/cards/search?q=is:commander id<=WUB otag:aristocrats&order=edhrec` —
this endpoint bakes the same recipe behind a MCP-first URL that agents
find without guessing the DSL sugar.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Protocol

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, literal, select, text, union_all

from biblioplex.decklist.partners import can_pair
from biblioplex.decklist.themes import (
    COMMANDER_TAGS_SQL,
    REWARDED_KEYWORDS_SQL,
    commander_tags,
    theme_ideas,
)
from biblioplex.dsl.cards_table import CARDS
from biblioplex.dsl.compiler import compile_ast, compile_theme
from biblioplex.dsl.parser import parse
from biblioplex.errors import ErrorEnvelope
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.projection import ProjectionError, parse_projection, project
from biblioplex.routers.decks._common import _resolve_commanders, _telling_themes, _union_ci

_ERROR_RESPONSE: dict[str, Any] = {
    "model": ErrorEnvelope,
    "description": "Scryfall-shaped error envelope.",
}


class _Engine(Protocol):
    def connect(self) -> object: ...


def get_read_engine(request: Request) -> _Engine:
    engine: _Engine = request.app.state.read_engine
    return engine


router = APIRouter(prefix="/commanders", tags=["commanders"])


_WUBRG_SET = frozenset("WUBRG")


def _parse_ci(raw: str) -> list[str] | None:
    """Normalize a WUBRG string to canonical upper-case letters; `C` adds no colour.

    Any other char → `None` (422 at the router). Case-insensitive
    on input. Empty input is a legitimate no-op signal for the caller
    (translated to "no CI filter" upstream), not an error.
    """
    letters: list[str] = []
    for ch in raw.upper().replace("C", ""):
        if ch not in _WUBRG_SET:
            return None
        if ch not in letters:
            letters.append(ch)
    return letters


@router.get(
    "/suggest",
    summary="Suggest commanders by oracle tags + color identity",
    description=(
        "Filter `is_commander = true`; optional `colors` (WUBRG string) "
        "narrows to commanders whose color identity fits within the "
        "selected colors, or matches them with `exact`; `owned` keeps your cards; "
        "optional `tags` (comma-list of Scryfall Tagger "
        "slugs) requires every slug to be present on the card. Sorted "
        "by `edhrec_rank ASC NULLS LAST`. Unknown tag slugs silently "
        "return zero rows — agents commonly guess slugs and 422 would "
        "be user-hostile."
    ),
    responses={422: _ERROR_RESPONSE},
)
async def suggest_commanders(
    tags: str | None = Query(
        default=None,
        description=(
            "Comma-separated Scryfall Tagger slugs (case-insensitive; "
            "AND-joined). Example: `sacrifice-outlet,graveyard-recursion`."
        ),
        examples=["ramp", "sacrifice-outlet,graveyard-recursion"],
    ),
    colors: str | None = Query(
        default=None,
        description=(
            "WUBRG string; matches commanders whose `color_identity` fits "
            "within these colors (subset). `C` alone: colourless only. Case-insensitive."
        ),
        examples=["WUB", "RG"],
    ),
    exact: bool = Query(
        default=False, description="Only commanders of exactly `colors`, no fewer."
    ),
    owned: bool = Query(default=False, description="Only commanders in the inventory."),
    limit: int = Query(
        default=25,
        ge=1,
        le=175,
        description="Max commanders to return (1–175, default 25).",
    ),
    fields: str | None = Query(
        default=None,
        description=(
            "Comma-separated dotted-path projection per §7. Shorter alias "
            "for `?projection=` — both names accept identical CSV syntax; "
            "when both are supplied, `fields` wins (D15.29)."
        ),
        examples=["name,color_identity"],
    ),
    projection: str | None = Query(
        default=None,
        include_in_schema=False,
    ),
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    """Compile the filter set to one SELECT and return a Scryfall `List`."""
    # D15.29 — `?fields=` alias wins when both supplied.
    projection = fields if fields is not None else projection
    where_parts: list[str] = ["c.is_commander = true"]
    params: dict[str, Any] = {"limit": limit}

    if colors is not None and colors.strip():
        parsed = _parse_ci(colors.strip())
        if parsed is None:
            return _scryfall_error(
                422,
                "bad_request",
                f"invalid colors '{colors}' (use WUBRG letters)",
            )
        where_parts.append("c.color_identity <@ CAST(:ci AS text[])")
        if exact:
            where_parts.append("c.color_identity @> CAST(:ci AS text[])")
        params["ci"] = parsed

    if owned:
        where_parts.append(
            "EXISTS (SELECT 1 FROM inventory i "
            "WHERE i.oracle_id = c.oracle_id AND i.quantity > 0)"
        )

    if tags is not None and tags.strip():
        slugs = [s.strip().lower() for s in tags.split(",") if s.strip()]
        for i, slug in enumerate(slugs):
            key = f"tag_{i}"
            where_parts.append(
                f"EXISTS (SELECT 1 FROM oracle_tags ot "  # noqa: S608
                f"WHERE ot.oracle_id = c.oracle_id AND ot.tag = :{key})"
            )
            params[key] = slug

    where_sql = " AND ".join(where_parts)
    stmt = text(
        "SELECT c.raw, c.predicted_labels, c.label_scores "  # noqa: S608
        "FROM cards c "
        f"WHERE {where_sql} "
        "ORDER BY c.edhrec_rank ASC NULLS LAST, c.id ASC "
        "LIMIT :limit"
    )

    async with engine.connect() as conn:  # type: ignore[attr-defined]
        result = await conn.execute(stmt, params)
        rows = result.mappings().all()

    projection_paths: list[list[str | int]] | None
    if projection is not None and projection.strip():
        try:
            projection_paths = parse_projection(projection)
        except ProjectionError as exc:
            return _scryfall_error(422, "invalid_projection", exc.details)
    else:
        projection_paths = None

    data: list[dict[str, Any]] = []
    for row in rows:
        raw = dict(row["raw"]) if row["raw"] else {}
        raw["predicted_labels"] = list(row["predicted_labels"] or [])
        raw["label_scores"] = dict(row["label_scores"] or {})
        entry = project(raw, projection_paths) if projection_paths else raw
        data.append(entry)

    return {
        "object": "list",
        "data": data,
        "has_more": len(data) == limit,
    }


_PARTNER_POOL_SQL = text(
    "SELECT c.raw, c.name, c.type_line, c.oracle_search FROM cards c "
    "WHERE c.oracle_search ~* '(partner|choose a background|doctor''s companion)' "
    "OR c.type_line ~* '(background|time lord doctor)' "
    "ORDER BY c.edhrec_rank ASC NULLS LAST, c.id ASC"
)
_CARD_BY_NAME_SQL = text(
    "SELECT name, type_line, oracle_search FROM cards WHERE LOWER(name) = LOWER(:name)"
)


@router.get(
    "/partners",
    summary="Cards that can be a second commander alongside `name`",
    description=(
        "Partner, Partner with, Partner—<group> (Friends forever, ...), "
        "Choose a Background and Doctor's companion pairings. Empty list "
        "when `name` cannot share the command zone. Sorted by "
        "`edhrec_rank`. Errors: 404 `not_found`."
    ),
    responses={404: _ERROR_RESPONSE, 422: _ERROR_RESPONSE},
)
async def commander_partners(
    name: str = Query(..., description="Commander card name (case-insensitive)."),
    fields: str | None = Query(
        default=None, description="Comma-separated projection.", examples=["name,color_identity"]
    ),
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    try:
        paths = parse_projection(fields) if fields and fields.strip() else None
    except ProjectionError as exc:
        return _scryfall_error(422, "invalid_projection", exc.details)
    async with engine.connect() as conn:  # type: ignore[attr-defined]
        me = (await conn.execute(_CARD_BY_NAME_SQL, {"name": name})).mappings().one_or_none()
        if me is None:
            return _scryfall_error(404, "not_found", f"No card found with name '{name}'")
        pool = (await conn.execute(_PARTNER_POOL_SQL)).mappings().all()
    a = SimpleNamespace(**me)
    data = [
        project(dict(r["raw"]), paths) if paths else dict(r["raw"])
        for r in pool
        if can_pair(a, SimpleNamespace(**{k: r[k] for k in ("name", "type_line", "oracle_search")}))
    ]
    return {"object": "list", "data": data, "has_more": False}


@router.get(
    "/themes",
    summary="Deck themes a commander suggests",
    description=(
        "Card types the commander names, `creature abilities` when it gains or discounts them, "
        "`draw on any turn` when it counts draws, keywords it rewards (`proliferate`), then its "
        "oracle tags, rarest first, near-identical tags folded into one; a theme most of the "
        "pool carries is left out. `owned` and `total` "
        "count the Commander-legal cards in its colours. Pass a `theme` to `focus` on "
        "`/decks/recommendations` or `/decks/cuts`, or search it with `theme:\"...\"`."
    ),
    responses={422: _ERROR_RESPONSE},
)
async def commander_themes(
    name: str = Query(..., description="Commander name; join two partners with ` // `."),
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    async with engine.connect() as conn:  # type: ignore[attr-defined]
        found = await _resolve_commanders(conn, name)
        if isinstance(found, JSONResponse):
            return found
        cmds = {"cmds": [str(c.oracle_id) for c in found]}
        rows = await conn.execute(text(COMMANDER_TAGS_SQL), cmds)
        rewarded = await conn.execute(text(REWARDED_KEYWORDS_SQL), cmds)
        ideas = theme_ideas(
            [c.oracle_search for c in found], commander_tags(rows.all()),
            keywords=[r.keyword for r in rewarded.all()],
        )
        useful = await _telling_themes(conn, ideas, _union_ci(found))
        ideas = [t for t in ideas if t in useful]
        if not ideas:
            return {"object": "list", "data": [], "has_more": False}
        ci = "".join(_union_ci(found)).lower() or "c"
        legal = compile_ast(parse(f"f:commander id<={ci}"), CARDS)
        owned = compile_ast(parse("is:owned"), CARDS)
        # One count per theme: each hashes its own tag instead of probing it card by card.
        counts = (await conn.execute(union_all(*(
            select(literal(i), func.count(literal(1)).filter(owned), func.count(literal(1)))
            .where(legal, compile_theme(t, CARDS))
            for i, t in enumerate(ideas)
        )))).all()
    data = [
        {"theme": ideas[i], "owned": have, "total": total}
        for i, have, total in sorted(tuple(c) for c in counts) if total
    ]
    return {"object": "list", "data": data, "has_more": False}
