"""Behavioral tests for the rules-layer classifier.

One assertion per ruling — keeps regressions on R-numbered rulings
(R5, R6, R7, R10, R14, R25, R26, R27) easy to attribute when a future
pattern tweak breaks something.
"""

from __future__ import annotations

import pytest

from biblioplex.classify.rules import (
    RULE_DESCRIPTIONS,
    classify_by_rules,
    classify_by_rules_ex,
)


def _winner(card: dict) -> tuple[str, dict[str, float]]:
    s = classify_by_rules(card)
    return max(s, key=s.__getitem__), s


def test_ramp_rock_tap_add() -> None:
    lab, _ = _winner({"oracle_text": "{T}: Add {C}{C}."})
    assert lab == "ramp"


def test_ramp_land_fetch() -> None:
    lab, _ = _winner({"oracle_text": (
        "Search your library for a basic land card, "
        "put it onto the battlefield tapped, then shuffle."
    )})
    assert lab == "ramp"


def test_ca_pure_draw_two_is_ca() -> None:
    """Rule 1 — drawing N >= 2 cards qualifies as CA."""
    lab, _ = _winner({"oracle_text": "Draw two cards."})
    assert lab == "card_advantage"


def test_ca_engine_upkeep_trigger() -> None:
    """Rule 3 — engine carve-out (Phyrexian Arena pattern)."""
    lab, _ = _winner({"oracle_text": (
        "At the beginning of your upkeep, you draw a card and you lose 1 life."
    )})
    assert lab == "card_advantage"


def test_r6_single_draw_is_not_ca() -> None:
    """R6 — single-card draw / cantrips fall through to plan."""
    lab, scores = _winner({"oracle_text": "Draw a card."})
    assert lab == "plan", scores


def test_r7_tutor_is_not_ca() -> None:
    """R7 — non-land tutors are plan, not CA. Our patterns simply don't
    match tutors as CA, so they fall through."""
    lab, scores = _winner({"oracle_text": (
        "Search your library for a card, put it into your hand, then shuffle."
    )})
    assert lab == "plan", scores


def test_r10_etb_draws_one_is_plan() -> None:
    """R10 — Elvish-Visionary-style ETB-draws-1 is plan, not CA."""
    lab, scores = _winner({"oracle_text": (
        "When this creature enters the battlefield, draw a card."
    )})
    # Pattern requires >= 2 cards or an across-turn trigger; single ETB draw
    # is intentionally NOT caught by the engine pattern.
    assert lab == "plan", scores


def test_targeted_destroy_creature() -> None:
    lab, _ = _winner({"oracle_text": "Destroy target creature."})
    assert lab == "targeted_disrupt"


def test_targeted_counterspell() -> None:
    lab, _ = _winner({"oracle_text": "Counter target spell."})
    assert lab == "targeted_disrupt"


def test_targeted_burn_is_removal() -> None:
    """Burn-as-removal — Lightning-Bolt-shape qualifies as targeted."""
    lab, _ = _winner({
        "oracle_text": "Lightning Bolt deals 3 damage to any target."
    })
    assert lab == "targeted_disrupt"


def test_r14_target_player_edict() -> None:
    lab, _ = _winner({"oracle_text": "Target player sacrifices a creature."})
    assert lab == "targeted_disrupt"


def test_r14_each_opponent_edict_is_targeted_not_mass() -> None:
    """Liliana's Triumph shape — each opponent sacs A creature → targeted."""
    lab, scores = _winner({"oracle_text": (
        "Each opponent sacrifices a creature, then you lose 1 life "
        "for each card in your hand."
    )})
    assert lab == "targeted_disrupt", scores
    # Must NOT be mass — the mass pattern requires "each ... sacrifices all/their/X".
    assert scores["mass_disrupt"] < scores["targeted_disrupt"]


def test_r12_silver_bullet_gy_hate() -> None:
    lab, _ = _winner({"oracle_text": (
        "Exile all cards from target player's graveyard."
    )})
    assert lab == "targeted_disrupt"


