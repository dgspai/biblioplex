"""Shared surface for the `routers.decks` subpackage (D16.37).

Pure move from `routers/decks.py`. Holds the module-level helpers and
constants used by two or more endpoint modules — `DECKLIST_MAX_LEN`,
the shared 422 response model, the commander color-identity resolver,
the `/analyze` + `/suggest` tally machinery, the D19.9 section-routing
helpers (`_maindeck_entries` / `_whole_list_entries` /
`_legality_body_entries` — must keep ONE definition each), and the
`/analyze` pipeline itself (reused by `/compare`).

Anything used by exactly one endpoint module stays local to that module.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Any
from uuid import UUID

from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select, text

from biblioplex.classify.rules import LABELS
from biblioplex.decklist.commander_cost import SpellCost, spell_cost
from biblioplex.decklist.dead_cards import dead_code
from biblioplex.decklist.evaluate import flex_targets, land_target, role_targets
from biblioplex.decklist.feeders import (
    COPIES_TRIGGER_RE,
    COPY_BOOST,
    COPY_REASON,
    has_repeating_trigger,
    lifts_for,
)
from biblioplex.decklist.parser import DeckEntry
from biblioplex.decklist.resolve import resolve_and_fetch_deck_rows
from biblioplex.decklist.sections import DeckSections, parse_sections, subtract_entries
from biblioplex.decklist.themes import telling
from biblioplex.dsl.cards_table import CARDS
from biblioplex.dsl.compiler import compile_ast, compile_theme
from biblioplex.dsl.parser import parse
from biblioplex.errors import ErrorEnvelope
from biblioplex.errors import scryfall_error as _scryfall_error

# 8000 chars (~320 lines) rejected real Moxfield lists: the sync pushes
# whatever a deck holds, and bulk "everything in this colour" lists run to
# a couple of thousand lines. 64K is ~2500 lines — past any list Moxfield
# hands back, still a bound on the O(n) resolve every analysis route does.
DECKLIST_MAX_LEN = 64000

_ERROR_RESPONSE: dict[str, Any] = {
    "model": ErrorEnvelope,
    "description": "Scryfall-shaped error envelope.",
}

_COMMANDER_CI_SQL = (
    "SELECT oracle_id, name, type_line, oracle_search, color_identity FROM cards "
    "WHERE LOWER(name) = LOWER(:name)"
)


async def _resolve_commanders(conn: Any, name: str) -> list[Any] | JSONResponse:
    """Card rows for `name`, or for each ` // `-joined partner when no card has the whole name.

    The whole-name lookup runs first so an MDFC commander (`Esika, God of
    the Tree // The Prismatic Bridge`) is never split.
    """
    async def one(n: str) -> Any:
        return (await conn.execute(text(_COMMANDER_CI_SQL), {"name": n})).one_or_none()

    row = await one(name)
    if row is not None:
        return [row]
    rows = []
    for part in name.split(" // ") if " // " in name else [name]:
        found = await one(part.strip())
        if found is None:
            return _scryfall_error(
                422, "commander_not_found", f"No card found with name '{part.strip()}'"
            )
        rows.append(found)
    return rows


def _union_ci(rows: list[Any]) -> list[str]:
    if len(rows) == 1:
        return list(rows[0].color_identity or [])
    have = {c for r in rows for c in r.color_identity or []}
    return [c for c in "WUBRG" if c in have]


async def _resolve_commander_ci(
    conn: Any, name: str
) -> list[str] | JSONResponse:
    """Look up ``commander_ci`` by name; return the CI list or a 422 envelope.

    A ` // `-joined partner pair resolves to the union of both identities.
    Callers ``isinstance``-check the result: ``JSONResponse`` is the
    ready-to-return error path (unknown commander).
    """
    rows = await _resolve_commanders(conn, name)
    return rows if isinstance(rows, JSONResponse) else _union_ci(rows)


def _commander_name(sections: DeckSections) -> str | None:
    """The decklist's `Commander` section, partners joined by ` // `."""
    return " // ".join(e.name for e in sections.commander) or None

