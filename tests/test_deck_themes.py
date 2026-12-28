"""Commander tags folded into groups that count once, and the themes offered from them."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from biblioplex.decklist.themes import commander_tags, telling, theme_ideas
from biblioplex.dsl.cards_table import CARDS
from biblioplex.dsl.compiler import compile_theme


def _row(tag: str, weight: float, oids: str) -> SimpleNamespace:
    return SimpleNamespace(tag=tag, weight=weight, oids=list(oids))


# Every surveil card also mills and peeks; enchantment payoffs stand alone.
TAGS = commander_tags([
    _row("mill", 1.0, "abcdefgh"),
    _row("peek-library", 2.0, "abcde"),
    _row("spy library", 2.0, "abcde"),
    _row("surveil", 4.0, "ab"),
    _row("synergy-enchantment", 4.0, "xyz"),
    _row("face-commander", 9.0, "ax"),
])


def test_near_identical_tags_count_once() -> None:
    assert TAGS.synergy("a") == TAGS.synergy("x") == 0.5
    assert TAGS.hits("a") == ["surveil"]


def test_a_card_with_only_the_broad_tag_gets_its_smaller_weight() -> None:
    assert TAGS.synergy("h") == 1 / 8
    assert TAGS.hits("c") == ["spy library"]  # the readable twin of peek-library
    assert TAGS.hits("nope") == [] and TAGS.synergy("nope") == 0


def test_no_tags_is_no_synergy() -> None:
    assert commander_tags([]).synergy("a") == 0


def test_ideas_are_types_then_off_turn_draw_then_one_per_group() -> None:
    miracle = "Each enchantment card in your hand has miracle."
    assert theme_ideas([miracle, None], TAGS) == [
        "enchantment", "draw on any turn", "surveil", "synergy-enchantment",
    ]
    assert theme_ideas(["Whenever you cast a noncreature spell, draw."], TAGS, limit=1) == ["surveil"]


def test_ideas_read_plural_card_types() -> None:
    assert theme_ideas(["Artifacts you control have ward."], TAGS, limit=1) == ["artifact"]
    assert theme_ideas(["Copy instants and sorceries."], TAGS, limit=2) == ["instant", "sorcery"]


def test_a_theme_on_most_of_the_pool_tells_no_cards_apart() -> None:
    assert telling({"artifact": 93, "creature": 52, "surveil": 0}, 100) == ["surveil", "creature"]
    assert telling({"artifact": 0}, 0) == ["artifact"]


def test_tags_about_wording_or_printing_are_not_themes() -> None:
    junk = ["same ability, variable effect", "variable effect, same ability", "unique-mana-cost",
            "unique-cr-reference", "punny-name", "tutored-by-name", "commander-tax-evasion"]
    tags = commander_tags([_row(t, 5.0, "ab") for t in junk] + [_row("landfall", 4.0, "xy")])
    assert theme_ideas([None], tags) == ["landfall"]
    assert tags.synergy("x") == 1.0


def test_a_creature_type_the_commander_names_comes_first_and_once() -> None:
    tags = commander_tags([
        _row("zombie lord", 5.0, "ab"), _row("typal-zombie", 4.9, "abc"),
        _row("typal-creature", 1.0, "abcdef"), _row("reanimate-creature", 3.0, "xy"),
    ])
    text = "Each opponent loses X life, where X is the number of Zombies you control."
    assert theme_ideas([text], tags) == ["typal-zombie", "reanimate-creature"]


CREATURES = "creature abilities"


@pytest.mark.parametrize("text", [
    "Marvin has all activated abilities of creatures you control that don't have the same name.",
    "Thranduil has all activated abilities of all Elf cards in your graveyard.",
    "Activated abilities of creatures you control cost {X} less to activate.",
])
def test_a_commander_that_uses_creatures_abilities_wants_them(text: str) -> None:
    assert theme_ideas([text], TAGS)[0] == CREATURES


@pytest.mark.parametrize("text", [
    "Activated abilities of creatures your opponents control can't be activated.",
    "Drana has all activated abilities of all creatures your opponents control.",
    "Sharkey has all activated abilities of lands your opponents control except mana abilities.",
    "It has all activated abilities of all artifact cards in your graveyard.",
    "Until your next turn, its activated abilities can't be activated.",
])
def test_abilities_it_cannot_use_are_no_theme(text: str) -> None:
    assert CREATURES not in theme_ideas([text], TAGS)


def test_telling_themes_come_rarest_first() -> None:
    assert telling({"creature": 52, "mana-dork": 3, "surveil": 9}, 100) == ["mana-dork", "surveil", "creature"]


def test_creature_abilities_means_creatures_that_have_one() -> None:
    sql = str(compile_theme("creature abilities", CARDS).compile(compile_kwargs={"literal_binds": True}))
    assert "creature" in sql and "activated-ability" in sql and " AND " in sql


def test_a_theme_named_like_a_keyword_also_takes_the_cards_that_have_it() -> None:
    sql = str(compile_theme("double-strike", CARDS).compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "'double-strike'" in sql and "keywords @> " in sql and "'Double strike'" in sql


@pytest.mark.parametrize("tag", ["double keyword", "repeated-effect", "mix-and-match", "enters-in-company"])
def test_tags_about_wording_are_not_themes(tag: str) -> None:
    assert theme_ideas([None], commander_tags([_row(tag, 4.0, "ab")])) == []


def test_a_rewarded_keyword_is_offered_once_and_early() -> None:
    ideas = theme_ideas([None], commander_tags([_row("mill", 4.0, "ab")]), keywords=["mill", "surveil"])
    assert ideas == ["mill", "surveil"]