def test_mass_wrath() -> None:
    lab, _ = _winner({"oracle_text": (
        "Destroy all creatures. They can't be regenerated."
    )})
    assert lab == "mass_disrupt"


def test_mass_pyroclasm_damage_each_creature() -> None:
    lab, _ = _winner({
        "oracle_text": "Pyroclasm deals 2 damage to each creature."
    })
    assert lab == "mass_disrupt"


def test_mass_armageddon_destroy_all_lands() -> None:
    lab, _ = _winner({"oracle_text": "Destroy all lands."})
    assert lab == "mass_disrupt"


def test_plan_residue_payoff_anthem() -> None:
    """Cards with no functional pattern hit fall to plan."""
    lab, _ = _winner({"oracle_text": "Creatures you control get +1/+1."})
    assert lab == "plan"


def test_r25_adventure_unions_face_labels() -> None:
    """Bonecrusher Giant // Stomp — Stomp's burn pattern fires off the
    adventure face, the body face contributes nothing functional."""
    card = {
        "card_faces": [
            {"oracle_text": (
                "When a player casts a spell, if Bonecrusher Giant "
                "is on the battlefield, it deals 2 damage to that player."
            )},
            {"oracle_text": "Stomp deals 2 damage to any target."},
        ]
    }
    scores = classify_by_rules(card)
    assert scores["targeted_disrupt"] >= 0.85, scores


def test_ex_returns_fired_rule_ids() -> None:
    """D15.3 — `classify_by_rules_ex` returns per-label rule ids that fired."""
    scores, reasons = classify_by_rules_ex(
        {"oracle_text": "Destroy target creature."}
    )
    assert scores["targeted_disrupt"] == 1.0
    assert reasons["targeted_disrupt"] == ["targeted:destroy"]
    # Non-firing labels have empty lists.
    assert reasons["ramp"] == []


def test_ex_dedups_across_faces() -> None:
    """Multi-face card firing the same rule twice → dedup preserves order."""
    _, reasons = classify_by_rules_ex({
        "card_faces": [
            {"oracle_text": "Destroy target creature."},
            {"oracle_text": "Destroy target creature."},
        ]
    })
    assert reasons["targeted_disrupt"] == ["targeted:destroy"]


def test_rule_descriptions_cover_every_rule_id() -> None:
    """Every id emitted by classify_by_rules_ex must have a description."""
    from biblioplex.classify.rules import (
        CA_PATTERNS,
        MASS_PATTERNS,
        RAMP_PATTERNS,
        TARGETED_PATTERNS,
    )
    all_ids = {
        rid
        for bucket in (RAMP_PATTERNS, CA_PATTERNS, TARGETED_PATTERNS, MASS_PATTERNS)
        for rid, _, _ in bucket
    }
    missing = all_ids - RULE_DESCRIPTIONS.keys()
    assert not missing, f"rule ids missing descriptions: {missing}"


def test_classify_by_rules_score_only_matches_ex() -> None:
    """Score-only wrapper matches the ex-variant's scores exactly."""
    card = {"oracle_text": "Draw two cards. Destroy target creature."}
    scores_only = classify_by_rules(card)
    scores_ex, _ = classify_by_rules_ex(card)
    assert scores_only == scores_ex


def test_r26_mdfc_front_face_ramp_back_face_land() -> None:
    """Tangled-Florahedron-shape — front-face creature ramp, back-face
    land. The front-face ramp must show up even with an empty land back."""
    card = {
        "card_faces": [
            {"oracle_text": "{T}: Add one mana of any color."},
            {"oracle_text": ""},
        ]
    }
    scores = classify_by_rules(card)
    assert scores["ramp"] >= 0.9, scores


def _labels(text: str) -> set[str]:
    return {k for k, v in classify_by_rules({"oracle_text": text}).items() if v >= 0.5}


def test_r28_cost_reducer_is_ramp() -> None:
    """R28 — Foundry Inspector / Cloud Key shape: spells you cast cost less."""
    assert _labels("Artifact spells you cast cost {1} less to cast.") == {"ramp"}
    assert _labels(
        "Spells you cast of the chosen type cost {1} less to cast."
    ) == {"ramp"}


