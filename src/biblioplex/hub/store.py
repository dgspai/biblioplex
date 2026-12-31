"""SQL for the Hub tables, and the deck reads it needs."""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from biblioplex.decks import service as deck_service
from biblioplex.dsl.card_list_filter import dsl_where
from biblioplex.dsl.cards_table import CARDS
from biblioplex.hub.plan import EMPTY_STATE, Held, upgrade

_Connection = Any


async def _one(conn: _Connection, sql: str, **params: Any) -> Any:
    return (await conn.execute(text(sql), params)).mappings().one_or_none()


async def _run(conn: _Connection, sql: str, **params: Any) -> None:
    await conn.execute(text(sql), params)


async def lock(conn: _Connection) -> None:
    """Serialise Hub writes until the transaction ends."""
    await _run(conn, "SELECT pg_advisory_xact_lock(hashtext('biblioplex.hub'))")


async def get_pool(conn: _Connection) -> dict[str, Any] | None:
    row = await _one(conn, "SELECT id, name, colours FROM pools ORDER BY created_at LIMIT 1")
    return {**row, "id": str(row["id"])} if row else None


async def create_pool(
    conn: _Connection, name: str, colours: list[dict[str, str]]
) -> dict[str, Any]:
    row = await _one(
        conn,
        "INSERT INTO pools (name, colours) VALUES (:name, CAST(:colours AS jsonb)) RETURNING id",
        name=name,
        colours=json.dumps(colours),
    )
    return {"id": str(row["id"]), "name": name, "colours": colours}


async def set_pool_colours(
    conn: _Connection, pool_id: str, colours: list[dict[str, str]]
) -> None:
    await _run(
        conn,
        "UPDATE pools SET colours = CAST(:colours AS jsonb) WHERE id = CAST(:pool AS uuid)",
        pool=pool_id,
        colours=json.dumps(colours),
    )


async def get_default_colours(conn: _Connection) -> list[dict[str, str]] | None:
    row = await _one(conn, "SELECT colours FROM hub_settings WHERE id = 1")
    return list(row["colours"]) if row else None


async def set_default_colours(conn: _Connection, colours: list[dict[str, str]]) -> None:
    await _run(
        conn,
        "INSERT INTO hub_settings (id, colours) VALUES (1, CAST(:colours AS jsonb)) "
        "ON CONFLICT (id) DO UPDATE SET colours = EXCLUDED.colours",
        colours=json.dumps(colours),
    )


async def latest_version(conn: _Connection, pool_id: str) -> tuple[int, dict[str, Any]]:
    row = await _one(
        conn,
        "SELECT version, state FROM pool_versions WHERE pool_id = CAST(:pool AS uuid) "
        "ORDER BY version DESC LIMIT 1",
        pool=pool_id,
    )
    return (row["version"], upgrade(row["state"])) if row else (0, EMPTY_STATE)


async def version_state(conn: _Connection, pool_id: str, version: int) -> dict[str, Any]:
    row = await _one(
        conn,
        "SELECT state FROM pool_versions WHERE pool_id = CAST(:pool AS uuid) "
        "AND version = :version",
        pool=pool_id,
        version=version,
    )
    return upgrade(row["state"]) if row else EMPTY_STATE


async def update_state(
    conn: _Connection, pool_id: str, version: int, state: dict[str, Any]
) -> None:
    """Only for what changes on the cards without a Done: which printing is in a sleeve."""
    await _run(
        conn,
        "UPDATE pool_versions SET state = CAST(:state AS jsonb) "
        "WHERE pool_id = CAST(:pool AS uuid) AND version = :version",
        pool=pool_id,
        version=version,
        state=json.dumps(state),
    )


async def delete_version(conn: _Connection, pool_id: str, version: int) -> None:
    await _run(
        conn,
        "DELETE FROM pool_versions WHERE pool_id = CAST(:pool AS uuid) AND version = :version",
        pool=pool_id,
        version=version,
    )


async def insert_version(
    conn: _Connection, pool_id: str, version: int, state: dict[str, Any]
) -> bool:
    """False when that version number is already taken."""
    row = await _one(
        conn,
        "INSERT INTO pool_versions (pool_id, version, state) "
        "VALUES (CAST(:pool AS uuid), :version, CAST(:state AS jsonb)) "
        "ON CONFLICT (pool_id, version) DO NOTHING RETURNING version",
        pool=pool_id,
        version=version,
        state=json.dumps(state),
    )
    return row is not None


