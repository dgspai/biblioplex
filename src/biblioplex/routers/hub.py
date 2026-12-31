"""The Hub: decks that share cards, their marks, the to-do list and Switch."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, StringConstraints, field_validator

from biblioplex.errors import ErrorEnvelope
from biblioplex.errors import scryfall_error as _scryfall_error
from biblioplex.hub import service
from biblioplex.routers.cards import get_read_engine
from biblioplex.routers.inventory import _Engine

router = APIRouter(prefix="/hub", tags=["hub"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorEnvelope} for code in (404, 409, 422)
}


class Colour(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    hex: Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$", to_lower=True)]


class ColoursBody(BaseModel):
    scope: Literal["default", "pool"]
    colours: list[Colour] = Field(min_length=1, max_length=12)

    @field_validator("colours")
    @classmethod
    def _unique_names(cls, value: list[Colour]) -> list[Colour]:
        if len({c.name.casefold() for c in value}) != len(value):
            raise ValueError("colour names must be unique")
        return value


class AddedDeck(BaseModel):
    deck_id: UUID
    spot: int | None = Field(default=None, ge=1, le=56)
    stroke: Literal["|", "—", "(", ")"] | None = None
    colour: Colour | None = None
    reuse: bool = Field(
        default=False, description="Take a retired deck's mark although cards need a new sleeve."
    )
    old_ink: Literal["sleeve", "keep"] | None = Field(
        default=None,
        description=(
            "When a saved deck's mark changes: put cards that have the old one in new sleeves, "
            "or keep it and draw the new one beside it."
        ),
    )


class DraftBody(BaseModel):
    added: list[AddedDeck] = Field(default_factory=list, max_length=224)
    retired: list[UUID] = Field(default_factory=list, max_length=224)


class TicksBody(BaseModel):
    ticks: dict[str, bool] = Field(max_length=5000)
    rev: int | None = Field(default=None, description=(
        "The `rev` you last saw, in the draft or in an answer from here. A tick that would undo "
        "a later change is refused. Without it every tick is saved."
    ))


class UndoBody(BaseModel):
    base_version: int


class DoneBody(BaseModel):
    base_version: int
    list_id: str = Field(description="The `list_id` of the draft you looked at.")
    ticks: Annotated[
        list[str],
        Field(max_length=5000, description="The `key` of every action that is ticked in it."),
    ]


class PrintingBody(BaseModel):
    id: int = Field(ge=1, description="The copy's `id` in `GET /hub`.")
    printing: UUID


class SwitchBody(BaseModel):
    from_deck: UUID | None = Field(default=None, alias="from")
    to: UUID | None = None
    list_id: str = Field(description="The `list_id` of the preview you looked at.")


def _error(exc: service.HubError) -> Any:
    return _scryfall_error(exc.status, exc.code, exc.details)


def _str(value: UUID | None) -> str | None:
    return str(value) if value else None


@router.get(
    "",
    summary="The pool, its decks, marks and cards",
    description=(
        "Read only. `pool` is null before the first draft. A deck's `to_do` counts the cards it "
        "still needs work on. A copy is in the first of `ready_decks`, else at `place`; "
        "`to_ready` is the ready deck it is in once the draft is done. Cards that are no longer "
        "owned are `missing`. 422 for a mistyped `q`. MCP tool `get_hub`."
    ),
    responses={422: _ERRORS[422]},
)
async def get_hub(
    q: str | None = Query(
        default=None,
        description=(
            "Narrows `cards` by name text, or by search syntax when it uses a search key "
            "(e.g. `t:artifact`). The rest of the answer stays whole."
        ),
        examples=["sol", "t:artifact"],
    ),
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    """Show the Hub."""
    try:
        async with engine.connect() as conn:
            return await service.overview(conn, q)
    except service.HubError as exc:
        return _error(exc)


@router.get(
    "/candidates",
    summary="Decks that could join the pool",
    description=(
        "Every saved deck that is not in the pool, finished decks first, with its commander, its "
        "number of `cards` and how many of them are already `in_pool`. MCP tool "
        "`list_hub_candidates`."
    ),
)
async def list_hub_candidates(engine: _Engine = Depends(get_read_engine)) -> Any:
    """List decks to add, with what they share with the pool."""
    async with engine.connect() as conn:
        return {"object": "list", "data": await service.candidates(conn)}


@router.put(
    "/colours",
    summary="Set the pen colours, by default or for the pool",
    description=(
        "1 to 12 uniquely named `#rrggbb` colours. `default` is what a new pool copies. "
        "Decks already marked keep their colour. MCP tool `set_hub_colours`."
    ),
    responses=_ERRORS,
)
async def set_hub_colours(
    body: ColoursBody, engine: _Engine = Depends(get_read_engine)
) -> Any:
    """Replace one list of pen colours."""
    colours = [c.model_dump() for c in body.colours]
    try:
        async with engine.begin() as conn:
            await service.set_colours(conn, body.scope, colours)
    except service.HubError as exc:
        return _error(exc)
    return {"object": "hub_colours", "scope": body.scope, "colours": colours}


@router.get(
    "/draft",
    summary="The draft and its to-do list",
    description=(
        "404 when there is no draft. An action's card is in the first of `ready_decks`, else at "
        "`from`; it goes to the ready deck `to_ready`, else to `to`. MCP tool `get_hub_draft`."
    ),
    responses=_ERRORS,
)
async def get_hub_draft(engine: _Engine = Depends(get_read_engine)) -> Any:
    """Show the planned change and what to do with the cards."""
    try:
        async with engine.connect() as conn:
            return await service.read_draft(conn)
    except service.HubError as exc:
        return _error(exc)


@router.put(
    "/draft",
    summary="Replace the draft",
    description=(
        "Takes the whole wanted draft: decks to add and deck ids to retire. Adding a deck that "
        "is already in the pool updates it to its latest version. Omitted spot, stroke and "
        "colour are suggested. A retired deck's mark keeps its colour; 409 when cards would need "
        "a new sleeve for it, unless `reuse` is true. A mark sent for a deck in the pool changes "
        "it and keeps its version; 409 when cards have the old one, unless `old_ink` says what "
        "to do with them. Deck versions are pinned. Creates the pool "
        "on first use. MCP tool `set_hub_draft`."
    ),
    responses=_ERRORS,
)
async def set_hub_draft(body: DraftBody, engine: _Engine = Depends(get_read_engine)) -> Any:
    """Plan a change to the pool."""
    added = [a.model_dump(mode="json") for a in body.added]
    try:
        async with engine.begin() as conn:
            return await service.save_draft(conn, added, [str(d) for d in body.retired])
    except service.HubError as exc:
        return _error(exc)


@router.delete(
    "/draft",
    summary="Discard the draft",
    description="Unconditional and idempotent. MCP tool `discard_hub_draft`.",
)
async def discard_hub_draft(engine: _Engine = Depends(get_read_engine)) -> Any:
    """Throw the planned change away."""
    async with engine.begin() as conn:
        await service.discard_draft(conn)
    return {"object": "hub_draft_deleted"}


@router.patch(
    "/draft/ticks",
    summary="Tick or untick to-do items",
    description=(
        "Tick the cards that are finished; Done saves those. Returns every key that is ticked now, "
        "the new `rev`, and the `refused` keys. MCP tool `tick_hub_draft`."
    ),
    responses=_ERRORS,
)
async def tick_hub_draft(body: TicksBody, engine: _Engine = Depends(get_read_engine)) -> Any:
    """Record which actions are finished."""
    try:
        async with engine.begin() as conn:
            saved = await service.tick(conn, body.ticks, body.rev)
    except service.HubError as exc:
        return _error(exc)
    return {"object": "hub_ticks", **saved}


@router.post(
    "/draft/done",
    summary="Save the ticked cards as the pool's new version",
    description=(
        "Cards without a tick stay in the draft; 422 when none is ticked. A ticked card with a "
        "`to_ready` is then in that ready deck. Send the `list_id` and the ticked keys you have: "
        "409 when either differs from what is stored, or when `base_version` is no longer current, "
        "and nothing is saved. Returns the Hub. "
        "MCP tool `complete_hub_draft`."
    ),
    responses=_ERRORS,
)
async def complete_hub_draft(body: DoneBody, engine: _Engine = Depends(get_read_engine)) -> Any:
    """Record that the ticked cards are marked and in their place."""
    try:
        async with engine.begin() as conn:
            return await service.done(conn, body.base_version, body.list_id, body.ticks)
    except service.HubError as exc:
        return _error(exc)


@router.post(
    "/undo",
    summary="Take back the last Done",
    description=(
        "Removes the pool's last version and restores its draft with the ticks, and what the "
        "ready decks held. `base_version` "
        "is that version. 409 while another change is planned, or when a deck in it was "
        "deleted. Returns the Hub. MCP tool `undo_hub_done`."
    ),
    responses=_ERRORS,
)
async def undo_hub_done(body: UndoBody, engine: _Engine = Depends(get_read_engine)) -> Any:
    """Go back to the to-do list as it was before Done."""
    try:
        async with engine.begin() as conn:
            return await service.undo(conn, body.base_version)
    except service.HubError as exc:
        return _error(exc)


@router.patch(
    "/cards/{oracle_id}",
    summary="Choose which owned printing a copy is",
    description=(
        "`printing` is one of the card's `printings` in `GET /hub`. It takes effect at once, "
        "without a to-do. When every copy of it is in use, the two cards change places. 422 when "
        "it is not owned. Returns the Hub. MCP tool `set_hub_printing`."
    ),
    responses=_ERRORS,
)
async def set_hub_printing(
    oracle_id: UUID, body: PrintingBody, engine: _Engine = Depends(get_read_engine)
) -> Any:
    """Put another version of a card in the pool."""
    try:
        async with engine.begin() as conn:
            return await service.set_printing(conn, str(oracle_id), body.id, str(body.printing))
    except service.HubError as exc:
        return _error(exc)


@router.get(
    "/switch",
    summary="What to move to switch ready decks",
    description=(
        "`from`, `to`, or both. A ready `to` is completed. Writes nothing. "
        "MCP tool `get_hub_switch`."
    ),
    responses=_ERRORS,
)
async def get_hub_switch(
    from_deck: UUID | None = Query(default=None, alias="from"),
    to: UUID | None = Query(default=None),
    engine: _Engine = Depends(get_read_engine),
) -> Any:
    """Preview taking one deck apart and building another."""
    try:
        async with engine.connect() as conn:
            return await service.switch_decks(conn, _str(from_deck), _str(to), apply=False)
    except service.HubError as exc:
        return _error(exc)


@router.post(
    "/switch",
    summary="Record a finished switch",
    description=(
        "Updates the ready decks. Send the preview's `list_id`: 409 when the cards to move have "
        "changed since. MCP tool `switch_hub_decks`."
    ),
    responses=_ERRORS,
)
async def switch_hub_decks(body: SwitchBody, engine: _Engine = Depends(get_read_engine)) -> Any:
    """Make `to` the ready deck in place of `from`."""
    try:
        async with engine.begin() as conn:
            return await service.switch_decks(
                conn, _str(body.from_deck), _str(body.to), apply=True, shown=body.list_id
            )
    except service.HubError as exc:
        return _error(exc)