def test_r28_self_cost_reduction_is_not_ramp() -> None:
    """A card that only discounts itself accelerates nothing else."""
    assert _labels(
        "This spell costs {1} less to cast for each artifact you control."
    ) == {"plan"}


def test_r29_play_from_top_is_ca_engine() -> None:
    """R29 — Future-Sight shape (Rule 3 engine): play off the library top."""
    assert _labels(
        "You may play lands and cast spells from the top of your library."
    ) == {"card_advantage"}
    assert _labels(
        "As long as this attacked this turn, you may play the top card of "
        "your library."
    ) == {"card_advantage"}
    assert _labels("You may cast artifact spells from the top of your library.") == {
        "card_advantage"
    }


def test_r30_repeatable_tap_draw_is_ca_engine() -> None:
    """R30 — Iron Lad shape: a {T} ability that draws is a Rule 3 engine."""
    assert _labels(
        "{T}: Reveal the top card of your library. If it's an artifact card, "
        "draw a card."
    ) == {"card_advantage"}


def test_r30_tap_loot_and_sac_draw_stay_plan() -> None:
    """R5' break-even loot and one-shot sacrifice draw are not engines."""
    assert _labels("{T}: Draw a card, then discard a card.") == {"plan"}
    assert _labels("{1}, {T}, Sacrifice this artifact: Draw a card.") == {"plan"}


def test_r29_peeking_at_the_top_is_not_ca() -> None:
    """Looking at the top card is selection, not an extra card."""
    assert _labels(
        "Whenever you cast a spell, look at the top card of your library."
    ) == {"plan"}


def test_r29_cascade_reminder_is_not_play_from_top() -> None:
    """Cascade's reminder text isn't a play-off-the-top engine."""
    _, reasons = classify_by_rules_ex({"oracle_text": (
        "Cascade (When you cast this spell, exile cards from the top of your "
        "library until you exile a nonland card that costs less.)"
    )})
    assert "ca:play-from-top" not in reasons["card_advantage"]


def test_r30_tap_rummage_stays_plan() -> None:
    """R5' — discard-to-draw on a tap is break-even, not an engine."""
    assert _labels("{T}, Discard a card: Draw a card.") == {"plan"}


def test_r31_one_shot_cascade_and_discover_are_plan() -> None:
    """R31 — a single free spell is card flow, not an enlarged hand."""
    assert _labels("Cascade") == {"plan"}
    assert _labels("When this creature enters, discover 3.") == {"plan"}


def test_r31_granting_cascade_is_a_ca_engine() -> None:
    """R31 — a repeating cascade source is a Rule 3 engine."""
    assert _labels("Nontoken creature spells you cast have cascade.") == {
        "card_advantage"
    }
    assert _labels("The first spell you cast each turn has cascade.") == {
        "card_advantage"
    }
    assert _labels(
        "Whenever ~ attacks, you may tap two untapped creatures you control. "
        "If you do, discover 3."
    ) == {"card_advantage"}
    assert _labels("{T}, Exile a creature card from your graveyard: Discover X.") == {
        "card_advantage"
    }
    assert _labels(
        "Colorless spells you cast from your hand with mana value 7 or greater "
        'have "Cascade, cascade."'
    ) == {"card_advantage"}
    assert _labels("As you cast spells from your hand this turn, they gain cascade.") == {
        "card_advantage"
    }


def test_r32_repeating_impulse_to_hand_is_ca() -> None:
    """R32 — a recurring look-at-top-N, put-one-in-hand trigger is an engine."""
    assert _labels(
        "Whenever equipped creature attacks, look at the top six cards of your "
        "library. You may reveal an artifact card from among them and put it "
        "into your hand."
    ) == {"card_advantage"}
    assert _labels(
        "When this creature enters, look at the top four cards of your library. "
        "Put one of them into your hand."
    ) == {"plan"}