def unpack_draft(row: Any) -> dict[str, Any]:
    """The `ticks` column also has the printings picked, and when each tick last changed."""
    ticks = dict(row["ticks"])
    more = {"printings": ticks.pop("printings", {}), "log": ticks.pop("log", None)}
    return {**row, "ticks": ticks, **more}


def pack_ticks(draft: dict[str, Any]) -> dict[str, Any]:
    return {**draft["ticks"], **{k: draft[k] for k in ("printings", "log") if draft.get(k)}}


async def get_draft(conn: _Connection, pool_id: str) -> dict[str, Any] | None:
    row = await _one(
        conn,
        "SELECT base_version, added, retired, ticks FROM pool_drafts "
        "WHERE pool_id = CAST(:pool AS uuid)",
        pool=pool_id,
    )
    return unpack_draft(row) if row else None


async def save_draft(conn: _Connection, pool_id: str, draft: dict[str, Any]) -> None:
    await _run(
        conn,
        "INSERT INTO pool_drafts (pool_id, base_version, added, retired, ticks) "
        "VALUES (CAST(:pool AS uuid), :base_version, CAST(:added AS jsonb), "
        "CAST(:retired AS jsonb), CAST(:ticks AS jsonb)) "
        "ON CONFLICT (pool_id) DO UPDATE SET base_version = EXCLUDED.base_version, "
        "added = EXCLUDED.added, retired = EXCLUDED.retired, ticks = EXCLUDED.ticks",
        pool=pool_id,
        base_version=draft["base_version"],
        added=json.dumps(draft["added"]),
        retired=json.dumps(draft["retired"]),
        ticks=json.dumps(pack_ticks(draft)),
    )


async def delete_draft(conn: _Connection, pool_id: str) -> None:
    await _run(conn, "DELETE FROM pool_drafts WHERE pool_id = CAST(:pool AS uuid)", pool=pool_id)


async def get_ready(conn: _Connection, pool_id: str) -> dict[str, dict[str, Any]]:
    rows = (
        await conn.execute(
            text(
                "SELECT deck_id, cards, built_at FROM pool_ready "
                "WHERE pool_id = CAST(:pool AS uuid) ORDER BY built_at"
            ),
            {"pool": pool_id},
        )
    ).mappings().all()
    return {
        str(r["deck_id"]): {"cards": r["cards"], "built_at": r["built_at"].isoformat()}
        for r in rows
    }


async def set_ready(
    conn: _Connection, pool_id: str, deck_id: str, cards: Held
) -> None:
    await _run(
        conn,
        "INSERT INTO pool_ready (pool_id, deck_id, cards) "
        "VALUES (CAST(:pool AS uuid), CAST(:deck AS uuid), CAST(:cards AS jsonb)) "
        "ON CONFLICT (pool_id, deck_id) DO UPDATE SET cards = EXCLUDED.cards, built_at = now()",
        pool=pool_id,
        deck=deck_id,
        cards=json.dumps(cards),
    )


async def delete_ready(conn: _Connection, pool_id: str, deck_id: str) -> None:
    await _run(
        conn,
        "DELETE FROM pool_ready WHERE pool_id = CAST(:pool AS uuid) "
        "AND deck_id = CAST(:deck AS uuid)",
        pool=pool_id,
        deck=deck_id,
    )


async def get_deck(conn: _Connection, deck_id: str) -> dict[str, Any] | None:
    """Name, format, commander override and head version number."""
    row = await _one(
        conn,
        "SELECT name, format, commander, COALESCE(head_version, "
        "(SELECT MAX(version) FROM deck_versions WHERE deck_id = d.id)) AS version "
        "FROM decks d WHERE id = CAST(:deck AS uuid)",
        deck=deck_id,
    )
    return dict(row) if row else None


async def card_rows(conn: _Connection, deck_id: str, version: int) -> tuple[str, list[Any]]:
    """One deck version's decklist and its cards, resolved and with owned counts."""
    found = await deck_service.get_version(conn, deck_id, version)
    decklist = (found or {}).get("decklist") or ""
    return decklist, await deck_service._live_deck_card_rows(conn, decklist)


async def deck_cards(conn: _Connection) -> list[Any]:
    """Every saved deck's current cards, last changed deck first."""
    return list((
        await conn.execute(text(
            "SELECT d.id AS deck_id, d.name AS deck, d.format, d.commander, "
            "       dc.section, dc.card_name, dc.oracle_id, dc.qty "
            "FROM decks d LEFT JOIN deck_cards dc ON dc.deck_id = d.id "
            "ORDER BY d.updated_at DESC, d.id"
        ))
    ).mappings().all())