# Curve buckets: 0, 1, 2, 3, 4, 5, 6, 7+. Cap at 7 so `Emrakul`s stack in
# one bin — deckbuilders read "how many 7-drops or more", not "how many
# 15-drops". Lands sit out of the curve entirely.
_CURVE_BUCKETS = ("0", "1", "2", "3", "4", "5", "6", "7+")
_COLOR_KEYS = ("W", "U", "B", "R", "G", "C")
_MANA_SYMBOL_RE = re.compile(r"\{([^}]+)\}")
_LAND_TYPE_RE = re.compile(r"\bland\b", re.I)
_FINDS_BASICS_RE = re.compile(r"search your library for [^.]*\bbasic\b", re.I)

# Layouts where the top-level ``type_line`` joins the FRONT and BACK
# faces with " // " and the back can independently be a land. For these
# we inspect the front face's ``type_line`` instead — a MDFC land-back
# card (Bala Ged Recovery, Emeria's Call) plays as a spell, not a land.
_MDFC_LAYOUTS = frozenset({"transform", "modal_dfc"})


def _is_land(row: Any) -> bool:
    """Land detection for the /decks/analyze tally (D13.2).

    See module docstring for the layout-aware rule. Robust to missing
    or malformed ``card_faces`` — falls through to the top-level
    ``type_line`` in the degenerate cases.
    """
    layout = getattr(row, "layout", None) or ""
    if layout in _MDFC_LAYOUTS:
        faces = getattr(row, "card_faces", None)
        if isinstance(faces, list) and faces:
            front = faces[0]
            if isinstance(front, dict):
                front_type = front.get("type_line") or ""
                return bool(_LAND_TYPE_RE.search(front_type))
    return bool(_LAND_TYPE_RE.search(getattr(row, "type_line", None) or ""))


def _spell_pool_q(ci: list[str] | None) -> str:
    """Every spell a commander of this identity may play, as a search."""
    if ci is None:
        return "f:commander -t:land"
    return f"f:commander id<={''.join(ci).lower() or 'c'} -t:land"


async def _telling_themes(conn: Any, focus: Sequence[str], ci: list[str] | None) -> list[str]:
    """The ``focus`` themes worth scoring: "artifact" says nothing in a colourless deck."""
    if not focus:
        return []
    pool, *carriers = (await conn.execute(
        select(
            func.count().label("theme_pool"),
            *(func.count().filter(compile_theme(t, CARDS)) for t in focus),
        ).where(compile_ast(parse(_spell_pool_q(ci)), CARDS))
    )).one()
    return telling(dict(zip(focus, carriers, strict=True)), pool)


_IN_OIDS = text("cards.oracle_id = ANY(CAST(:oids AS uuid[]))")


async def _theme_cards(
    conn: Any, focus: Sequence[str], oids: Sequence[str]
) -> dict[str, list[str]]:
    """The names, among ``oids``, that carry each ``focus`` theme."""
    themes: dict[str, list[str]] = {t: [] for t in focus}
    if themes and oids:
        stmt = select(CARDS.c.name, *(compile_theme(t, CARDS) for t in themes)).where(_IN_OIDS)
        for name, *hits in (await conn.execute(stmt, {"oids": list(oids)})).all():
            for theme, hit in zip(themes, hits, strict=True):
                if hit:
                    themes[theme].append(name)
    return themes


def _on_theme(themes: Mapping[str, list[str]], scored: Collection[str]) -> set[str]:
    return {n.lower() for t in scored for n in themes.get(t, [])}