def test_r33_single_target_protection_is_targeted() -> None:
    assert _labels(
        "Target creature you control gets +2/+2 and gains hexproof until end of turn."
    ) == {"targeted_disrupt"}
    assert _labels("Change the target of target spell or ability with a single target.") == {
        "targeted_disrupt"
    }


def test_r33_one_shot_board_protection_is_targeted_too() -> None:
    """It answers one moment, not many permanents (Teferi's Protection)."""
    assert _labels("All permanents you control phase out.") == {"targeted_disrupt"}
    assert _labels("Creatures you control gain indestructible until end of turn.") == {
        "targeted_disrupt"
    }


def test_r33_static_hexproof_is_not_protection() -> None:
    assert _labels("Hexproof") == {"plan"}
    assert _labels("Equipped creature has hexproof and haste.") == {"plan"}


def test_card_name_in_its_own_text_never_fires_a_rule() -> None:
    """Plasma Cascade names itself; that isn't the cascade keyword."""
    card = {
        "name": "Plasma Cascade",
        "oracle_text": "Plasma Cascade deals 3 damage to any target.",
    }
    assert classify_by_rules(card)["card_advantage"] == 0.0


def test_r34_reminder_text_is_not_classified() -> None:
    """Parenthesised reminder text describes a keyword; it is not the card's own text."""
    assert _labels("({T}: Add {B} or {R}.)\nThis land enters tapped.") == {"plan"}
    assert _labels(
        "Echo {G}{G} (At the beginning of your upkeep, sacrifice it unless you pay its echo "
        "cost.)\nWhen this creature enters, draw a card."
    ) == {"plan"}
    assert _labels(
        "Spells you cast have affinity for artifacts. (They cost {1} less to cast for each "
        "artifact you control.)"
    ) == {"plan"}


def test_r34_basic_landcycling_and_powerstone_stay_ramp() -> None:
    assert _labels(
        "Basic landcycling {2} ({2}, Discard this card: Search your library for a basic land "
        "card, reveal it, put it into your hand, then shuffle.)"
    ) == {"ramp"}
    assert _labels(
        "When this creature enters, create a tapped Powerstone token. (It's an artifact with "
        '"{T}: Add {C}. This mana can\'t be spent to cast a nonartifact spell.")'
    ) == {"ramp"}


def test_r34_clue_and_blood_makers_are_card_advantage() -> None:
    assert _labels("When this creature enters, investigate. (Create a Clue token.)") == {
        "card_advantage"
    }
    assert _labels("Whenever you cast a spell, create a Blood token.") == {"card_advantage"}
    assert _labels("Whenever this creature attacks, it connives. (Draw a card, then discard a card.)") == {
        "plan"
    }


def test_r15_destroy_with_adjectives_is_targeted() -> None:
    assert _labels("Destroy target nonblack attacking creature.") == {"targeted_disrupt"}
    assert _labels("Destroy up to one target creature.") == {"targeted_disrupt"}
    assert _labels("Destroy target nonland, nontoken permanent an opponent controls.") == {
        "targeted_disrupt"
    }


def test_r15_destroying_your_own_permanent_is_not_removal() -> None:
    assert _labels("{T}: Destroy target permanent you own.") == {"plan"}
    assert _labels("{B}: Destroy target artifact, creature, or land you control.") == {"plan"}


def test_r9_graveyard_recursion_is_not_bounce() -> None:
    """Raise Dead / Gravedigger return a card from the graveyard; that is plan."""
    assert _labels("Return target creature card from your graveyard to your hand.") == {"plan"}
    assert _labels(
        "When this creature enters, return target creature card from your graveyard to your hand."
    ) == {"plan"}


def test_bounce_still_targeted() -> None:
    assert _labels("Return target creature to its owner's hand.") == {"targeted_disrupt"}
    assert _labels(
        "Return target creature defending player controls with toughness 2 or less to its "
        "owner's hand."
    ) == {"targeted_disrupt"}
    # Own-permanent save is protection (R33), still targeted.
    assert _labels("Return target permanent you control to its owner's hand.") == {
        "targeted_disrupt"
    }