async def colour_identities(conn: _Connection, oracle_ids: list[str]) -> dict[str, list[str]]:
    rows = (
        await conn.execute(
            text(
                "SELECT oracle_id, color_identity FROM cards "
                "WHERE oracle_id = ANY(CAST(:oids AS uuid[]))"
            ),
            {"oids": oracle_ids},
        )
    ).mappings().all()
    return {str(r["oracle_id"]): list(r["color_identity"] or []) for r in rows}


async def owned(conn: _Connection, oracle_ids: list[str]) -> dict[str, int]:
    rows = (
        await conn.execute(
            text(
                "SELECT oracle_id, SUM(quantity) AS n FROM inventory "
                "WHERE oracle_id = ANY(CAST(:oids AS uuid[])) GROUP BY oracle_id"
            ),
            {"oids": oracle_ids},
        )
    ).mappings().all()
    return {**dict.fromkeys(oracle_ids, 0), **{str(r["oracle_id"]): int(r["n"]) for r in rows}}


async def owned_printings(
    conn: _Connection, oracle_ids: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """The printings owned of each card: most copies first, then the newest."""
    rows = (
        await conn.execute(
            text(
                "WITH owned AS ("
                "  SELECT COALESCE(i.scryfall_id, solo.id) AS id, "
                "         SUM(i.quantity) AS quantity, SUM(i.foil_quantity) AS foil_quantity, "
                "         jsonb_agg(jsonb_build_object("
                "           'language', i.language, 'condition', i.condition, "
                "           'quantity', i.quantity, 'foil_quantity', i.foil_quantity"
                "         ) ORDER BY i.quantity DESC, i.language, i.condition) AS copies "
                "  FROM inventory i LEFT JOIN LATERAL ("
                "    SELECT (array_agg(p.id))[1] AS id FROM printings p "
                "    WHERE p.oracle_id = i.oracle_id AND p.set_code = i.set_code "
                "      AND i.scryfall_id IS NULL HAVING count(*) = 1"
                "  ) solo ON true "
                "  WHERE i.oracle_id = ANY(CAST(:oids AS uuid[])) GROUP BY 1"
                ") "
                "SELECT p.oracle_id, p.id, p.set_code, p.set_name, p.collector_number, "
                "       p.image_small, p.image_normal, owned.quantity, owned.foil_quantity, "
                "       owned.copies "
                "FROM owned JOIN printings p USING (id) WHERE owned.quantity > 0 "
                "ORDER BY owned.quantity DESC, p.released_at DESC NULLS LAST, p.id"
            ),
            {"oids": oracle_ids},
        )
    ).mappings().all()
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(str(r["oracle_id"]), []).append({
            "id": str(r["id"]),
            "set": r["set_code"],
            "set_name": r["set_name"],
            "collector_number": r["collector_number"],
            "image_uris": {"small": r["image_small"], "normal": r["image_normal"]},
            "owned": {
                "quantity": int(r["quantity"]), "foil_quantity": int(r["foil_quantity"]),
                "copies": r["copies"],
            },
        })
    return out


async def card_facts(conn: _Connection, oracle_ids: list[str]) -> dict[str, dict[str, Any]]:
    """What the Hub's card lists sort by."""
    rows = (
        await conn.execute(
            text(
                "SELECT oracle_id, type_line, cmc, color_sort_key FROM cards "
                "WHERE oracle_id = ANY(CAST(:oids AS uuid[]))"
            ),
            {"oids": oracle_ids},
        )
    ).mappings().all()
    return {
        str(r["oracle_id"]): {
            "type_line": r["type_line"], "cmc": float(r["cmc"] or 0), "colour": r["color_sort_key"]
        }
        for r in rows
    }


async def matching_cards(conn: _Connection, q: str, oracle_ids: list[str]) -> set[str] | None:
    """Which of these cards match the search syntax; None when `q` is name text."""
    where = dsl_where(q)
    if where is None:
        return None
    ids = sa.func.any(sa.cast(oracle_ids, sa.ARRAY(sa.Uuid(as_uuid=False))))
    stmt = sa.select(CARDS.c.oracle_id).where(where, CARDS.c.oracle_id == ids)
    return {str(o) for o in (await conn.execute(stmt)).scalars()}
