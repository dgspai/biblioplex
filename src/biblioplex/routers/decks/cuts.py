"""``POST /decks/cuts`` — what to cut from a deck over 100."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from biblioplex.decklist.bracket import game_changer_limit
from biblioplex.decklist.cast_trigger import cast_trigger
from biblioplex.decklist.cuts import suggest_cuts
from biblioplex.decklist.legality import check_legality
from biblioplex.decklist.resolve import resolve_and_fetch_deck_rows
from biblioplex.decklist.sections import parse_sections
from biblioplex.decklist.themes import COMMANDER_TAGS_SQL, commander_tags
from biblioplex.dsl.cards_table import CARDS
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.routers.cards import _Engine, get_read_engine

from ._common import (
    _ERROR_RESPONSE,
    _IN_OIDS,
    DECKLIST_MAX_LEN,
    _commander_name,
    _compute_deck_inventory_coverage,
    _curve_deltas,
    _dead_code,
    _has_wastes,
    _is_land,
    _legality_body_entries,
    _lift_clauses,
    _on_theme,
    _resolve_commanders,
    _tally,
    _telling_themes,
    _theme_cards,
    _union_ci,
    game_changers,
)
from .combos import _COMBOS_SUBSET_SQL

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


class CutsRequest(BaseModel):
    """Body for ``POST /decks/cuts``."""

    decklist: str = Field(..., description="Plaintext decklist, one entry per line.")
    focus: list[str] = Field(
        default_factory=list,
        description=(
            "Deck themes: oracle tags, card types (`enchantment`), `draw on any turn` or "
            "`creature abilities`; "
            "deck cards carrying one rank as on theme."
        ),
        examples=[["cast from exile", "enchantment"]],
    )
    bracket: int | None = Field(
        default=None, ge=1, le=5,
        description="Target bracket. Game changers past its limit rank as cuts.",
    )


router = APIRouter(prefix="/decks", tags=["decks"])


@router.post(
    "/cuts",
    summary="Cut suggestions for a deck over 100",
    description=(
        "Free cuts (extra copies, colour-identity breaks, illegal cards, "
        "cards that make no mana or find no land in this deck), every role slot "
        "with its count, target and cards, and cards ranked (lands last "
        "until past the land target) most-cuttable first with weighted reasons (slot surplus, "
        "curve, "
        "role count, combo piece, shared tags with the commanders, `focus` "
        "themes, EDHREC popularity, ownership, game changers past `bracket`). "
        "Each ranked card's `vs` names "
        "its nearest stronger keeps in the same role and the deciding edge. "
        "`themes` lists the deck cards carrying each `focus` theme. "
        "The ranking plays the cuts out: a role stops counting as surplus once enough "
        "of it is cut. Cards that feed the commander's trigger (land ramp for landfall) "
        "or copy it are kept longer. "
        "Cards whose text is nearest the commanders' read as on theme; plan "
        "cards far from both it and the rest of the deck, as off theme."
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
        texts: list[str | None] = []
        commanders: list[Any] = []
        if commander:
            found = await _resolve_commanders(conn, _commander_name(sections) or commander)
            if isinstance(found, JSONResponse):
                return found
            commanders = found
            commander_ci = _union_ci(found)
            texts = [getattr(c, "oracle_search", None) for c in found]

        resolved, unresolved = await resolve_and_fetch_deck_rows(conn, [e.name for e in entries])
        t = _tally(entries, resolved, unresolved, sections.commander)
        _, missing_cards = await _compute_deck_inventory_coverage(conn, entries, resolved)

        rows_by_lower = {r.input_name.lower(): r.row for r in resolved}
        deck_oids = sorted({str(r.row.oracle_id) for r in resolved})
        combo_names: set[str] = set()
        shared: dict[str, int] = {}
        themes: dict[str, list[str]] = {tag: [] for tag in body.focus}
        scored = await _telling_themes(conn, body.focus, commander_ci)
        lifts: dict[str, tuple[float, str]] = {}
        similar: dict[tuple[str, str], tuple[float, bool]] = {}
        theme_dist: dict[str, float] = {}
        changers: list[str] = []
        if deck_oids:
            if body.bracket is not None:
                changers = await game_changers(conn, deck_oids)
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
                tags = commander_tags(
                    (await conn.execute(text(COMMANDER_TAGS_SQL), {"cmds": cmds})).all()
                )
                shared = {name: len(tags.hits(oid)) for oid, name in name_by_oid.items()}
            themes = await _theme_cards(conn, body.focus, deck_oids)
            clauses = await _lift_clauses(conn, cmds, texts)
            if clauses:
                stmt = select(CARDS.c.name, *(c for *_, c in clauses)).where(_IN_OIDS)
                for name, *hits in (await conn.execute(stmt, {"oids": deck_oids})).all():
                    hit = next((c for c, h in zip(clauses, hits, strict=True) if h), None)
                    if hit:
                        lifts[name.lower()] = hit[:2]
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

    has_wastes = _has_wastes(entries)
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
                "dead": _dead_code(row, commander_ci, has_wastes),
                "edhrec_rank": getattr(row, "edhrec_rank", None),
            }
        )

    limit_gc = game_changer_limit(body.bracket)
    result = suggest_cuts(
        cards=cards,
        counts=t.counts,
        targets=t.targets,
        curve_deltas=_curve_deltas(t.curve),
        violations=verdict.violations,
        combo_names=combo_names,
        missing={m["name"].lower() for m in missing_cards if m["qty_owned"] == 0},
        commander_tags=shared,
        total=sum(e.qty for e in entries),
        focus_tags=_on_theme(themes, scored),
        lifts=lifts,
        similar=similar,
        theme_dist=theme_dist,
        land_target=t.land_target,
        trigger=cast_trigger(texts),
        game_changers=changers,
        past_bracket=max(0, len(changers) - limit_gc) if limit_gc is not None else 0,
    )
    result["themes"] = {tag: sorted(names) for tag, names in themes.items()}
    result["unresolved"] = unresolved
    return result