def test_r35_minus_x_minus_x_is_removal() -> None:
    assert _labels("Target creature gets -X/-X until end of turn.") == {"targeted_disrupt"}
    assert _labels("When this creature enters, target creature an opponent controls gets -1/-1 until end of turn.") == {
        "targeted_disrupt"
    }
    assert _labels("Put three -1/-1 counters on target creature.") == {"targeted_disrupt"}


def test_r35_minus_n_zero_and_own_creature_are_not_removal() -> None:
    assert _labels("Target creature gets -3/-0 until end of turn.") == {"plan"}
    assert _labels("When this creature enters, put a -1/-1 counter on target creature you control.") == {
        "plan"
    }
    assert _labels("Target creature you control gets -1/-1 until end of turn.") == {"plan"}


def test_r36_damage_equal_to_and_x_damage_are_removal() -> None:
    assert _labels("~ deals X damage to any target.") == {"targeted_disrupt"}
    assert _labels("When this creature enters, it deals damage equal to its power to any target.") == {
        "targeted_disrupt"
    }
    assert _labels("Target creature you control deals damage equal to its power to target creature you don't control.") == {
        "targeted_disrupt"
    }


def test_r36_fight_is_removal() -> None:
    assert _labels("Target creature you control fights target creature you don't control.") == {
        "targeted_disrupt"
    }
    assert _labels("When this creature enters, it fights up to one target creature you don't control.") == {
        "targeted_disrupt"
    }
    assert _labels("{2}: This creature fights another target creature you control.") == {"plan"}


def test_r37_extra_land_drop_is_ramp() -> None:
    assert _labels("You may play an additional land on each of your turns.") == {"ramp"}
    assert _labels("You may play two additional lands this turn.") == {"ramp"}


def test_r38_mana_multipliers_are_ramp() -> None:
    assert _labels(
        "Whenever enchanted land is tapped for mana, its controller adds an additional {G}."
    ) == {"ramp"}
    assert _labels(
        "{T}, Sacrifice an artifact: Add an amount of {R} equal to the sacrificed artifact's "
        "mana value."
    ) == {"ramp"}
    assert _labels("If you tap a permanent for mana, it produces twice as much of that mana.") == {
        "ramp"
    }


def test_r2_counterspell_that_refunds_mana_stays_targeted_only() -> None:
    assert _labels(
        "Counter target spell. Add an amount of {C} equal to that spell's mana value."
    ) == {"targeted_disrupt"}


def test_r39_typed_land_fetch_is_ramp() -> None:
    assert _labels("Search your library for a Forest card, reveal it, put it into your hand.") == {
        "ramp"
    }
    assert _labels(
        "Search your library for up to two Forest cards, put them onto the battlefield tapped."
    ) == {"ramp"}


def test_r39_fetchland_and_typecycling_are_not_ramp() -> None:
    """R1: a fetchland is a land. Typecycling is an open question (not ramp)."""
    assert _labels(
        "{T}, Pay 1 life, Sacrifice this land: Search your library for a Forest or Plains card, "
        "put it onto the battlefield, then shuffle."
    ) == {"plan"}
    assert _labels(
        "Forestcycling {2} ({2}, Discard this card: Search your library for a Forest card.)"
    ) == {"plan"}


def test_r39_untap_land_ability_is_ramp_but_refund_is_not() -> None:
    assert _labels("{T}: Untap target land.") == {"ramp"}
    assert _labels("Counter target spell. Untap up to three lands.") == {"targeted_disrupt"}


def test_r39_land_from_graveyard_to_battlefield_is_ramp() -> None:
    assert _labels("When this creature enters, return target land card from your graveyard to the battlefield.") == {
        "ramp"
    }


def test_r4_treasure_you_create_is_ramp_opponent_creates_is_not() -> None:
    assert _labels("When this creature enters, create a Treasure token.") == {"ramp"}
    assert _labels("{T}: Target opponent creates X Treasure tokens.") == {"plan"}
    assert _labels(
        "If an opponent would create a Treasure token beyond the first one, instead you draw a card."
    ) == {"plan"}