async def _lift_clauses(
    conn: Any, cmd_oids: Sequence[str], texts: Sequence[str | None]
) -> list[tuple[float, str, Any]]:
    """(synergy boost, reason, SQL test) for cards working with the commanders' triggers."""
    if not cmd_oids:
        return []
    tags = {
        r.tag
        for r in (
            await conn.execute(
                text(
                    "SELECT tag FROM oracle_tags WHERE oracle_id = ANY(CAST(:cmds AS uuid[]))"
                ),
                {"cmds": list(cmd_oids)},
            )
        ).all()
    }
    out = [
        (f.boost, f.reason, or_(*(compile_theme(t, CARDS) for t in f.tags)))
        for f in lifts_for(tags)
    ]
    if has_repeating_trigger(texts):
        out.append((COPY_BOOST, COPY_REASON, CARDS.c.oracle_search.op("~*")(COPIES_TRIGGER_RE)))
    return out


def _dead_code(row: Any, ci: list[str] | None, has_wastes: bool) -> str:
    return dead_code(
        row.type_line or "",
        getattr(row, "oracle_search", None) or "",
        produced=getattr(row, "produced_mana", None),
        labels=row.predicted_labels or [],
        ci=ci,
        has_wastes=has_wastes,
    )


def _has_wastes(entries: Sequence[DeckEntry]) -> bool:
    return any(e.name.lower().endswith("wastes") and _BASIC_NAME.match(e.name) for e in entries)


def _cmc_bucket(cmc: Any) -> str:
    try:
        n = int(float(cmc or 0))
    except (TypeError, ValueError):
        return "0"
    if n < 0:
        return "0"
    return "7+" if n >= 7 else str(n)


# Guide §6 bell over the 62 nonland slots (edh-guide.md). MV6+ is one
# bucket (curve "6" + "7+" fold together); MV0 has no target — the guide
# doesn't slot 0-drops, so it stays out of the delta the way land does.
_CURVE_TARGETS: dict[str, int] = {"1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6+": 5}


def _curve_deltas(curve: dict[str, int]) -> dict[str, int]:
    """actual - target per §6 bell key; folds curve "6"+"7+" into "6+"."""
    actual = {k: curve.get(k, 0) for k in ("1", "2", "3", "4", "5")}
    actual["6+"] = curve.get("6", 0) + curve.get("7+", 0)
    return {k: actual[k] - t for k, t in _CURVE_TARGETS.items()}


def _count_pips(mana_cost: str | None) -> dict[str, int]:
    """Count colored/colorless pip letters across a mana cost.

    Each symbol contributes one per color letter it contains — hybrids
    like ``{U/B}`` add to both, phyrexian ``{W/P}`` adds W, generic
    ``{2}`` / ``{X}`` add nothing. `{C}` counts as colorless.
    """
    out = {c: 0 for c in _COLOR_KEYS}
    if not mana_cost:
        return out
    for sym in _MANA_SYMBOL_RE.findall(mana_cost):
        for c in _COLOR_KEYS:
            if c in sym:
                out[c] += 1
    return out


class _Tally:
    """Result of walking an entries × resolved-rows tally.

    Shared between /analyze (which surfaces every field) and /suggest
    (which only needs `deltas`, `seen_ids`, `commander_ci` and the
    unresolved list). Consolidating the loop here keeps the per-slot
    query in /suggest free of the tally bookkeeping.
    """

    __slots__ = (
        "counts",
        "curve",
        "pips",
        "cards_out",
        "seen_ids",
        "unresolved",
        "deltas",
        "targets",
        "land_target",
        "cost",
        "flexed",
    )

    def __init__(
        self,
        *,
        counts: dict[str, int],
        curve: dict[str, int],
        pips: dict[str, int],
        cards_out: list[dict[str, Any]],
        seen_ids: set[UUID],
        unresolved: list[str],
        commanders: int = 1,
        commander_cmc: float = 0,
        printed_curve: dict[str, int],
        cost: SpellCost,
    ) -> None:
        self.counts = counts
        self.curve = curve
        self.pips = pips
        self.cards_out = cards_out
        self.seen_ids = seen_ids
        self.unresolved = unresolved
        self.cost = cost
        # A discount can miss (miracle needs the first draw), so lands follow the printed curve.
        self.land_target = land_target(printed_curve, commander_cmc, counts["ramp"])
        self.targets = role_targets(self.land_target, commanders)
        self.flexed: dict[str, int] = {}
        self._set_deltas()

    def _set_deltas(self) -> None:
        self.deltas = {lab: self.counts[lab] - t for lab, t in self.targets.items()}

    def flex(self, on_theme: Collection[str]) -> None:
        """Roles filled by on-theme cards (lowered names) may pass their target."""
        themed: dict[str, int] = {}
        for c in self.cards_out:
            if not c["is_land"] and c["name"].lower() in on_theme:
                for lab in c["predicted_labels"]:
                    themed[lab] = themed.get(lab, 0) + c["qty"]
        base = self.targets
        self.targets, flexed = flex_targets(base, self.counts, themed)
        self.flexed = {role: base[role] for role in flexed}
        self._set_deltas()


