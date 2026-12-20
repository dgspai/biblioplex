"""``POST /decks/bracket`` — D14.4.

Rough heuristic estimate of the WOTC Commander bracket 1-5 for a
decklist.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from biblioplex.decklist.bracket import (
    LAND_TUTOR_TAG,
    SIGNAL_TAG_SLUGS,
    estimate_bracket,
    to_payload,
)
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


# D15.25 — one query lists (oracle_id, slug) for every bracket signal that
# has an ``otag:`` equivalent (fast_mana / mld / tutors / extra_turns);
# counts and per-signal card names both derive from it. GAME_CHANGERS stays
# name-based via ``estimate_bracket`` since it has no Tagger equivalent.
# Bug.27 rule: `CAST(:X AS TYPE)` not `:X::TYPE` (text() drops the bindparam).
_BRACKET_TAG_COUNTS_SQL = (
    "SELECT DISTINCT t.oracle_id, t.tag "
    "FROM oracle_tags t "
    "WHERE t.oracle_id = ANY(CAST(:deck_oids AS uuid[])) "
    "  AND t.tag IN ("
    "    :slug_fast_mana, :slug_mld, :slug_tutors, :slug_extra_turns"
    "  )"
    "  AND NOT (t.tag = :slug_tutors AND EXISTS ("
    "    SELECT 1 FROM oracle_tags l WHERE l.oracle_id = t.oracle_id AND l.tag = :slug_land_tutor"
    "  ))"
)


router = APIRouter(prefix="/decks", tags=["decks"])


@router.post(
    "/bracket",
    summary="Estimate the WOTC Commander bracket 1–5 for a decklist (D14.4)",
    description=(
        "Rough heuristic per WOTC's Sept-2024 bracket system. Signals: "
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
        tag_cards: dict[str, list[str]] = {sig: [] for sig in SIGNAL_TAG_SLUGS}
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

            # D15.25: fire ONE aggregate over oracle_tags for the four
            # tag-based bracket signals. Slugs come from the shared
            # SIGNAL_TAG_SLUGS map so a Tagger slug rename lands in one
            # place. When oracle_tags is empty (fresh deployment, tag
            # ingest not yet run), the counts fall through as 0.
            tag_params = {
                "deck_oids": deck_oids,
                "slug_fast_mana": SIGNAL_TAG_SLUGS["fast_mana"],
                "slug_mld": SIGNAL_TAG_SLUGS["mld"],
                "slug_tutors": SIGNAL_TAG_SLUGS["tutors"],
                "slug_extra_turns": SIGNAL_TAG_SLUGS["extra_turns"],
                "slug_land_tutor": LAND_TUTOR_TAG,
            }
            name_by_oid = {str(r.row.oracle_id): r.row.name for r in resolved_rows}
            slug_to_signal = {v: k for k, v in SIGNAL_TAG_SLUGS.items()}
            for row in (await conn.execute(text(_BRACKET_TAG_COUNTS_SQL), tag_params)).all():
                tag_cards[slug_to_signal[row.tag]].append(name_by_oid[str(row.oracle_id)])
    tag_signal_counts = {sig: len(names) for sig, names in tag_cards.items()}

    deck_names_lower = [r.row.name.lower() for r in resolved_rows]
    # Bug.8: preserve the original casing in `game_changer_names` so
    # the wire response reads `"Cyclonic Rift"`, not `"cyclonic rift"`.
    original_by_lower = {r.row.name.lower(): r.row.name for r in resolved_rows}
    # D15.18: flag combos as deployment-disabled when COMBOS_SOURCE_URL is
    # empty so a cEDH deck on a default deployment isn't silently capped
    # at bracket 3 with no explanation.
    combos_enabled = bool(request.app.state.settings.combos_source_url)
    estimate = estimate_bracket(
        deck_names_lower,
        combos=len(combos_out),
        original_by_lower=original_by_lower,
        combos_enabled=combos_enabled,
        tag_signal_counts=tag_signal_counts,
    )
    payload = to_payload(estimate)
    payload["cards"] = {
        **{sig: sorted(names) for sig, names in tag_cards.items()},
        "game_changers": payload["game_changers"],
    }
    payload["combos"] = combos_out
    payload["unresolved"] = unresolved
    return payload
