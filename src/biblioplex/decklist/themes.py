"""Commander tags folded into themes. Pure; routers hand in the tag rows.

Tagger flattens its hierarchy, so one ability carries many near-identical tags
(surveil, mill, peek, library-manipulation). Each tag joins the rarest tag it
contains, and a group counts once.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from biblioplex.dsl.compiler import theme_subtype

_CONTAINED = 0.95
_TOO_COMMON = 0.75  # a theme on more of the card pool than this tells no cards apart

# Rarer tags describe one card ("gives-miracle"); commoner ones describe nothing ("draw").
COMMANDER_TAGS_SQL = (
    "SELECT tag, ln((SELECT count(*) FROM cards) / count(*)::float) AS weight, "
    "  array_agg(oracle_id::text) AS oids "
    "FROM oracle_tags WHERE tag IN "
    "  (SELECT tag FROM oracle_tags WHERE oracle_id = ANY(CAST(:cmds AS uuid[]))) "
    "GROUP BY tag HAVING count(*) BETWEEN 10 AND 2000"
)

_TRIVIA_RE = re.compile(
    r"(intervening-if-clause|group-slug|multiplayer|modal|cda.*|per-(player|opponent)|delayed.*|"
    r"draft-signpost|named-choice|namesake-spell|multi-character-card|meme|say hello.*|"
    r".*type.errat.*|(red|blue|black|white|green)-effect|(funny|fun)[ -]ruling|staple-with.*|"
    r"dnd.*|.*-commander|cycle(-.*)?|alliteration|card-names|naming scheme|(punny|rhyming)-name|"
    r"unique-(?!mechanic).*|same ability, variable effect|variable effect, same ability|"
    r"times-resolved-matters|references[ -](mechanic|keyword)|un-design|commander-tax-evasion|"
    r"tutor(s|ed)-by-name)"
)


@dataclass(frozen=True)
class CommanderTags:
    head: dict[str, str]  # tag -> the tag that names its group
    weight: dict[str, float]  # rarer tags weigh more
    of: dict[str, list[str]]  # oracle id -> its tags, rarest first

    def hits(self, oracle_id: str) -> list[str]:
        """The card's rarest tag in each group it touches, rarest first."""
        best: dict[str, str] = {}
        for tag in self.of.get(oracle_id, []):
            best.setdefault(self.head[tag], tag)
        return list(best.values())

    def synergy(self, oracle_id: str) -> float:
        """0-1: the share of the commander's own weight this card carries."""
        full = sum(self.weight[h] for h in set(self.head.values()))
        return sum(self.weight[t] for t in self.hits(oracle_id)) / full if full else 0.0


def _readability(tag: str) -> int:
    return len(tag) - 10 * tag.count("-")


def commander_tags(rows: Iterable[Any]) -> CommanderTags:
    """Group ``COMMANDER_TAGS_SQL`` rows (tag, weight, oids)."""
    kept = {r.tag: (r.weight, set(r.oids)) for r in rows if not _TRIVIA_RE.fullmatch(r.tag)}
    # Among tags on the same number of cards, the most readable names the group.
    order = sorted(kept, key=lambda t: (len(kept[t][1]), -_readability(t), t))
    head: dict[str, str] = {}
    for tag in order:
        cards = kept[tag][1]
        head[tag] = next(
            (h for h in head if head[h] == h
             and len(kept[h][1] & cards) >= _CONTAINED * len(kept[h][1])),
            tag,
        )
    of: dict[str, list[str]] = {}
    for tag in order:
        for oid in kept[tag][1]:
            of.setdefault(oid, []).append(tag)
    return CommanderTags(head, {t: float(w) for t, (w, _) in kept.items()}, of)


_TYPE_IDEAS = {
    t: re.compile(rf"\b{t[:-1]}({t[-1]}s?|ies)\b")
    for t in ("instant", "sorcery", "artifact", "enchantment", "planeswalker", "battle")
}
_DRAW_COUNT_RE = re.compile(r"\bmiracle\b|\b(second|third) card\b|\bwhenever you draw\b", re.I)


def theme_ideas(texts: Iterable[str | None], tags: CommanderTags, limit: int = 12) -> list[str]:
    """Themes to offer: card types the commander names, off-turn draw, creature types, tags."""
    text = "\n".join(t for t in texts if t).lower()
    ideas = [t for t, named in _TYPE_IDEAS.items() if named.search(text)]
    if _DRAW_COUNT_RE.search(text):
        ideas.append("draw on any turn")
    types = [t for t in tags.head if theme_subtype(t)]
    named = {tags.head[t] for t in types}
    heads = dict.fromkeys(h for h in tags.head.values() if h not in named)
    return [*ideas, *types, *heads][:limit]


def telling(carriers: Mapping[str, int], pool: int) -> list[str]:
    """The themes that single cards out, given how many of the ``pool`` carry each."""
    return [t for t, n in carriers.items() if n <= _TOO_COMMON * pool]