def _tally(
    entries: list[Any],
    resolved_rows: list[Any],
    unresolved_from_fetch: list[str],
    commanders: Sequence[DeckEntry] = (),
) -> _Tally:
    """Shared tally loop for every endpoint that compares a deck to its targets.

    ``commanders`` sets those targets: how many there are, and the highest MV.
    Their discounts set the curve: each spell counts at what it costs in this deck.

    Returns a :class:`_Tally` bundling counts, curve, pips, per-card
    output list, the set of resolved ids (for /suggest to exclude
    already-in-deck candidates), and the aggregated unresolved list.
    """
    row_by_lower: dict[str, Any] = {r.input_name.lower(): r.row for r in resolved_rows}
    id_by_lower: dict[str, UUID] = {
        r.input_name.lower(): r.row.id for r in resolved_rows
    }

    counts: dict[str, int] = {lab: 0 for lab in LABELS}
    counts["land"] = 0
    curve: dict[str, int] = {b: 0 for b in _CURVE_BUCKETS}
    printed_curve = dict(curve)
    leaders = [r for e in commanders if (r := row_by_lower.get(e.name.lower()))]
    cost = spell_cost(getattr(r, "oracle_search", None) for r in leaders)
    pips: dict[str, int] = {c: 0 for c in _COLOR_KEYS}
    cards_out: list[dict[str, Any]] = []
    seen_ids: set[UUID] = set()
    unresolved: list[str] = list(unresolved_from_fetch)

    qty_by_id: dict[UUID, int] = {}
    first_name_by_id: dict[UUID, str] = {}
    for e in entries:
        rid = id_by_lower.get(e.name.lower())
        if rid is None:
            continue
        qty_by_id[rid] = qty_by_id.get(rid, 0) + e.qty
        first_name_by_id.setdefault(rid, e.name)

    for e in entries:
        rid = id_by_lower.get(e.name.lower())
        if rid is None or rid in seen_ids:
            continue
        seen_ids.add(rid)
        row = row_by_lower.get(e.name.lower())
        if row is None:
            unresolved.append(first_name_by_id.get(rid, e.name))
            continue
        qty = qty_by_id[rid]
        labels = list(row.predicted_labels or [])
        if _is_land(row):
            counts["land"] += qty
        else:
            for lab in labels:
                if lab in counts:
                    counts[lab] += qty
            curve[_cmc_bucket(cost(row.type_line or "", row.cmc, row.mana_cost))] += qty
            printed_curve[_cmc_bucket(row.cmc)] += qty
            for c, n in _count_pips(row.mana_cost).items():
                pips[c] += n * qty
        out: dict[str, Any] = {
            "id": str(rid),
            "name": row.name,
            "qty": qty,
            "predicted_labels": labels,
            # So a client can reproduce the tally's land-exclusion: a land
            # tagged e.g. "ramp" is counted as land, not ramp (above), and
            # a slot drill-down must exclude it to match the shown count.
            "is_land": _is_land(row),
        }
        if _FINDS_BASICS_RE.search(getattr(row, "oracle_search", None) or ""):
            out["finds_basics"] = True
        profile = getattr(row, "land_profile", None)
        if out["is_land"] or profile:  # spell // land MDFCs keep their land face
            out["land_profile"] = profile
        cards_out.append(out)

    return _Tally(
        counts=counts,
        curve=curve,
        pips=pips,
        cards_out=cards_out,
        seen_ids=seen_ids,
        unresolved=unresolved,
        commanders=max(1, len(commanders)),
        commander_cmc=max((float(r.cmc or 0) for r in leaders), default=0),
        printed_curve=printed_curve,
        cost=cost,
    )


