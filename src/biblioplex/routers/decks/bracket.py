"""``POST /decks/bracket`` — D14.4.

Rough heuristic estimate of the WOTC Commander bracket 1-5 for a
decklist.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from biblioplex.decklist.bracket import SIGNALS, estimate_bracket
from biblioplex.decklist.resolve import resolve_and_fetch_deck_rows
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.routers.cards import _Engine, get_read_engine

from .._combo_requires import REQUIRES_CTE, REQUIRES_LATERAL, requires_payload
from ._common import _ERROR_RESPONSE, DECKLIST_MAX_LEN, _maindeck_entries


class BracketRequest(BaseModel):
    """Body for ``POST /decks/bracket``."""

    decklist: str = Field(..., description="Plaintext decklist, one entry per line.")


_COMBOS_COUNT_SQL = (
    "WITH " + REQUIRES_CTE +  # noqa: S608 (constants only)
    "SELECT co.id AS combo_id, req.requires, co.prereqs, co.results, "
    "       ( "
    "         SELECT array_agg(cd.name ORDER BY t.ord) "
    "         FROM unnest(co.oracle_ids) WITH ORDINALITY t(oid, ord) "
    "         JOIN cards cd ON cd.oracle_id = t.oid "
    "       ) AS card_names "
    "FROM combos co " + REQUIRES_LATERAL +
    "WHERE co.oracle_ids <@ CAST(:deck_oids AS uuid[]) AND req.missing = 0 "
    "ORDER BY co.id"
)


def _tagged(*tags: str) -> str:
    slugs = ", ".join(f"'{t}'" for t in tags)
    return (
        "EXISTS (SELECT 1 FROM oracle_tags t "  # noqa: S608 (constants only)
        f"WHERE t.oracle_id = c.oracle_id AND t.tag IN ({slugs}))"
    )


# Tagger has no fast-mana tag: free mana, or one mana that makes more. Sol Ring
# is in every deck, so it says nothing.
_FAST_MANA = (
    "c.predicted_labels @> ARRAY['ramp'] AND c.name <> 'Sol Ring' "
    "AND c.type_line ~ '^(Legendary )?(Artifact|Instant|Sorcery)' "
    f"AND ((c.cmc = 0 AND {_tagged('manaless-value')}) "
    f"OR (c.cmc = 1 AND {_tagged('adds-multiple-mana', 'ritual')}))"
)
# Land search (fetchlands, Cultivate, Path) is tagged `tutor` too; not a bracket tutor.
_SIGNALS_SQL = (
    "SELECT c.oracle_id, s.signal FROM cards c CROSS JOIN LATERAL (VALUES "  # noqa: S608
    "('game_changers', c.raw->>'game_changer' = 'true'), "
    f"('fast_mana', {_FAST_MANA}), "
    f"('mld', {_tagged('mass-land-denial')}), "
    f"('tutors', {_tagged('tutor')} AND NOT {_tagged('tutor-land')}), "
    f"('extra_turns', {_tagged('extra-turn')})"
    ") s(signal, hit) WHERE c.oracle_id = ANY(CAST(:deck_oids AS uuid[])) AND s.hit"
)


router = APIRouter(prefix="/decks", tags=["decks"])


@router.post(
    "/bracket",
    summary="Estimate the WOTC Commander bracket 1–5 for a decklist",
    description=(
        "Rough heuristic per WOTC's bracket system. Signals: "
        "game-changer count, fast mana, MLD, tutors, extra-turn spells, "
        "and combos ingested from Commander Spellbook. The rubric is "
        "qualitative — treat as a rough estimate. See "
        "`docs/deck-bracket.md` for the ladder + signal definitions."
    ),
    responses={422: _ERROR_RESPONSE},
)
async def decklist_bracket(
    body: BracketRequest,
    request: Request,
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    """Implement D14.4."""
    decklist = body.decklist
    if not decklist or not decklist.strip():
        return _scryfall_error(422, "bad_request", "decklist is required")
    if len(decklist) > DECKLIST_MAX_LEN:
        return _scryfall_error(422, "bad_request", "decklist too long")

    entries = _maindeck_entries(decklist)
    names = [e.name for e in entries]

    async with engine.connect() as conn:  # type: ignore[attr-defined]
        resolved_rows, unresolved = await resolve_and_fetch_deck_rows(conn, names)
        combos_out: list[dict[str, Any]] = []
        signal_cards: dict[str, list[str]] = {sig: [] for sig in SIGNALS}
        if resolved_rows:
            deck_oids = sorted({str(r.row.oracle_id) for r in resolved_rows})
            for row in (
                await conn.execute(text(_COMBOS_COUNT_SQL), {"deck_oids": deck_oids})
            ).all():
                reqs = requires_payload(row.requires)
                combos_out.append(
                    {
                        "id": row.combo_id,
                        "cards": list(row.card_names or []),
                        "produces": list(row.results or []),
                        "prereqs": row.prereqs,
                        # Unverifiable templates still count toward the bracket.
                        "unchecked": any(not r["checked"] for r in reqs),
                    }
                )

            name_by_oid = {str(r.row.oracle_id): r.row.name for r in resolved_rows}
            for row in (await conn.execute(text(_SIGNALS_SQL), {"deck_oids": deck_oids})).all():
                signal_cards[row.signal].append(name_by_oid[str(row.oracle_id)])

    estimate = estimate_bracket(
        {sig: len(hits) for sig, hits in signal_cards.items()},
        combos=len(combos_out),
        combos_enabled=bool(request.app.state.settings.combos_source_url),
    )
    cards = {sig: sorted(hits) for sig, hits in signal_cards.items()}
    return {
        "object": "deck_bracket",
        "bracket": estimate.bracket,
        "signals": estimate.signals,
        "game_changers": cards["game_changers"],
        "notes": estimate.notes,
        "cards": cards,
        "combos": combos_out,
        "unresolved": unresolved,
    }
