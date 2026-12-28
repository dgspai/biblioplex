"""`theme:` — a deck theme: an oracle tag, a card type, or drawing on any turn."""

from __future__ import annotations

from biblioplex.dsl.compiler import compile_ast
from biblioplex.dsl.parser import parse
from tests.dsl.test_compiler import cards_table, render


def _sql(q: str) -> str:
    return render(compile_ast(parse(q), cards_table()))


def test_a_tag_theme_is_the_tag_or_the_keyword_of_that_name() -> None:
    sql = _sql("theme:double-strike")
    assert "oracle_tags" in sql and "'double-strike', 'doublestrike'" in sql
    assert "keywords @> " in sql and "'Double strike'" in sql


def test_a_card_type_theme_reads_the_type_line() -> None:
    sql = _sql("theme:Enchantment")
    assert "type_line" in sql and "enchantment" in sql and "oracle_tags" not in sql


def test_draw_on_any_turn_is_a_drawing_card_usable_off_turn() -> None:
    sql = _sql('theme:"draw on any turn"')
    assert "'draw'" in sql and "Flash" in sql and "instant" in sql


def test_a_creature_type_theme_is_its_tag_or_a_creature_of_that_type() -> None:
    sql = _sql("theme:typal-rat")
    assert "'typal-rat'" in sql
    assert r"\mrat\M" in sql  # whole word: a Pirate is no Rat
    assert "Changeling" in sql


def test_typal_tags_that_name_no_type_stay_tags() -> None:
    for tag in ("typal-creature", "typal-choose", "typal-share", "synergy-treasure"):
        sql = _sql(f"theme:{tag}")
        assert f"'{tag}'" in sql and "type_line" not in sql


def test_an_equipment_theme_skips_changelings() -> None:
    assert "Changeling" not in _sql("theme:typal-equipment")