def test_r40_pacifism_style_aura_is_targeted() -> None:
    assert _labels("Enchant creature\nEnchanted creature can't attack or block.") == {
        "targeted_disrupt"
    }
    assert _labels(
        "Enchant creature\nEnchanted creature doesn't untap during its controller's untap step."
    ) == {"targeted_disrupt"}


def test_r40_permanent_steal_is_targeted_threaten_is_not() -> None:
    assert _labels("Gain control of target creature with mana value X or less.") == {
        "targeted_disrupt"
    }
    assert _labels(
        "Gain control of target creature until end of turn. Untap that creature. "
        "It gains haste until end of turn."
    ) == {"plan"}


def test_r40_steal_auras_are_targeted() -> None:
    """Control Magic / Confiscate phrase the steal as 'You control enchanted ...'."""
    assert _labels("Enchant creature\nYou control enchanted creature.") == {"targeted_disrupt"}
    assert _labels("Enchant permanent\nYou control enchanted permanent.") == {
        "targeted_disrupt"
    }


def _land(text: str, type_line: str = "Land") -> set[str]:
    s = classify_by_rules({"oracle_text": text, "type_line": type_line})
    return {k for k, v in s.items() if v >= 0.5}


def test_r41_lands_that_make_normal_mana_are_not_ramp() -> None:
    assert _land("{T}: Add one mana of any color in your commander's color identity.") == {
        "plan"
    }
    assert _land("({T}: Add {B} or {R}.)", "Land — Swamp Mountain") == {"plan"}
    assert _land(
        "{T}, Pay 1 life, Sacrifice this land: Search your library for an Island or "
        "Swamp card, put it onto the battlefield, then shuffle."
    ) == {"plan"}


def test_r41_bounce_lands_are_not_ramp() -> None:
    assert _land(
        "This land enters tapped.\nWhen this land enters, return a land you control "
        "to its owner's hand.\n{T}: Add {G}{U}."
    ) == {"plan"}
    assert _land(
        "When this land enters, sacrifice it unless you return an untapped Island "
        "you control to its owner's hand.\n{T}: Add {C}{U}."
    ) == {"plan"}
    assert _land("{T}: Add {C}.\n{U/R}, {T}: Add {U}{U}, {U}{R}, or {R}{R}.") == {"plan"}
    assert _land("{T}: Add {C}.\n{1}, {T}: Add two mana of different colors.") == {"plan"}


def test_r41_lands_that_make_extra_mana_are_ramp() -> None:
    assert _land("{T}: Add {C}{C}. This land deals 2 damage to you.") == {"ramp"}
    assert _land("{T}: Add {G} for each creature you control.") == {"ramp"}
    assert _land("{2}, {T}: Add {B} for each Swamp you control.") == {"ramp"}
    assert _land(
        "{T}: Add {C}. If you control an Urza's Mine and an Urza's Power-Plant, "
        "add {C}{C}{C} instead.",
        "Land — Urza's Tower",
    ) == {"ramp"}
    assert _land("{T}: Add three mana of any one color.") == {"ramp"}
    assert _land(
        "{T}: Add {C}.\n{2}, {T}, Sacrifice this land: Search your library for up to "
        "two basic land cards that share a land type, put them onto the battlefield "
        "tapped, then shuffle."
    ) == {"ramp"}
    assert _land("{T}: Add {C}.\n{1}, {T}: Untap target land.") == {"ramp"}


def test_r41_only_lands_are_gated() -> None:
    assert _land("{T}: Add {C}.", "Artifact") == {"ramp"}
    assert _labels("{T}: Add {C}.") == {"ramp"}  # no type_line: unchanged
    mdfc = {
        "type_line": "Creature — Human Warlock // Land",
        "card_faces": [
            {"name": "A", "type_line": "Creature — Human Warlock", "oracle_text": "Flying"},
            {"name": "B", "type_line": "Land", "oracle_text": "{T}: Add {W}."},
        ],
    }
    assert classify_by_rules(mdfc)["ramp"] == 0.0


