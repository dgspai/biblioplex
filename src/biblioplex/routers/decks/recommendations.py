"""``POST /decks/recommendations`` — cards that fit the deck, scored 0-100, in three sections."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from biblioplex.decklist.cast_trigger import cast_trigger
from biblioplex.decklist.recommendations import Candidate, rank_sections
from biblioplex.decklist.resolve import resolve_and_fetch_deck_rows
from biblioplex.decklist.sections import parse_sections
from biblioplex.dsl.cards_table import CARD_PAYLOAD, CARDS
from biblioplex.dsl.compiler import UnsupportedOperatorError, compile_ast
from biblioplex.dsl.parser import ParseError, parse
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.routers.cards import SEARCH_Q_MAX_LEN, _decorate, _Engine, get_read_engine

from ._common import (
    _ERROR_RESPONSE,
    DECKLIST_MAX_LEN,
    _commander_name,
    _curve_deltas,
    _is_land,
    _resolve_commanders,
    _tally,
    _union_ci,
)

# Oracle tags shared with the commander, rare tags weighted up (idf), against the
# commander's own total. Synonyms (tribal/typal, plurals, hyphens) fold into
# one; cycle-* tags are noise.
_SYNERGY_SQL = (
    "WITH vocab AS ("
    "  SELECT tag AS raw, regexp_replace("
    "    replace(replace(tag, 'tribal', 'typal'), '-', ' '), 's$', '') AS tag "
    "  FROM (SELECT DISTINCT tag FROM oracle_tags) d WHERE tag NOT LIKE 'cycle%'), "
    "ct AS (SELECT DISTINCT v.tag FROM oracle_tags o JOIN vocab v ON v.raw = o.tag "
    "  WHERE o.oracle_id = CAST(:cmd AS uuid)), "
    "hit AS MATERIALIZED (SELECT DISTINCT o.oracle_id, v.tag "
    "  FROM vocab v JOIN ct USING (tag) JOIN oracle_tags o ON o.tag = v.raw), "
    "freq AS (SELECT tag, ln((SELECT count(*) FROM cards) / count(*)::float) AS w "
    "  FROM hit GROUP BY tag) "
    "SELECT h.oracle_id, sum(f.w) AS score, (SELECT sum(w) FROM freq) AS best, "
    "  array_agg(h.tag ORDER BY f.w DESC) AS tags "
    "FROM hit h JOIN freq f USING (tag) GROUP BY h.oracle_id "
    "ORDER BY score DESC LIMIT 1000"  # ponytail: the long tail shares only generic tags
)

# ponytail: unfiltered HNSW top-40 per deck spell; ~0.5s for 60 seeds. Filtering
# inside the LATERAL defeats the index (1.5s for 8 seeds); the filter runs later.
_LIKE_SQL = (
    "WITH seeds AS (SELECT name, embedding FROM cards "
    "  WHERE oracle_id = ANY(CAST(:seed_oids AS uuid[])) AND embedding IS NOT NULL), "
    "nn AS (SELECT s.name AS seed, n.id, n.sim FROM seeds s CROSS JOIN LATERAL ("
    "  SELECT c.id, 1 - (c.embedding <=> s.embedding) AS sim FROM cards c "
    "  ORDER BY c.embedding <=> s.embedding LIMIT 40) n) "
    "SELECT id, sum(sim) AS sim, array_agg(seed ORDER BY sim DESC) AS seeds "
    "FROM nn GROUP BY id"
)

_THEMES_SQL = (
    "SELECT oracle_id, array_agg(tag ORDER BY array_position(CAST(:focus AS text[]), tag)) AS tags "
    "FROM oracle_tags WHERE tag = ANY(CAST(:focus AS text[])) GROUP BY oracle_id"
)

# The one card each almost-complete combo lacks. Combos that also need a
# generic card ("1x Persist Creature") are left to /decks/near-combos.
_FINISH_SQL = (
    "SELECT gap.oid AS oracle_id, count(*)::int AS n FROM combos co "
    "CROSS JOIN LATERAL (SELECT (array_agg(o))[1] AS oid, count(*) AS n "
    "  FROM unnest(co.oracle_ids) o WHERE NOT o = ANY(CAST(:deck_oids AS uuid[]))) gap "
    "WHERE co.oracle_ids && CAST(:deck_oids AS uuid[]) AND gap.n = 1 "
    "AND NOT EXISTS (SELECT 1 FROM combo_requires r WHERE r.combo_id = co.id) "
    "GROUP BY gap.oid"
)
_COMBO_BRACKET = 4  # below it, one combo is already too many

_MAX_RANK_SQL = "SELECT max(edhrec_rank) AS m FROM cards"

_NOT_IN_DECK = text("NOT (cards.oracle_id = ANY(CAST(:deck_oids AS uuid[])))")
_IN_SYNERGY = text("cards.oracle_id = ANY(CAST(:syn_oids AS uuid[]))")
_IN_GOALS = text("cards.oracle_id = ANY(CAST(:goal_oids AS uuid[]))")
_IN_LIKE = text("cards.id = ANY(CAST(:like_ids AS uuid[]))")
_IN_IDS = text("cards.id = ANY(CAST(:ids AS uuid[]))")
_IS_FAVORITE = compile_ast(parse("is:favorite"), CARDS)

RECOMMENDATIONS_LIMIT_MAX = 50
RECOMMENDATIONS_LIMIT_DEFAULT = 12


class RecommendationsRequest(BaseModel):
    """Body for ``POST /decks/recommendations``."""

    decklist: str = Field(
        ..., description="Plaintext decklist; a Commander section sets the commander."
    )
    q: str | None = Field(
        default=None,
        description=(
            "Search-syntax filter over the candidates, e.g. `is:owned pred:ramp`. "
            "Default: `f:commander id<=<commander colours> -t:land`."
        ),
    )
    focus: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Deck themes (oracle tags); cards carrying one score higher.",
        examples=[["synergy-treasure"]],
    )
    bracket: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description="Target bracket. Below 4, cards that complete a combo get no lift.",
    )


router = APIRouter(prefix="/decks", tags=["decks"])


def _default_q(ci: list[str] | None) -> str:
    if ci is None:
        return "f:commander -t:land"
    return f"f:commander id<={''.join(ci).lower() or 'c'} -t:land"


@router.post(
    "/recommendations",
    summary="Cards that fit the deck, scored 0-100",
    description=(
        "Cards matching `q` and not already in the deck, each with a deterministic "
        "`score` (0-100) = 35 synergy (oracle tags shared with the commander, rare "
        "tags weighted up, lifted by `focus` themes and by completing a combo) + 30 fit "
        "(fills slots and mana values under target) + 20 likeness (embedding similarity "
        "to the deck's spells) + 15 popularity (EDHREC rank). "
        "`score_parts` gives each part on 0-1. Cards are filed under their stronger "
        "signal: `commander`, `similar`, else `staples`; best first, with a "
        "short `reason`. `limit` is per section."
    ),
    responses={422: _ERROR_RESPONSE},
)
async def decklist_recommendations(
    request: Request,
    body: RecommendationsRequest,
    limit: int = Query(default=RECOMMENDATIONS_LIMIT_DEFAULT, ge=1, le=RECOMMENDATIONS_LIMIT_MAX),
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    """Gather candidates, score them, fetch the winners' card payloads."""
    decklist = body.decklist
    if not decklist or not decklist.strip():
        return _scryfall_error(422, "bad_request", "decklist is required")
    if len(decklist) > DECKLIST_MAX_LEN:
        return _scryfall_error(422, "bad_request", "decklist too long")
    if body.q is not None and len(body.q) > SEARCH_Q_MAX_LEN:
        return _scryfall_error(422, "bad_request", "q too long")

    sections = parse_sections(decklist)
    commander = sections.commander[0].name if sections.commander else None

    async with engine.connect() as conn:  # type: ignore[attr-defined]
        ci: list[str] | None = None
        trigger = None
        if commander:
            found = await _resolve_commanders(conn, _commander_name(sections) or commander)
            if isinstance(found, JSONResponse):
                return found
            ci = _union_ci(found)
            trigger = cast_trigger(getattr(c, "oracle_search", None) for c in found)

        q = body.q if body.q and body.q.strip() else _default_q(ci)
        default_filter = getattr(request.app.state, "search_default_filter", None)
        if default_filter:
            q = f"({q}) {default_filter}"
        try:
            where = compile_ast(parse(q), CARDS)
        except UnsupportedOperatorError as exc:
            return _scryfall_error(422, "unsupported_operator", str(exc))
        except (ParseError, ValueError) as exc:
            return _scryfall_error(422, "bad_request", str(exc))

        names = [e.name for e in sections.commander + sections.main]
        resolved, unresolved = await resolve_and_fetch_deck_rows(conn, names)
        t = _tally(sections.main, resolved, unresolved, sections.commander)
        # At target a land is surplus: a spell in its place still fills something.
        deltas = {**t.deltas, "land": 1 if t.counts["land"] >= t.land_target else -1}
        deck_oids = sorted({str(r.row.oracle_id) for r in resolved})
        seed_oids = sorted({str(r.row.oracle_id) for r in resolved if not _is_land(r.row)})
        cmd = next(
            (r.row for r in resolved if r.input_name.lower() == (commander or "").lower()), None
        )

        synergy: dict[str, tuple[float, list[str]]] = {}
        if cmd is not None:
            for r in (await conn.execute(text(_SYNERGY_SQL), {"cmd": str(cmd.oracle_id)})).all():
                synergy[str(r.oracle_id)] = (r.score / r.best if r.best else 0.0, list(r.tags))
        like: dict[str, tuple[float, list[str]]] = {
            str(r.id): (float(r.sim), list(r.seeds))
            for r in (await conn.execute(text(_LIKE_SQL), {"seed_oids": seed_oids})).all()
        }
        themes: dict[str, list[str]] = {}
        if body.focus:
            for r in (await conn.execute(text(_THEMES_SQL), {"focus": body.focus})).all():
                themes[str(r.oracle_id)] = list(r.tags)
        finish: dict[str, int] = {}
        if body.bracket is None or body.bracket >= _COMBO_BRACKET:
            for r in (await conn.execute(text(_FINISH_SQL), {"deck_oids": deck_oids})).all():
                finish[str(r.oracle_id)] = r.n
        max_rank = (await conn.execute(text(_MAX_RANK_SQL))).one().m or 0

        staples = (
            sa.select(CARDS.c.id)
            .where(where, _NOT_IN_DECK, CARDS.c.edhrec_rank.is_not(None))
            .order_by(CARDS.c.edhrec_rank)
            .limit(limit * 3)
            .correlate(None)
        )
        slim = sa.select(
            CARDS.c.id, CARDS.c.oracle_id, CARDS.c.name, CARDS.c.predicted_labels,
            CARDS.c.cmc, CARDS.c.mana_cost, CARDS.c.type_line, CARDS.c.edhrec_rank,
            CARDS.c.id.in_(staples).label("staple"),
            _IS_FAVORITE.label("favorite"),
        ).where(
            where, _NOT_IN_DECK,
            sa.or_(_IN_SYNERGY, _IN_GOALS, _IN_LIKE, CARDS.c.id.in_(staples), _IS_FAVORITE),
        )
        rows = (await conn.execute(slim, {
            "deck_oids": deck_oids, "syn_oids": list(synergy), "like_ids": list(like),
            "goal_oids": [*themes, *finish],
        })).all()

        candidates = []
        for r in rows:
            front = (r.type_line or "").split(" // ")[0]
            syn, tags = synergy.get(str(r.oracle_id), (0.0, []))
            sim, seeds = like.get(str(r.id), (0.0, []))
            candidates.append(Candidate(
                id=str(r.id), name=r.name,
                labels=["land"] if "Land" in front else list(r.predicted_labels or []),
                cmc=t.cost(front, r.cmc, r.mana_cost), edhrec_rank=r.edhrec_rank,
                synergy=syn, likeness=sim, tags=tags, seeds=seeds, staple=bool(r.staple),
                favorite=bool(r.favorite),
                themes=themes.get(str(r.oracle_id), []), combos=finish.get(str(r.oracle_id), 0),
                triggers=trigger(r.type_line or "", r.cmc) if trigger else None,
            ))
        ranked = rank_sections(
            candidates, deltas, _curve_deltas(t.curve), max_rank=max_rank, limit=limit
        )

        chosen = [c["id"] for s in ranked for c in s["cards"]]
        full = sa.select(
            CARDS.c.id, CARD_PAYLOAD, CARDS.c.predicted_labels, CARDS.c.label_scores
        ).where(_IN_IDS)
        cards = {
            str(r.id): _decorate(r.raw, r.predicted_labels, r.label_scores)
            for r in (await conn.execute(full, {"ids": chosen})).all()
        } if chosen else {}

    for s in ranked:
        s["cards"] = [{**cards[c["id"]], **c} for c in s["cards"] if c["id"] in cards]
    return {"object": "recommendations", "sections": ranked, "unresolved": unresolved}
