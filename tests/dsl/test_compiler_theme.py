"""`theme:` — a deck theme: an oracle tag, a card type, or drawing on any turn."""

from __future__ import annotations

from biblioplex.dsl.compiler import compile_ast
from biblioplex.dsl.parser import parse
from tests.dsl.test_compiler import cards_table, render


def _sql(q: str) -> str:
    return render(compile_ast(parse(q), cards_table()))


def test_a_tag_theme_is_otag() -> None:
    assert _sql('theme:"synergy-treasure"') == _sql('otag:"synergy-treasure"')


def test_a_card_type_theme_reads_the_type_line() -> None:
    sql = _sql("theme:Enchantment")
    assert "type_line" in sql and "enchantment" in sql and "oracle_tags" not in sql


def test_draw_on_any_turn_is_a_drawing_card_usable_off_turn() -> None:
    sql = _sql('theme:"draw on any turn"')
    assert "'draw'" in sql and "Flash" in sql and "instant" in sql