async def _compute_deck_inventory_coverage(
    conn: Any,
    entries: list[Any],
    resolved_rows: list[Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute inventory ownership coverage and missing cards list for a deck (D18.5)."""
    if not resolved_rows:
        return (
            {
                "total_cards_in_deck": 0,
                "owned_cards_in_deck": 0,
                "total_distinct_cards": 0,
                "owned_distinct_cards": 0,
                "total_missing_count": 0,
                "coverage_pct": 100.0,
                "missing_on_wishlist": 0,
            },
            [],
        )

    name_to_qty: dict[str, int] = {}
    for e in entries:
        k = e.name.lower()
        name_to_qty[k] = name_to_qty.get(k, 0) + e.qty

    oracle_info: dict[str, dict[str, Any]] = {}
    for r in resolved_rows:
        row = r.row
        raw_oid = getattr(row, "oracle_id", None)
        if raw_oid is None:
            continue
        oid = str(raw_oid)
        req_qty = name_to_qty.get(r.input_name.lower(), 1)
        if oid in oracle_info:
            oracle_info[oid]["qty_required"] += req_qty
        else:
            oracle_info[oid] = {
                "id": str(row.id),
                "oracle_id": oid,
                "name": row.name,
                "qty_required": req_qty,
            }

    oracle_ids = list(oracle_info.keys())
    if not oracle_ids:
        return (
            {
                "total_cards_in_deck": 0,
                "owned_cards_in_deck": 0,
                "total_distinct_cards": 0,
                "owned_distinct_cards": 0,
                "total_missing_count": 0,
                "coverage_pct": 100.0,
                "missing_on_wishlist": 0,
            },
            [],
        )

    # SUM + GROUP BY, not a bare SELECT: `inventory` holds one row per
    # printing, so a card owned across two editions is two rows and a
    # row-per-oracle dict would silently keep only the last one.
    inv_rows = (
        await conn.execute(
            text(
                "SELECT oracle_id, SUM(quantity) AS owned FROM inventory "
                "WHERE oracle_id = ANY(CAST(:oracle_ids AS uuid[])) "
                "GROUP BY oracle_id"
            ),
            {"oracle_ids": oracle_ids},
        )
    ).all()

    oracle_to_owned: dict[str, int] = {
        str(row.oracle_id): int(row.owned) for row in inv_rows
    }

    # D18.10 — which of the deck's cards are already on the wishlist. Answers
    # "of what I still need, what have I already flagged to buy?" without a
    # second round-trip per missing card.
    wl_rows = (
        await conn.execute(
            text(
                "SELECT DISTINCT oracle_id FROM wishlist "
                "WHERE oracle_id = ANY(CAST(:oracle_ids AS uuid[])) "
                "AND quantity > 0"
            ),
            {"oracle_ids": oracle_ids},
        )
    ).all()
    wanted_oracles: set[str] = {str(row.oracle_id) for row in wl_rows}

    total_cards_in_deck = 0
    owned_cards_in_deck = 0
    total_distinct_cards = len(oracle_info)
    owned_distinct_cards = 0
    missing_cards: list[dict[str, Any]] = []

    for oid, info in oracle_info.items():
        req = info["qty_required"]
        available = oracle_to_owned.get(oid, 0)
        owned = min(req, available)
        missing = max(0, req - available)

        total_cards_in_deck += req
        owned_cards_in_deck += owned
        if available > 0:
            owned_distinct_cards += 1

        if missing > 0:
            missing_cards.append({
                "id": info["id"],
                "oracle_id": info["oracle_id"],
                "name": info["name"],
                "qty_required": req,
                "qty_owned": owned,
                "qty_missing": missing,
                "on_wishlist": oid in wanted_oracles,
            })

    # Cards NOT yet on the wishlist lead — they are the ones needing action.
    missing_cards.sort(
        key=lambda r: (r["on_wishlist"], -r["qty_missing"], r["name"].lower())
    )
    total_missing_count = total_cards_in_deck - owned_cards_in_deck
    coverage_pct = (
        round((owned_cards_in_deck / total_cards_in_deck) * 100, 2)
        if total_cards_in_deck > 0
        else 100.0
    )

    summary = {
        "total_cards_in_deck": total_cards_in_deck,
        "owned_cards_in_deck": owned_cards_in_deck,
        "total_distinct_cards": total_distinct_cards,
        "owned_distinct_cards": owned_distinct_cards,
        "total_missing_count": total_missing_count,
        "coverage_pct": coverage_pct,
        "missing_on_wishlist": sum(1 for m in missing_cards if m["on_wishlist"]),
    }

    return summary, missing_cards


# ---- D19.9: which section(s) each endpoint reads ----
#
# Every endpoint below used to call `parse_decklist`, which treats each
# line as a card — so a stored export's `Commander` / `Mainboard` /
# `Sideboard` headings were sent to the resolver and came back as phantom
# `unresolved` entries. These three helpers replace that call, and the
# choice between them is per-endpoint policy, not a blanket rule. See the
# `Spec Drift / M19` entry for the reasoning behind each assignment.
#
# A heading-less decklist puts everything in `main`, so pasted lists
# behave exactly as they did before this change.


def _maindeck_entries(decklist: str) -> list[DeckEntry]:
    """Maindeck pool: headings dropped, commander and companion included.

    D19.10 folded commander and companion INTO `main`, so this is already
    the whole analysable deck — `DeckSections` is not a partition and
    adding those buckets back in double-counts them.
    """
    return parse_sections(decklist).main


def _whole_list_entries(decklist: str) -> list[DeckEntry]:
    """Main + sideboard, for endpoints that report on the whole list.

    Price (you buy the sideboard too), export (a format converter must
    not silently drop cards) and diff (a change report wants every
    change) each span both.
    """
    sections = parse_sections(decklist)
    return [*sections.main, *sections.sideboard]


def _legality_body_entries(sections: DeckSections) -> list[DeckEntry]:
    """`main` minus the commander — the body `check_legality` expects.

    `check_legality` documents `qty_by_lower` as the deck BODY with the
    commander excluded, and asserts 99 whenever a commander CI was
    supplied. Since D19.10 the commander sits inside `main`, so handing
    `main` over unmodified reports a bogus `deck_size` violation on a
    perfectly legal 100-card deck. Subtraction is by quantity rather than
    by name so a commander that is also a legal singleton elsewhere in
    the list keeps its other copy.
    """
    # Mechanism shared with `deck_cards` (D19.19); semantics deliberately
    # NOT shared — only the commander comes out here. A companion occupies
    # a sideboard slot, and folding it in would silently change a shipped
    # deck-size check.
    return subtract_entries(sections.main, sections.commander)


_BASIC_NAME = re.compile(r"^(Snow-Covered )?(Plains|Island|Swamp|Mountain|Forest|Wastes)$")
_CATEGORY_BY_COLORS = {
    "five": "rainbow", "four": "rainbow", "tri": "tri", "dual": "dual",
    "mono": "utility", "colorless": "colorless", "none": "colorless",
}
# Karsten: a spell // land MDFC is ~0.38 of a land if its land enters tapped, ~0.74 if it can pay.
_MDFC_LAND_WEIGHT = {"tapped": 0.38, "conditional": 0.74, "untapped": 0.74}


def _land_category(name: str, p: dict[str, Any]) -> str:
    if _BASIC_NAME.match(name):
        return "basic"
    if "fetch" in p["utility"]:
        return "fetch"
    return _CATEGORY_BY_COLORS[p["colors"]]


def _land_summary(cards: list[dict[str, Any]]) -> dict[str, Any]:
    """Manabase at a glance: how lands enter, colours made, mana-base categories."""
    etb = {"untapped": 0, "tapped": 0, "conditional": 0}
    colors: dict[str, int] = {}
    categories = dict.fromkeys(
        ("basic", "fetch", "dual", "tri", "rainbow", "utility", "colorless"), 0
    )
    utility: list[dict[str, Any]] = []
    unknown = taplands = 0
    mdfc = 0.0
    for c in cards:
        p = c.get("land_profile")
        if not c.get("is_land"):
            if isinstance(p, dict):
                mdfc += _MDFC_LAND_WEIGHT[p["etb"]] * c["qty"]
            continue
        if not isinstance(p, dict):
            unknown += c["qty"]
            continue
        etb[p["etb"]] = etb.get(p["etb"], 0) + c["qty"]
        makes = "fetch" if "fetch" in p["utility"] else p["colors"]
        colors[makes] = colors.get(makes, 0) + c["qty"]
        categories[_land_category(c["name"], p)] += c["qty"]
        # Taplands that pay for it (tri/rainbow fixing, a real job) don't count.
        if p["etb"] == "tapped" and not p["utility"] and p["colors"] not in ("tri", "four", "five"):
            taplands += c["qty"]
        if p["utility"]:
            utility.append({"name": c["name"], "qty": c["qty"], "utility": p["utility"]})
    return {
        "etb": etb, "colors": colors, "categories": categories, "taplands": taplands,
        "mdfc": round(mdfc, 2), "utility": utility, "unknown": unknown,
        "basic_searchers": sum(c["qty"] for c in cards if c.get("finds_basics")),
    }


async def _analyze_pipeline(
    decklist: str, conn: Any, focus: Sequence[str] = ()
) -> dict[str, Any]:
    """Run the /decks/analyze pipeline against an already-open conn.

    Extracted so /decks/compare can invoke it twice on the same
    connection without redundant SQL setup. Callers validate the
    decklist envelope (length, non-empty) upstream.
    """
    sections = parse_sections(decklist)
    entries = sections.main
    names = [e.name for e in entries]
    resolved_rows, unresolved_from_fetch = await resolve_and_fetch_deck_rows(
        conn, names
    )
    t = _tally(entries, resolved_rows, unresolved_from_fetch, sections.commander)
    if focus:
        led = {e.name.lower() for e in sections.commander}
        leaders = [r.row for r in resolved_rows if r.input_name.lower() in led]
        scored = await _telling_themes(conn, focus, _union_ci(leaders) if leaders else None)
        themes = await _theme_cards(conn, scored, [str(r.row.oracle_id) for r in resolved_rows])
        t.flex(_on_theme(themes, scored))
    inventory_summary, missing_cards = await _compute_deck_inventory_coverage(
        conn, entries, resolved_rows
    )
    return {
        "object": "deck_analysis",
        "counts": t.counts,
        "targets": t.targets,
        "deltas": t.deltas,
        "flexed": t.flexed,
        "curve": t.curve,
        "curve_targets": dict(_CURVE_TARGETS),
        "curve_deltas": _curve_deltas(t.curve),
        "land_target": t.land_target,
        "pips": t.pips,
        "lands": _land_summary(t.cards_out),
        "cards": t.cards_out,
        "unresolved": t.unresolved,
        "inventory_summary": inventory_summary,
        "missing_cards": missing_cards,
    }
