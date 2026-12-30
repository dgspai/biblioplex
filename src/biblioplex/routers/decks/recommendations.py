"""``POST /decks/recommendations`` — cards that fit the deck, scored 0-100, in three sections."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from biblioplex.decklist.bracket import game_changer_limit
from biblioplex.decklist.cast_trigger import cast_trigger
from biblioplex.decklist.dead_cards import DEAD_TEXT, discounts_other_colors
from biblioplex.decklist.land_fit import land_synergy
from biblioplex.decklist.recommendations import THEME_BOOST, Candidate, rank_sections
from biblioplex.decklist.resolve import resolve_and_fetch_deck_rows
from biblioplex.decklist.sections import parse_sections
from biblioplex.decklist.themes import COMMANDER_TAGS_SQL, commander_tags
from biblioplex.dsl.cards_table import CARD_PAYLOAD, CARDS
from biblioplex.dsl.compiler import (
    UnsupportedOperatorError,
    compile_ast,
    compile_theme,
    theme_subtype,
)
from biblioplex.dsl.parser import parse
from biblioplex.errors import UserError
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.routers.cards import SEARCH_Q_MAX_LEN, _decorate, _Engine, get_read_engine

from ._common import (
    _ERROR_RESPONSE,
    DECKLIST_MAX_LEN,
    _commander_name,
    _curve_deltas,
    _dead_code,
    _has_wastes,
    _is_land,
    _lift_clauses,
    _resolve_commanders,
    _spell_pool_q,
    _tally,
    _telling_themes,
    _union_ci,
    game_changers,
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

# A deck runs many copies of a basic, so one already in it is still a candidate.
_BASIC = CARDS.c.type_line.ilike("basic %land%")
_NOT_IN_DECK = sa.or_(
    text("NOT (cards.oracle_id = ANY(CAST(:deck_oids AS uuid[])))"), _BASIC
)
_IN_SYNERGY = text("cards.oracle_id = ANY(CAST(:syn_oids AS uuid[]))")
_IN_GOALS = text("cards.oracle_id = ANY(CAST(:goal_oids AS uuid[]))")
_IN_LIKE = text("cards.id = ANY(CAST(:like_ids AS uuid[]))")
_IN_IDS = text("cards.id = ANY(CAST(:ids AS uuid[]))")
_IS_FAVORITE = compile_ast(parse("is:favorite"), CARDS)
_IS_GAME_CHANGER = compile_ast(parse("is:gamechanger"), CARDS)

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
        description=(
            "Deck themes: oracle tags, card types (`enchantment`), `draw on any turn` or "
            "`creature abilities`; "
            "cards carrying one score higher."
        ),
        examples=[["synergy-treasure", "enchantment"]],
    )
    bracket: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description=(
            "Target bracket. Below 4, cards that complete a combo get no lift, and a game changer "
            "past the bracket's limit shows only when nothing else matches."
        ),
    )


router = APIRouter(prefix="/decks", tags=["decks"])


@router.post(
    "/recommendations",
    summary="Cards that fit the deck, scored 0-100",
    description=(
        "Cards matching `q` and not already in the deck, each with a deterministic "
        "`score` (0-100) = 35 synergy (oracle tags shared with the commander, near-identical "
        "tags counted once, rare ones weighted up, lifted by `focus` themes, by "
        "completing a combo and by feeding or copying the commander's trigger) + 30 fit "
        "(fills slots and mana values under target) + 20 likeness (embedding similarity "
        "to the deck's spells) + 15 popularity (EDHREC rank). A theme most of the pool "
        "carries lifts nothing. A land's synergy is the deck colours it makes (60%), how it "
        "enters (20%) and its tags and themes (20%), with no likeness. A card that makes no "
        "mana or finds no land in this deck shows only when nothing else matches, at 0 with "
        "the `reason`. "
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
        cmd_oids: list[str] = []
        trigger = None
        texts: list[str | None] = []
        if commander:
            found = await _resolve_commanders(conn, _commander_name(sections) or commander)
            if isinstance(found, JSONResponse):
                return found
            ci = _union_ci(found)
            cmd_oids = [str(c.oracle_id) for c in found]
            texts = [getattr(c, "oracle_search", None) for c in found]
            trigger = cast_trigger(texts)

        q = body.q if body.q and body.q.strip() else _spell_pool_q(ci)
        default_filter = getattr(request.app.state, "search_default_filter", None)
        if default_filter:
            q = f"({q}) {default_filter}"
        try:
            where = compile_ast(parse(q), CARDS)
        except UnsupportedOperatorError as exc:
            return _scryfall_error(422, "unsupported_operator", exc.details)
        except UserError as exc:
            return _scryfall_error(422, "bad_request", exc.details)

        names = [e.name for e in sections.commander + sections.main]
        resolved, unresolved = await resolve_and_fetch_deck_rows(conn, names)
        t = _tally(sections.main, resolved, unresolved, sections.commander)
        deck_oids = sorted({str(r.row.oracle_id) for r in resolved})
        seed_oids = sorted({str(r.row.oracle_id) for r in resolved if not _is_land(r.row)})
        tags = commander_tags(
            (await conn.execute(text(COMMANDER_TAGS_SQL), {"cmds": cmd_oids})).all()
            if cmd_oids else []
        )
        like: dict[str, tuple[float, list[str]]] = {
            str(r.id): (float(r.sim), list(r.seeds))
            for r in (await conn.execute(text(_LIKE_SQL), {"seed_oids": seed_oids})).all()
        }
        focus = [compile_theme(t, CARDS) for t in body.focus]
        scored = await _telling_themes(conn, body.focus, ci)
        column = {theme: f"theme_{i}" for i, theme in enumerate(body.focus)}
        lifts = await _lift_clauses(conn, cmd_oids, texts)
        has_wastes = _has_wastes(sections.main)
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
            CARDS.c.oracle_search, CARDS.c.produced_mana, CARDS.c.land_profile,
            sa.or_(CARDS.c.id.in_(staples), _BASIC).label("staple"),
            _IS_FAVORITE.label("favorite"),
            _IS_GAME_CHANGER.label("game_changer"),
            *(clause.label(f"theme_{i}") for i, clause in enumerate(focus)),
            *(clause.label(f"lift_{i}") for i, (_, _, clause) in enumerate(lifts)),
        ).where(
            where, _NOT_IN_DECK,
            sa.or_(_IN_SYNERGY, _IN_GOALS, _IN_LIKE, CARDS.c.id.in_(staples), _BASIC, _IS_FAVORITE,
                   *focus, *(clause for *_, clause in lifts)),
        )
        rows = (await conn.execute(slim, {
            "deck_oids": deck_oids, "syn_oids": list(tags.of), "like_ids": list(like),
            "goal_oids": list(finish),
        })).all()

        limit_gc = game_changer_limit(body.bracket)
        no_more_gc = False
        if limit_gc is not None:
            held = await game_changers(conn, deck_oids)
            no_more_gc = len(held) >= limit_gc

        # At target a land is surplus: a spell in its place still fills something.
        deltas = {**t.deltas, "land": 1 if t.counts["land"] >= t.land_target else -1}
        typal = any(theme_subtype(theme) for theme in body.focus)
        candidates = []
        for r in rows:
            front = (r.type_line or "").split(" // ")[0]
            oid = str(r.oracle_id)
            sim, seeds = like.get(str(r.id), (0.0, []))
            lift, lift_reason = next(
                ((b, why) for i, (b, why, _) in enumerate(lifts) if getattr(r, f"lift_{i}")),
                (0.0, ""),
            )
            is_land = "Land" in front
            hits = tags.hits(oid)
            on_themes = [theme for theme in scored if getattr(r, column[theme])]
            synergy = tags.synergy(oid)
            if is_land:
                # A land is judged on its mana, so its themes and tags are only an extra.
                synergy = land_synergy(
                    r.oracle_search or "", (r.land_profile or {}).get("etb", "untapped"),
                    r.produced_mana, ci,
                    extra=synergy + THEME_BOOST * len(on_themes), typal=typal,
                    has_wastes=has_wastes,
                )
                hits, on_themes, sim = [*on_themes, *hits], [], 0.0
            labels = list(r.predicted_labels or [])
            if not r.produced_mana and discounts_other_colors(r.oracle_search or "", ci):
                labels = [label for label in labels if label != "ramp"]
            candidates.append(Candidate(
                id=str(r.id), name=r.name,
                labels=["land"] if is_land else labels,
                cmc=t.cost(front, r.cmc, r.mana_cost), edhrec_rank=r.edhrec_rank,
                synergy=synergy, likeness=sim, tags=hits, seeds=seeds,
                staple=bool(r.staple),
                favorite=bool(r.favorite),
                themes=on_themes,
                combos=finish.get(oid, 0),
                triggers=trigger(r.type_line or "", r.cmc) if trigger and not is_land else None,
                lift=lift, lift_reason=lift_reason,
                dead=DEAD_TEXT.get(_dead_code(r, ci, has_wastes), "") or (
                    f"past bracket {body.bracket}" if no_more_gc and r.game_changer else ""
                ),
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