def test_r41_lands_keep_their_other_roles() -> None:
    assert _land("When this land enters, exile target player's graveyard.\n{T}: Add {B}.") == {
        "targeted_disrupt"
    }


def test_damage_to_each_opponent_is_not_a_wipe() -> None:
    """Burn and drain to players (Y'shtola, Tezzeret's +2) leave the board alone."""
    for text in (
        "Whenever you cast a noncreature spell with mana value 3 or greater, "
        "Y'shtola deals 2 damage to each opponent and you gain 2 life.",
        "+2: Tezzeret deals X damage to each opponent, where X is the number of artifacts you control.",
        "At the beginning of your upkeep, this deals 1 damage to each player.",
    ):
        assert classify_by_rules({"oracle_text": text, "type_line": "Creature"})["mass_disrupt"] == 0


def test_damage_to_each_creature_is_still_a_wipe() -> None:
    for text in (
        "Pyroclasm deals 2 damage to each creature.",
        "Earthquake deals X damage to each creature without flying and each player.",
        "It deals 3 damage to each other creature.",
    ):
        assert classify_by_rules({"oracle_text": text, "type_line": "Sorcery"})["mass_disrupt"] > 0


def test_r42_group_draw_and_opponent_draw_triggers_are_card_advantage() -> None:
    for text in (
        "At the beginning of each player's draw step, if this artifact is untapped, that player "
        "draws an additional card.",
        "Whenever an opponent draws a card, you may pay {1}. If you do, draw a card.",
        "Flash\nFlying\nWhenever an opponent draws their second card each turn, you draw a card.",
        "Flash\nWhenever an opponent searches their library, you gain 1 life and draw a card.",
    ):
        assert _labels(text) == {"card_advantage"}, text


def test_r42_opponent_draw_triggers_that_pay_something_else_are_not() -> None:
    assert _labels(
        "Whenever an opponent draws a card, that player may pay {2}. If the player doesn't, "
        "you create a Treasure token."
    ) == {"ramp"}
    assert _labels("Whenever an opponent draws a card, that player loses 1 life.") == {"plan"}


def test_r43_oblivion_ring_wording_is_targeted() -> None:
    for text in (
        "When this enchantment enters, exile another target nonland permanent.",
        "When this enchantment enters, for each opponent, exile up to one target nonland "
        "permanent that player controls until this enchantment leaves the battlefield.",
    ):
        assert _labels(text) == {"targeted_disrupt"}, text


def test_r43_blinking_your_own_permanent_is_not_removal() -> None:
    assert _labels(
        "When this creature enters, you may exile another target permanent you control, then "
        "return that card to the battlefield under its owner's control."
    ) == {"plan"}


def test_r43_auras_that_strip_a_permanent_are_targeted_and_never_ramp() -> None:
    assert _labels(
        "Enchant creature\nEnchanted creature is an Insect artifact creature with base power and "
        "toughness 0/1 and has indestructible, and it loses all other abilities, card types, and "
        "creature types."
    ) == {"targeted_disrupt"}
    assert _labels(
        "Enchant creature, land, or planeswalker\nEnchanted permanent is a colorless land with "
        "\"{T}: Add {C}\" and loses all other card types and abilities."
    ) == {"targeted_disrupt"}
    assert _labels('Enchant land\nEnchanted land has "{T}: Add two mana of any one color."') == {"ramp"}


def test_r42_any_repeating_draw_is_an_engine_loot_is_not() -> None:
    for text in (
        "Whenever one or more other creatures die, draw a card.",
        "{3}, {T}, Pay life equal to the number of colors in your commanders' color identity: "
        "Draw a card.",
        "{3}{U}: Draw a card.",
        "Tap two untapped artifacts you control: Draw a card.",
    ):
        assert _labels(text) == {"card_advantage"}, text
    for text in (
        "Whenever you gain life, draw a card, then discard a card.",
        "{2}, Sacrifice this artifact: Draw a card.",
        "Whenever you draw a card, this creature gets +1/+1 until end of turn.",
    ):
        assert "card_advantage" not in _labels(text), text


