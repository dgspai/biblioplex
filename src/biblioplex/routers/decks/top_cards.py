"""``POST /decks/top-cards`` — spells that fit the deck, in three sections."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from biblioplex.decklist.resolve import resolve_and_fetch_deck_rows
from biblioplex.decklist.sections import parse_sections
from biblioplex.decklist.top_cards import (
    Ranked,
    assemble_sections,
    by_fit,
    similar_reason,
    tags_reason,
)
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.routers.cards import _decorate, _Engine, get_read_engine

from ._common import (
    _ERROR_RESPONSE,
    DECKLIST_MAX_LEN,
    _curve_deltas,
    _is_land,
    _resolve_commander_ci,
    _tally,
)

# Nonland Commander-legal spells inside the colour identity, not in the deck.
_ELIGIBLE = (
    "c.legalities->>'commander' = 'legal' "
    r"AND c.type_line !~* '\mland\M' "
    "AND (CAST(:ci AS text[]) IS NULL OR c.color_identity <@ CAST(:ci AS text[])) "
    "AND NOT (c.oracle_id = ANY(CAST(:deck_oids AS uuid[]))) "
    "AND (NOT CAST(:owned AS boolean) OR EXISTS ("
    "  SELECT 1 FROM inventory i WHERE i.oracle_id = c.oracle_id AND i.quantity > 0)) "
)

# Oracle tags shared with the commander, rare tags weighted up (idf). Synonym
# tags (tribal/typal, plurals, hyphens) fold into one; cycle-* tags are noise.
_COMMANDER_SQL = (
    "WITH vocab AS ("  # noqa: S608 (constants only)
    "  SELECT tag AS raw, regexp_replace("
    "    replace(replace(tag, 'tribal', 'typal'), '-', ' '), 's$', '') AS tag "
    "  FROM (SELECT DISTINCT tag FROM oracle_tags) d WHERE tag NOT LIKE 'cycle%'), "
    "ct AS (SELECT DISTINCT v.tag FROM oracle_tags o JOIN vocab v ON v.raw = o.tag "
    "  WHERE o.oracle_id = CAST(:cmd AS uuid)), "
    "hit AS MATERIALIZED (SELECT DISTINCT o.oracle_id, v.tag "
    "  FROM vocab v JOIN ct USING (tag) JOIN oracle_tags o ON o.tag = v.raw), "
    "freq AS (SELECT tag, count(*) AS n FROM hit GROUP BY tag), "
    "score AS (SELECT h.oracle_id, "
    "  sum(ln((SELECT count(*) FROM cards) / f.n::float)) AS score, "
    "  array_agg(h.tag ORDER BY f.n) AS tags "
    "  FROM hit h JOIN freq f USING (tag) GROUP BY h.oracle_id) "
    "SELECT c.raw, c.predicted_labels, c.label_scores, s.tags "
    "FROM score s JOIN cards c ON c.oracle_id = s.oracle_id "
    f"WHERE {_ELIGIBLE}"
    "ORDER BY s.score DESC, c.edhrec_rank ASC NULLS LAST LIMIT :n"
)

# ponytail: unfiltered HNSW top-40 per seed, filtered after; ~0.5s for 60 seeds.
# Filtering inside the LATERAL defeats the index (1.5s for 8 seeds).
_SIMILAR_SQL = (
    "WITH seeds AS (SELECT name, embedding FROM cards "  # noqa: S608 (constants only)
    "  WHERE oracle_id = ANY(CAST(:seed_oids AS uuid[])) AND embedding IS NOT NULL), "
    "nn AS (SELECT s.name AS seed, n.id, n.sim FROM seeds s CROSS JOIN LATERAL ("
    "  SELECT c.id, 1 - (c.embedding <=> s.embedding) AS sim FROM cards c "
    "  ORDER BY c.embedding <=> s.embedding LIMIT 40) n) "
    "SELECT c.raw, c.predicted_labels, c.label_scores, "
    "  array_agg(nn.seed ORDER BY nn.sim DESC) AS seeds "
    "FROM nn JOIN cards c ON c.id = nn.id "
    f"WHERE {_ELIGIBLE}"
    "GROUP BY c.id ORDER BY sum(nn.sim) DESC LIMIT :n"
)

_STAPLES_SQL = (
    "SELECT c.raw, c.predicted_labels, c.label_scores FROM cards c "  # noqa: S608
    f"WHERE {_ELIGIBLE}AND c.edhrec_rank IS NOT NULL "
    "ORDER BY c.edhrec_rank ASC LIMIT :n"
)

TOP_CARDS_LIMIT_MAX = 50
TOP_CARDS_LIMIT_DEFAULT = 12


class TopCardsRequest(BaseModel):
    """Body for ``POST /decks/top-cards``."""

    decklist: str = Field(
        ..., description="Plaintext decklist; a Commander section sets the commander."
    )
    owned: bool = Field(default=False, description="Only cards in the inventory.")


router = APIRouter(prefix="/decks", tags=["decks"])


@router.post(
    "/top-cards",
    summary="Spells that fit the deck",
    description=(
        "Three sections of nonland, Commander-legal spells inside the commander's "
        "colour identity and not already in the deck. `commander`: oracle tags shared "
        "with the commander, rare tags weighted up. `similar`: embedding neighbours of "
        "the deck's spells, ranked by how many of them a card is near. `staples`: "
        "EDHREC rank. Each card appears once, in its first section, with a short "
        "`reason`. Within each section, cards that fill a slot or curve bucket "
        "under target rank first and cards adding to a surplus last. `owned` "
        "restricts to the inventory; `limit` is per section."
    ),
    responses={422: _ERROR_RESPONSE},
)
async def decklist_top_cards(
    body: TopCardsRequest,
    limit: int = Query(default=TOP_CARDS_LIMIT_DEFAULT, ge=1, le=TOP_CARDS_LIMIT_MAX),
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    """Run the three section queries and assemble them."""
    decklist = body.decklist
    if not decklist or not decklist.strip():
        return _scryfall_error(422, "bad_request", "decklist is required")
    if len(decklist) > DECKLIST_MAX_LEN:
        return _scryfall_error(422, "bad_request", "decklist too long")

    sections = parse_sections(decklist)
    commander = sections.commander[0].name if sections.commander else None
    names = [e.name for e in sections.commander + sections.main]

    async with engine.connect() as conn:  # type: ignore[attr-defined]
        ci: list[str] | None = None
        if commander:
            found = await _resolve_commander_ci(conn, commander)
            if isinstance(found, JSONResponse):
                return found
            ci = found
        resolved, unresolved = await resolve_and_fetch_deck_rows(conn, names)
        t = _tally(sections.main, resolved, unresolved)
        params: dict[str, Any] = {
            "ci": ci,
            "deck_oids": sorted({str(r.row.oracle_id) for r in resolved}),
            "owned": body.owned,
            "n": limit * 3,
        }
        seeds = sorted({str(r.row.oracle_id) for r in resolved if not _is_land(r.row)})
        cmd = next(
            (r.row for r in resolved if r.input_name.lower() == (commander or "").lower()), None
        )
        curve = _curve_deltas(t.curve)

        async def ranked(sql: str, extra: dict[str, Any], reason: Any) -> Ranked:
            rows = (await conn.execute(text(sql), {**params, **extra})).all()
            pairs = [
                (_decorate(r.raw, r.predicted_labels, r.label_scores), reason(r)) for r in rows
            ]
            return by_fit(pairs, t.deltas, curve)

        by_commander: Ranked = []
        if cmd is not None:
            by_commander = await ranked(
                _COMMANDER_SQL, {"cmd": str(cmd.oracle_id)}, lambda r: tags_reason(r.tags)
            )
        similar = await ranked(
            _SIMILAR_SQL, {"seed_oids": seeds}, lambda r: similar_reason(r.seeds)
        )
        staples = await ranked(_STAPLES_SQL, {}, lambda r: "")

    return {
        "object": "top_cards",
        "sections": assemble_sections(
            commander=by_commander, similar=similar, staples=staples, limit=limit
        ),
        "unresolved": unresolved,
    }
