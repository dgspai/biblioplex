# WOTC Commander bracket estimator

Rough 1–5 bracket estimate for a decklist per WOTC's Commander bracket
system (announced Sept 2024). Endpoint: `POST /decks/bracket`. Pure
logic lives in `src/biblioplex/decklist/bracket.py`.

## Heuristic estimate

Treat the number as a heuristic estimate, not a ruling. The ladder counts combos without weighing their size or how fast the deck can assemble them, so any combo puts a deck at 4 and only a combo backed by three or more fast mana cards reaches 5. The estimate also moves while the combo import is still running, since it counts only the combos imported so far.

## Not authoritative

WOTC's system is a spirit-of-the-format guideline without hard
thresholds. The signals + thresholds encoded here are a defensible
first-cut interpretation, not a definitive scoring rubric. Two players
running the same deck may reasonably disagree with our bracket output;
that's expected and cannot be fixed without WOTC publishing a scoring
formula.

## Signals

| Signal | Source | Notes |
| --- | --- | --- |
| `game_changers` | Scryfall's `game_changer` flag on each card | Follows WOTC's list as Scryfall updates it. `is:gamechanger` searches the same cards. |
| `fast_mana` | Artifacts, instants and sorceries with the ramp role that either cost 0 and carry the Tagger slug `manaless-value`, or cost 1 and carry `adds-multiple-mana` or `ritual` | Mana Vault, Chrome Mox, Lotus Petal, Dark Ritual, ... Sol Ring is left out: nearly every deck runs it. Tagger has no fast-mana slug of its own. |
| `mld` | Scryfall Tagger `mass-land-denial` slug | Armageddon, Ravages of War, Winter Orb, ... |
| `tutors` | Scryfall Tagger `tutor` slug, minus cards also tagged `tutor-land` | Includes narrow tutors. Land search (fetchlands, Cultivate, Path to Exile) carries `tutor` too and is left out. |
| `extra_turns` | Scryfall Tagger `extra-turn` slug | Time Warp, Temporal Manipulation, Alrund's Epiphany, ... |
| `combos` | Count from the combos table, filtered to combos whose full card set is a subset of the deck (`combos.oracle_ids <@ deck_oracle_ids`) and whose generic requirements (e.g. "1x Persist Creature") other deck cards meet; requirements we can't check count as met | Only surfaces when `COMBOS_SOURCE_URL` is set + a refresh has completed. Combo count is the strongest single signal in the ladder below. |

## Bracket ladder (first match wins)

```
combos >= 1 AND fast_mana >= 3             → 5 (cEDH)
combos >= 1                                → 4 (Optimized)
game_changers >= 4                         → 4 (Optimized)
mld >= 1                                   → 4 (Optimized)
game_changers >= 1                         → 3 (Upgraded)
fast_mana >= 2                             → 3 (Upgraded)
tutors >= 3                                → 3 (Upgraded)
extra_turns >= 1                           → 3 (Upgraded)
tutors >= 1                                → 2 (Core)
fast_mana >= 1                             → 2 (Core)
(no signals)                               → 1 (Exhibition)
```

## Operational notes

* **Deployment dependency.** `fast_mana`, `mld`, `tutors` and `extra_turns` need the oracle-tag ingest to have run at least once; until then they report 0. Trigger `/admin/refresh?stages=tags` after the first `up`.
* **Slug drift.** The slugs live in `_SIGNALS_SQL` in `src/biblioplex/routers/decks/bracket.py`. A slug that tags nothing reports 0 without an error, so check it with `GET /tags?prefix=<slug>`.

## Response shape

```json
{
  "object": "deck_bracket",
  "bracket": 3,
  "signals": {
    "game_changers": 2,
    "fast_mana": 1,
    "mld": 0,
    "tutors": 0,
    "extra_turns": 1,
    "combos": 0
  },
  "game_changers": ["Rhystic Study", "Smothering Tithe"],
  "notes": [
    "2 game changers",
    "1 extra turn card"
  ],
  "unresolved": []
}
```

Notes are human-readable strings listing which signals triggered the
chosen bracket floor. Multiple notes fire when several signals
simultaneously met the same-bracket threshold.