def test_r44_mana_tokens_shared_mana_and_nontoken_exile() -> None:
    assert _labels("When this enters, create two tapped Vibranium tokens.") == {"ramp"}
    assert _labels(
        "At the beginning of each player's first main phase, that player adds {C} for each "
        "artifact they control."
    ) == {"ramp"}
    assert "targeted_disrupt" in _labels(
        "When this creature enters, you may exile target nontoken creature."
    )
    for blink in (
        "Exile target nontoken permanent, then return it to the battlefield under its owner's control.",
        "Exile target nontoken creature. Return it to the battlefield at the beginning of the next end step.",
        "Exile target nontoken creature you own and the top two cards of your library.",
    ):
        assert "targeted_disrupt" not in _labels(blink), blink


def test_lander_makers_are_ramp() -> None:
    text = "When this creature enters, create a Lander token."
    assert classify_by_rules({"oracle_text": text})["ramp"] >= 0.5
    assert classify_by_rules({"oracle_text": "Create a 1/1 Highlander token."})["ramp"] < 0.5


@pytest.mark.parametrize(("source", "ramp"), [
    ("Destroy target nonland permanent. Its controller creates a Lander token.", False),
    ("Destroy up to one target nonland permanent. Its controller creates a tapped "
     "Powerstone token.", False),
    ("When this creature dies, each player creates a Lander token.", True),
    ("When this creature enters, you and target opponent each create a tapped "
     "Powerstone token.", True),
])
def test_mana_tokens_are_ramp_only_when_you_get_one(source: str, ramp: bool) -> None:
    assert (classify_by_rules({"oracle_text": source})["ramp"] >= 0.5) is ramp


@pytest.mark.parametrize(("source", "removal"), [
    ("Exile target card that's an instant or sorcery from your graveyard.", False),
    ("Exile target creature card from your graveyard. Create a token copy.", False),
    ("Exile target card from a graveyard.", True),
    ("Exile target creature. Return a card from your graveyard to your hand.", True),
])
def test_exiling_from_your_own_graveyard_is_not_removal(source: str, removal: bool) -> None:
    assert (classify_by_rules({"oracle_text": source})["targeted_disrupt"] >= 0.5) is removal


@pytest.mark.parametrize(("text", "roles"), [
    # R14: one creature per player is an edict, whoever else pays it.
    ("When this creature enters, each player sacrifices a creature of their choice.", {"targeted_disrupt"}),
    ("When this creature enters, each player sacrifices a nontoken creature of their choice.", {"targeted_disrupt"}),
    ("Whenever a creature you control dies, each other player sacrifices a creature.", {"targeted_disrupt"}),
    # R8, R45: hands and piles that net more than one card.
    ("Each player discards their hand, then draws cards equal to the greatest number of cards a "
     "player discarded this way.", {"card_advantage"}),
    ("Reveal the top five cards of your library. An opponent separates those cards into two piles. "
     "Put one pile into your hand and the other into your graveyard.", {"card_advantage"}),
    ("When this creature enters, you become the monarch.", {"card_advantage"}),
    # R46: your own board and graveyard fuel are not disruption.
    ("Exile all creatures you control, then create that many tokens.", {"plan"}),
    ("Exile all creatures you don't control.", {"mass_disrupt"}),
    ("{2}{U}{B}: Exile target creature card from a graveyard. Create a token that's a copy of it.", {"plan"}),
    ("{G}: Exile target card from a graveyard. If it was a creature card, you gain 1 life.", {"targeted_disrupt"}),
])
def test_edicts_piles_monarch_and_fuel(text: str, roles: set[str]) -> None:
    scores = classify_by_rules({"oracle_text": text})
    assert {k for k, v in scores.items() if v >= 0.5} == roles
