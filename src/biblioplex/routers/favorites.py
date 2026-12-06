"""Favorite cards, keyed by oracle id so every printing counts."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import text

from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.routers.cards import get_read_engine
from biblioplex.routers.inventory import _Engine

router = APIRouter(prefix="/favorites", tags=["favorites"])


@router.get(
    "/oracle-ids",
    summary="Flat list of every favorite oracle id",
    description=(
        "Every favorite `oracle_id`, no card payloads. Search `is:favorite` "
        "for the cards themselves. Auto-registered as MCP tool "
        "`list_favorite_oracle_ids`."
    ),
)
async def list_favorite_oracle_ids(engine: _Engine = Depends(get_read_engine)) -> Any:
    """List the oracle ids marked as favorites."""
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT oracle_id FROM favorites"))).all()
    return {"object": "list", "data": [str(r.oracle_id) for r in rows]}


@router.put(
    "/{oracle_id}",
    summary="Mark a card as a favorite",
    description=(
        "Idempotent. 404 when no card has this oracle id. "
        "Auto-registered as MCP tool `add_favorite_card`."
    ),
)
async def add_favorite_card(oracle_id: UUID, engine: _Engine = Depends(get_read_engine)) -> Any:
    """Mark the card with this oracle id as a favorite."""
    oid = str(oracle_id)
    async with engine.begin() as conn:
        card = (
            await conn.execute(
                text("SELECT 1 FROM cards WHERE oracle_id = CAST(:oid AS uuid) LIMIT 1"),
                {"oid": oid},
            )
        ).first()
        if card is None:
            return _scryfall_error(404, "not_found", f"No card with oracle_id {oid}")
        await conn.execute(
            text(
                "INSERT INTO favorites (oracle_id) VALUES (CAST(:oid AS uuid)) "
                "ON CONFLICT DO NOTHING"
            ),
            {"oid": oid},
        )
    return {"object": "favorite", "oracle_id": oid, "favorite": True}


@router.delete(
    "/{oracle_id}",
    summary="Unmark a favorite card",
    description="Idempotent. Auto-registered as MCP tool `remove_favorite_card`.",
)
async def remove_favorite_card(oracle_id: UUID, engine: _Engine = Depends(get_read_engine)) -> Any:
    """Remove the card with this oracle id from the favorites."""
    oid = str(oracle_id)
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM favorites WHERE oracle_id = CAST(:oid AS uuid)"), {"oid": oid}
        )
    return {"object": "favorite", "oracle_id": oid, "favorite": False}
