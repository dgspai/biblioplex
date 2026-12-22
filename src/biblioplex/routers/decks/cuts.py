"""``POST /decks/cuts`` — what to cut from a deck over 100."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from biblioplex.decklist.cast_trigger import cast_trigger
from biblioplex.decklist.cuts import suggest_cuts
from biblioplex.decklist.legality import check_legality
from biblioplex.decklist.resolve import resolve_and_fetch_deck_rows
from biblioplex.decklist.sections import parse_sections
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.routers.cards import _Engine, get_read_engine

from ._common import (
    _ERROR_RESPONSE,
    DECKLIST_MAX_LEN,
    _commander_name,
    _compute_deck_inventory_coverage,
    _curve_deltas,
    _is_land,
    _legality_body_entries,
    _resolve_commanders,
    _tally,
    _union_ci,
)
from .combos import _COMBOS_SUBSET_SQL

# Trivia tags ("card-names", "cycle", "triggered-ability") sit on thousands of
# cards and would make nearly every card "fit"; only distinctive ones count.
_DISTINCTIVE_TAG_CARDS = 2000
_COMMANDER_TAGS_SQL = (
    "SELECT t.oracle_id, count(DISTINCT t.tag)::int AS n FROM oracle_tags t "
    "JOIN oracle_tags c ON c.tag = t.tag AND c.oracle_id = ANY(CAST(:cmds AS uuid[])) "
    "WHERE t.oracle_id = ANY(CAST(:deck_oids AS uuid[])) "
    "AND (SELECT count(*) FROM oracle_tags x WHERE x.tag = c.tag) <= :max_tag_cards "
    "AND NOT t.oracle_id = ANY(CAST(:cmds AS uuid[])) "
    "GROUP BY t.oracle_id"
)
_FOCUS_TAGS_SQL = (
    "SELECT DISTINCT tag, oracle_id FROM oracle_tags "
    "WHERE tag = ANY(CAST(:focus AS text[])) "
    "AND oracle_id = ANY(CAST(:deck_oids AS uuid[]))"
)

# Every nonland pair in the deck: embedding distance, and whether the rules
# text matches with each card's own name blanked (a functional reprint).
_SIMILAR_SQL = (
    "WITH d AS (SELECT lower(name) AS n, embedding, replace(oracle_search, name, '~') AS t "
    "FROM cards WHERE id = ANY(CAST(:ids AS uuid[])) AND embedding IS NOT NULL) "
    "SELECT a.n AS a, b.n AS b, (a.embedding <=> b.embedding)::float AS dist, "
    "coalesce(a.t = b.t, false) AS same FROM d a JOIN d b ON a.n < b.n"
)

# Each deck card's distance to the nearest commander, by oracle-text embedding.
_THEME_SQL = (
    "SELECT lower(d.name) AS n, min(d.embedding <=> c.embedding)::float AS dist "
    "FROM cards d, cards c WHERE d.id = ANY(CAST(:ids AS uuid[])) "
    "AND c.id = ANY(CAST(:cmds AS uuid[])) "
    "AND d.embedding IS NOT NULL AND c.embedding IS NOT NULL GROUP BY lower(d.name)"
)


async def _tag_hits(
    conn: Any, sql: str, params: dict[str, Any], name_by_oid: dict[str, str]
) -> dict[str, int]:
    """{lowered deck card name: tag hits} for an oracle_tags count query."""
    rows = (await conn.execute(text(sql), params)).all()
    return {
        name_by_oid[str(r.oracle_id)]: r.n for r in rows if str(r.oracle_id) in name_by_oid
    }


class CutsRequest(BaseModel):
    """Body for ``POST /decks/cuts``."""

    decklist: str = Field(..., description="Plaintext decklist, one entry per line.")
    focus: list[str] = Field(
        default_factory=list,
        description="Deck themes (oracle tags); deck cards carrying one rank as on theme.",
        examples=[["cast from exile"]],
    )


router = APIRouter(prefix="/decks", tags=["decks"])


@router.post(
    "/cuts",
    summary="Cut suggestions for a deck over 100",
    description=(
        "Free cuts (extra copies, colour-identity breaks, illegal cards, "
        "lands that make no mana the commander allows), every role slot "
        "with its count, target and cards, and cards ranked (lands only past "
        "the land target) most-cuttable first with weighted reasons (slot surplus, curve, "
        "role count, combo piece, shared tags with the commanders, `focus` "
        "tags, EDHREC popularity, ownership). Each ranked card's `vs` names "
        "its nearest stronger keeps in the same role and the deciding edge. "
        "`themes` lists the deck cards carrying each `focus` tag. "
        "Cards whose text is nearest the commanders' read as on theme; plan "
        "cards farthest from it, as off theme."
    ),
    responses={422: _ERROR_RESPONSE},
)
async def decklist_cuts(
    body: CutsRequest,
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    """Gather deck facts and hand them to ``suggest_cuts``."""
    decklist = body.decklist
    if not decklist or not decklist.strip():
        return _scryfall_error(422, "bad_request", "decklist is required")
    if len(decklist) > DECKLIST_MAX_LEN:
        return _scryfall_error(422, "bad_request", "decklist too long")

    sections = parse_sections(decklist)
    entries = sections.main
    commander = sections.commander[0].name if sections.commander else None
    body_entries = _legality_body_entries(sections)

    async with engine.connect() as conn:  # type: ignore[attr-defined]
        commander_ci: list[str] | None = None
        commanders: list[Any] = []
        if commander:
            found = await _resolve_commanders(conn, _commander_name(sections) or commander)
            if isinstance(found, JSONResponse):
                return found
            commanders = found
            commander_ci = _union_ci(found)

        resolved, unresolved = await resolve_and_fetch_deck_rows(conn, [e.name for e in entries])
        t = _tally(entries, resolved, unresolved, sections.commander)
        _, missing_cards = await _compute_deck_inventory_coverage(conn, entries, resolved)

        rows_by_lower = {r.input_name.lower(): r.row for r in resolved}
        deck_oids = sorted({str(r.row.oracle_id) for r in resolved})
        combo_names: set[str] = set()
        commander_tags: dict[str, int] = {}
        themes: dict[str, list[str]] = {tag: [] for tag in body.focus}
        similar: dict[tuple[str, str], tuple[float, bool]] = {}
        theme_dist: dict[str, float] = {}
        if deck_oids:
            combo_rows = (
                await conn.execute(text(_COMBOS_SUBSET_SQL), {"deck_oids": deck_oids})
            ).all()
            combo_names = {n.lower() for row in combo_rows for n in row.card_names or []}
            name_by_oid = {str(r.row.oracle_id): r.row.name.lower() for r in resolved}
            cmds = [
                str(rows_by_lower[e.name.lower()].oracle_id)
                for e in sections.commander
                if e.name.lower() in rows_by_lower
            ]
            if cmds:
                params = {
                    "cmds": cmds,
                    "deck_oids": deck_oids,
                    "max_tag_cards": _DISTINCTIVE_TAG_CARDS,
                }
                commander_tags = await _tag_hits(conn, _COMMANDER_TAGS_SQL, params, name_by_oid)
            if body.focus:
                params = {"focus": body.focus, "deck_oids": deck_oids}
                display = {str(r.row.oracle_id): r.row.name for r in resolved}
                for hit in (await conn.execute(text(_FOCUS_TAGS_SQL), params)).all():
                    themes[hit.tag].append(display[str(hit.oracle_id)])
            ids = sorted(
                {
                    str(r.row.id)
                    for r in resolved
                    if not _is_land(r.row) and str(r.row.oracle_id) not in cmds
                }
            )
            pairs = (await conn.execute(text(_SIMILAR_SQL), {"ids": ids})).all()
            similar = {(p.a, p.b): (p.dist, p.same) for p in pairs}
            cmd_ids = [
                str(rows_by_lower[e.name.lower()].id)
                for e in sections.commander
                if e.name.lower() in rows_by_lower
            ]
            if cmd_ids:
                params = {"ids": ids, "cmds": cmd_ids}
                theme = (await conn.execute(text(_THEME_SQL), params)).all()
                theme_dist = {t.n: t.dist for t in theme}

    qty_by_lower: dict[str, int] = {}
    for e in body_entries:
        qty_by_lower[e.name.lower()] = qty_by_lower.get(e.name.lower(), 0) + e.qty
    verdict = check_legality(
        qty_by_lower=qty_by_lower,
        rows_by_lower=rows_by_lower,
        fmt="commander",
        commander_ci=commander_ci,
        unresolved=unresolved,
        commanders=commanders,
    )

    cards = []
    for key, qty in qty_by_lower.items():
        row = rows_by_lower.get(key)
        if row is None:
            continue
        cards.append(
            {
                "name": row.name,
                "qty": qty,
                "labels": list(row.predicted_labels or []),
                "is_land": _is_land(row),
                "cmc": row.cmc,
                "cost": t.cost(row.type_line or "", row.cmc, row.mana_cost),
                "type_line": row.type_line,
                "land_profile": row.land_profile,
                "produced_mana": getattr(row, "produced_mana", None),
                "edhrec_rank": getattr(row, "edhrec_rank", None),
            }
        )

    result = suggest_cuts(
        cards=cards,
        counts=t.counts,
        targets=t.targets,
        curve_deltas=_curve_deltas(t.curve),
        commander_ci=commander_ci,
        violations=verdict.violations,
        combo_names=combo_names,
        missing={m["name"].lower() for m in missing_cards if m["qty_owned"] == 0},
        commander_tags=commander_tags,
        total=sum(e.qty for e in entries),
        focus_tags={n.lower() for names in themes.values() for n in names},
        similar=similar,
        theme_dist=theme_dist,
        land_target=t.land_target,
        trigger=cast_trigger(getattr(c, "oracle_search", None) for c in commanders),
    )
    result["themes"] = {tag: sorted(names) for tag, names in themes.items()}
    result["unresolved"] = unresolved
    return result
