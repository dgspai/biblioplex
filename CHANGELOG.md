# CHANGELOG

<!-- version list -->

## v0.62.0 (2026-12-31)

### Features

- **hub**: Save only what the screen shows, keep unsent ticks, and make Back work
  ([#99](https://github.com/dgspai/biblioplex/pull/99),
  [`ce55c6b`](https://github.com/dgspai/biblioplex/commit/ce55c6b9b7f2c8219536d372ca8f2d44ed263089))

### Additional Release Information

- **hub**: Before upgrading, run `ALTER TABLE inventory ADD COLUMN IF NOT EXISTS language text;
  ALTER TABLE inventory ADD COLUMN IF NOT EXISTS condition text;` and after upgrading import your
  collection again, to fill in the language and condition of your cards.


## v0.61.0 (2026-12-30)

### Features

- **hub**: Show a card's version even when you own only one
  ([#98](https://github.com/dgspai/biblioplex/pull/98),
  [`b468bef`](https://github.com/dgspai/biblioplex/commit/b468befa27cae67955541fa35936f1384d34c4d6))


## v0.60.0 (2026-12-30)

### Features

- **hub**: Choose card versions, and fix the third playtest's findings
  ([#97](https://github.com/dgspai/biblioplex/pull/97),
  [`1fccb59`](https://github.com/dgspai/biblioplex/commit/1fccb59b69f603163d2c6ce5dd05f8bdb84ca4a6))


## v0.59.0 (2026-12-29)

### Features

- **hub**: Change a deck's mark ([#96](https://github.com/dgspai/biblioplex/pull/96),
  [`bd10d51`](https://github.com/dgspai/biblioplex/commit/bd10d51e609b897b9c1487bcefb42a85be0aeb11))


## v0.58.0 (2026-12-29)

### Features

- **hub**: Choose the mark on add, put retired cards away, reuse retired marks
  ([#95](https://github.com/dgspai/biblioplex/pull/95),
  [`93be01f`](https://github.com/dgspai/biblioplex/commit/93be01f8cba89eddb62c7255b66510c98253197d))


## v0.57.1 (2026-12-29)

### Bug Fixes

- **api**: Send only error text we wrote ([#94](https://github.com/dgspai/biblioplex/pull/94),
  [`f2ba5fd`](https://github.com/dgspai/biblioplex/commit/f2ba5fd7de9de0402ee623b11f81e7d14b30c995))


## v0.57.0 (2026-12-28)

### Features

- **hub**: One clear place, name and next step for every deck and card
  ([#93](https://github.com/dgspai/biblioplex/pull/93),
  [`b6a96ab`](https://github.com/dgspai/biblioplex/commit/b6a96ab14d7cce190d19c9b1eb3f5c8bc89dbce6))


## v0.56.0 (2026-12-28)

### Features

- **hub**: Finish in parts, undo, update and complete, plus deck builder fixes
  ([#92](https://github.com/dgspai/biblioplex/pull/92),
  [`41bf0a2`](https://github.com/dgspai/biblioplex/commit/41bf0a2e21de87e4ac511109e906f8a459ba6dde))


## v0.55.0 (2026-12-28)

### Features

- **hub**: Deck list in the Hub, and card locations in the deck builder
  ([#91](https://github.com/dgspai/biblioplex/pull/91),
  [`f1c52ea`](https://github.com/dgspai/biblioplex/commit/f1c52ea452346f21b5793ad95a7f759928a641d7))


## v0.54.0 (2026-12-27)

### Features

- **hub**: Mark basic lands, and one row for every real card
  ([#90](https://github.com/dgspai/biblioplex/pull/90),
  [`5fce360`](https://github.com/dgspai/biblioplex/commit/5fce360fd03c0813a420b799b832b22045b8606f))


## v0.53.0 (2026-12-27)

### Features

- **web**: Give the Hub the Collection layout, with Pools and Cards
  ([#89](https://github.com/dgspai/biblioplex/pull/89),
  [`502b6ae`](https://github.com/dgspai/biblioplex/commit/502b6aed845fe088c803b8001566ecd620104db6))


## v0.52.0 (2026-12-27)

### Features

- **decks**: Hub for sharing cards between decks
  ([#88](https://github.com/dgspai/biblioplex/pull/88),
  [`c7885f9`](https://github.com/dgspai/biblioplex/commit/c7885f91c272355a03b629aa7912fcc0741e57b2))

### Additional Release Information

- **decks**: The Hub adds five tables. Before starting the new version on an existing install, run
  `CREATE TABLE IF NOT EXISTS pools (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT
  NULL, colours jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now()); CREATE TABLE IF NOT
  EXISTS pool_versions (pool_id uuid NOT NULL REFERENCES pools(id) ON DELETE CASCADE, version int
  NOT NULL CHECK (version >= 1), state jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT
  now(), PRIMARY KEY (pool_id, version)); CREATE TABLE IF NOT EXISTS pool_drafts (pool_id uuid
  PRIMARY KEY REFERENCES pools(id) ON DELETE CASCADE, base_version int NOT NULL, added jsonb NOT
  NULL DEFAULT '[]'::jsonb, retired jsonb NOT NULL DEFAULT '[]'::jsonb, ticks jsonb NOT NULL DEFAULT
  '{}'::jsonb); CREATE TABLE IF NOT EXISTS pool_ready (pool_id uuid NOT NULL REFERENCES pools(id) ON
  DELETE CASCADE, deck_id uuid NOT NULL, cards jsonb NOT NULL, built_at timestamptz NOT NULL DEFAULT
  now(), PRIMARY KEY (pool_id, deck_id)); CREATE TABLE IF NOT EXISTS hub_settings (id int PRIMARY
  KEY DEFAULT 1 CHECK (id = 1), colours jsonb NOT NULL);` Without them the Hub does not load, and
  deleting a deck fails.


## v0.51.0 (2026-12-24)

### Features

- **decks**: Creature ability themes, commander combos and playtest fixes
  ([#87](https://github.com/dgspai/biblioplex/pull/87),
  [`9dd13ed`](https://github.com/dgspai/biblioplex/commit/9dd13ed2aa0f5895319291e36be77bd7ad7ca877))

### Additional Release Information

- **decks**: `/decks/analyze` no longer returns `flexed`, and its `focus` field is ignored. Role
  targets no longer depend on the deck's themes.


## v0.50.0 (2026-12-24)

### Features

- **decks**: Creature type themes, land scoring, and playtest fixes
  ([#86](https://github.com/dgspai/biblioplex/pull/86),
  [`0a407d7`](https://github.com/dgspai/biblioplex/commit/0a407d7ea421659c26e1d379570983bab4fb30fc))

### Additional Release Information

- **decks**: On first start the api re-scores every card's role in the background. Roles you edited
  yourself are kept.

- Importing the other Deckbox list (a wishlist file as inventory, or the reverse) now answers 409
  `wrong_list`. Scripts that mean it can send `allow_shrink=true`.


## v0.49.1 (2026-12-23)

### Bug Fixes

- **classify**: Mana tokens an opponent gets are not ramp
  ([#85](https://github.com/dgspai/biblioplex/pull/85),
  [`1470f47`](https://github.com/dgspai/biblioplex/commit/1470f47316f62a9686f46bbbbc3b2e36503ab9ce))


## v0.49.0 (2026-12-23)

### Features

- **decks**: Landfall-aware advice, safer imports, and playtest fixes
  ([#84](https://github.com/dgspai/biblioplex/pull/84),
  [`e44743c`](https://github.com/dgspai/biblioplex/commit/e44743c74fccced9451de0525959ebbe1de03694))

### Additional Release Information

- **decks**: On first start the api re-scores every card's role in the background. Roles you edited
  yourself are kept.

- Scripts that import with `replace` need `allow_shrink=true` when the new file holds less than half
  of the stored cards.


## v0.48.2 (2026-12-22)

### Bug Fixes

- **decks**: Rocks that read your own colours make no mana in a colourless deck
  ([#83](https://github.com/dgspai/biblioplex/pull/83),
  [`2560376`](https://github.com/dgspai/biblioplex/commit/25603766ead7fb92549175ab872e42a1f521d97b))


## v0.48.1 (2026-12-22)

### Bug Fixes

- **decks**: Medallions for colours the deck lacks discount nothing
  ([#82](https://github.com/dgspai/biblioplex/pull/82),
  [`0fbddc9`](https://github.com/dgspai/biblioplex/commit/0fbddc9f1308966f18521667ccfc283a60099b80))


## v0.48.0 (2026-12-22)

### Features

- **build**: Colourless decks done right, wishlist filter, and playtest fixes
  ([#81](https://github.com/dgspai/biblioplex/pull/81),
  [`4f4acda`](https://github.com/dgspai/biblioplex/commit/4f4acda1b0bd6b47df6e58b6ac8a9f09389e0f8d))

### Additional Release Information

- **build**: New role labels appear after the next refresh. Roles you edited yourself are kept.


## v0.47.0 (2026-12-22)

### Features

- **decks**: Save the deck plan, truer roles and costs, and a simpler phone builder
  ([#80](https://github.com/dgspai/biblioplex/pull/80),
  [`0bf392d`](https://github.com/dgspai/biblioplex/commit/0bf392d1f0ccf9de81cecbeedf38875eae0ef58f))

### Additional Release Information

- **decks**: Before upgrading, run `ALTER TABLE decks ADD COLUMN IF NOT EXISTS themes text[] NOT
  NULL DEFAULT '{}', ADD COLUMN IF NOT EXISTS target_bracket smallint CHECK (target_bracket BETWEEN
  1 AND 5);`

- New role labels and prices appear after the next refresh. Roles you edited yourself are kept.


## v0.46.0 (2026-12-22)

### Features

- **build**: Persistent themes, target bracket, one-tap cut, and playtest fixes
  ([#79](https://github.com/dgspai/biblioplex/pull/79),
  [`fcdeef8`](https://github.com/dgspai/biblioplex/commit/fcdeef80cf0f0a165121de6dfc05cdc9504d10a8))


## v0.45.3 (2026-12-21)

### Bug Fixes

- **build**: Cross-device draft duplicates; sample hand images
  ([#78](https://github.com/dgspai/biblioplex/pull/78),
  [`c07127b`](https://github.com/dgspai/biblioplex/commit/c07127b2e50c182247e988f153291cca62d94d7a))


## v0.45.2 (2026-12-20)

### Bug Fixes

- **build**: Several Cut role chips can be picked at once
  ([#77](https://github.com/dgspai/biblioplex/pull/77),
  [`cb3d88a`](https://github.com/dgspai/biblioplex/commit/cb3d88a0879badc05d9301aee3f99c3ddd7d8777))


## v0.45.1 (2026-12-20)

### Bug Fixes

- Import commander block without Deck heading; build chips exclude on second tap
  ([#76](https://github.com/dgspai/biblioplex/pull/76),
  [`df000f1`](https://github.com/dgspai/biblioplex/commit/df000f14fb808b51be695105fecddf548027ccdf))


## v0.45.0 (2026-12-20)

### Features

- **build**: Playtest fixes — 8-step wizard, bracket breakdown, compare picker
  ([#75](https://github.com/dgspai/biblioplex/pull/75),
  [`1feb7f0`](https://github.com/dgspai/biblioplex/commit/1feb7f04a1dc288e43b5bd0a349d11995694f0bd))


## v0.44.1 (2026-12-19)

### Bug Fixes

- **api**: /health embeddings_count reports the real total
  ([#74](https://github.com/dgspai/biblioplex/pull/74),
  [`fa0f2c1`](https://github.com/dgspai/biblioplex/commit/fa0f2c1bdef6fbfc036f7697a1d992e15b78fc77))


## v0.44.0 (2026-12-19)

### Features

- **decks**: Cut suggestions flag plan cards off the commanders' theme
  ([#72](https://github.com/dgspai/biblioplex/pull/72),
  [`31102ab`](https://github.com/dgspai/biblioplex/commit/31102abfcd6e0fdf34e0440a63976dc0942e8e1b))


## v0.43.0 (2026-12-19)

### Features

- **decks**: Cut suggestions name their closest kept alternatives
  ([#71](https://github.com/dgspai/biblioplex/pull/71),
  [`c04aa39`](https://github.com/dgspai/biblioplex/commit/c04aa39229ec2c5bf881218c1f1230bace84a3d0))


## v0.42.0 (2026-12-19)

### Features

- **decks**: Cut step ranks by popularity and focus, plus live-run fixes
  ([#70](https://github.com/dgspai/biblioplex/pull/70),
  [`8c77d5a`](https://github.com/dgspai/biblioplex/commit/8c77d5a5fae6a1765e306c6d3af9d4e84c03ac99))


## v0.41.0 (2026-12-19)

### Features

- **web**: Sort dropdown on the Cut step's suggestions
  ([#69](https://github.com/dgspai/biblioplex/pull/69),
  [`5c7f568`](https://github.com/dgspai/biblioplex/commit/5c7f568e3f29b34f148b629a60567965aeddf29c))


## v0.40.0 (2026-12-19)

### Features

- **web**: Sort dropdown on the build Deck list
  ([#68](https://github.com/dgspai/biblioplex/pull/68),
  [`674aa97`](https://github.com/dgspai/biblioplex/commit/674aa9722a8bbfb8f01e345742b15c62866401dc))


## v0.39.0 (2026-12-19)

### Features

- **web**: Chip for every role on the Cut step ([#67](https://github.com/dgspai/biblioplex/pull/67),
  [`cc1225c`](https://github.com/dgspai/biblioplex/commit/cc1225cf57bb55e86aa5440017b8448189babe75))


## v0.38.0 (2026-12-19)

### Features

- **web**: +/- stepper on basic lands in the build decklist
  ([#66](https://github.com/dgspai/biblioplex/pull/66),
  [`2a6d64a`](https://github.com/dgspai/biblioplex/commit/2a6d64aa597b2bf3d628b1b9f0041d349b883c2e))


## v0.37.0 (2026-12-17)

### Features

- **web**: List/Stack toggle on the Cut step's deck section
  ([#65](https://github.com/dgspai/biblioplex/pull/65),
  [`393cae4`](https://github.com/dgspai/biblioplex/commit/393cae4cd6f6d65b3e59382ea30e0905e55e920b))


## v0.36.0 (2026-12-17)

### Features

- **web**: Preview cut suggestions and show them as a card stack
  ([#64](https://github.com/dgspai/biblioplex/pull/64),
  [`8f631e2`](https://github.com/dgspai/biblioplex/commit/8f631e2e68e8be3744b4b8158c141f39ca5a65c7))


## v0.35.2 (2026-12-17)

### Bug Fixes

- **web**: Show and flip double-faced cards in the Build stack view
  ([#63](https://github.com/dgspai/biblioplex/pull/63),
  [`6888e8a`](https://github.com/dgspai/biblioplex/commit/6888e8a800efaa97ea314548b5b427f502310cb9))


## v0.35.1 (2026-12-15)

### Bug Fixes

- **web**: Name autocomplete in the Collection and Wishlist filters
  ([#62](https://github.com/dgspai/biblioplex/pull/62),
  [`4831cd7`](https://github.com/dgspai/biblioplex/commit/4831cd7a2f9d2aa1deef82e27ac1806b6bfff576))


## v0.35.0 (2026-12-15)

### Bug Fixes

- **dsl**: Rarity accepts Scryfall's one-letter names
  ([#61](https://github.com/dgspai/biblioplex/pull/61),
  [`e4d5660`](https://github.com/dgspai/biblioplex/commit/e4d5660d1a8e6450bbf3cc74056f1ff3d92ba795))

### Features

- **web**: Exclude with a second tap or a leading minus
  ([#60](https://github.com/dgspai/biblioplex/pull/60),
  [`fa89ecb`](https://github.com/dgspai/biblioplex/commit/fa89ecbe8282b61df212a2abff1ea0d2a9214ec3))


## v0.34.0 (2026-12-13)

### Features

- **decks**: Version history with inline diffs ([#59](https://github.com/dgspai/biblioplex/pull/59),
  [`d4469b9`](https://github.com/dgspai/biblioplex/commit/d4469b961f7080b948e6b24ee72a2a5e7fc74e3e))


## v0.33.0 (2026-12-12)

### Features

- **decks**: Share button and deck deep link ([#58](https://github.com/dgspai/biblioplex/pull/58),
  [`0b55640`](https://github.com/dgspai/biblioplex/commit/0b55640eabca4207794ce1e755a69bcdca530248))


## v0.32.1 (2026-12-10)

### Bug Fixes

- **decklist**: Normalise single-slash split-card names
  ([#57](https://github.com/dgspai/biblioplex/pull/57),
  [`af040c2`](https://github.com/dgspai/biblioplex/commit/af040c2aae269da5b834cccf4f4c81faa7373935))


## v0.32.0 (2026-12-09)

### Continuous Integration

- Rebuild Docker images for an existing tag ([#55](https://github.com/dgspai/biblioplex/pull/55),
  [`aee6ba5`](https://github.com/dgspai/biblioplex/commit/aee6ba5945c0dcee106d071e260151d9cac77dc9))

### Features

- Partner commanders in deck building ([#56](https://github.com/dgspai/biblioplex/pull/56),
  [`508f191`](https://github.com/dgspai/biblioplex/commit/508f191dc7df8a89cf1186a0e9ece84e322f6b0a))


## v0.31.3 (2026-12-09)

### Bug Fixes

- **decks**: Resolve Universes Beyond flavor names
  ([#54](https://github.com/dgspai/biblioplex/pull/54),
  [`7fbdfce`](https://github.com/dgspai/biblioplex/commit/7fbdfce57dbdce082d73830da6ba6da514fe4887))

### Additional Release Information

- **decks**: Printings gains a flavor_name column and a partial index. Apply in place, then run
  make refresh to populate it and rebuild deck indexes: ALTER TABLE printings ADD COLUMN IF NOT
  EXISTS flavor_name text; CREATE INDEX IF NOT EXISTS printings_flavor_name_lower_idx ON printings
  (LOWER(flavor_name)) WHERE flavor_name IS NOT NULL;


## v0.31.2 (2026-12-08)

### Bug Fixes

- Code-scanning SQL alerts, evaluation missing-cards tip, deck export
  ([#53](https://github.com/dgspai/biblioplex/pull/53),
  [`fc088ce`](https://github.com/dgspai/biblioplex/commit/fc088cec46798ab10888d00cf6418b13557e74e4))


## v0.31.1 (2026-12-08)

### Bug Fixes

- Deck import — commander counted twice, front-face card names unresolved
  ([#52](https://github.com/dgspai/biblioplex/pull/52),
  [`16ba38d`](https://github.com/dgspai/biblioplex/commit/16ba38dc04c40ff694105a3f95567d6265e9050c))


## v0.31.0 (2026-12-06)

### Features

- Sort Inventory and Wishlist, filter by favorites
  ([#51](https://github.com/dgspai/biblioplex/pull/51),
  [`ad1843a`](https://github.com/dgspai/biblioplex/commit/ad1843a82c9e1693599f99db08651a99e97b0753))


## v0.30.0 (2026-12-06)

### Features

- Favorite cards, and Top cards becomes Recommendations
  ([#50](https://github.com/dgspai/biblioplex/pull/50),
  [`dcaef3d`](https://github.com/dgspai/biblioplex/commit/dcaef3dcf282e66c31270dd4777198b1a5bcfcad))

### Additional Release Information

- Favorites need a new table. Before upgrading, run `CREATE TABLE IF NOT EXISTS favorites (oracle_id
  uuid PRIMARY KEY REFERENCES cards(oracle_id) ON DELETE CASCADE, created_at timestamptz NOT NULL
  DEFAULT now());` Without it, `/decks/recommendations` and `/favorites/*` return 500.

- Installs that never ran the #7 migration (per-printing inventory) get a 500 from the Inventory
  list. Catch up with `ALTER TABLE inventory ADD COLUMN IF NOT EXISTS collector_number text; ALTER
  TABLE inventory ADD COLUMN IF NOT EXISTS scryfall_id uuid; CREATE INDEX IF NOT EXISTS
  inventory_scryfall_id_idx ON inventory (scryfall_id);` then re-import the inventory CSV so the new
  columns fill in.


## v0.29.0 (2026-12-06)

### Features

- Top cards step in the deck builder ([#49](https://github.com/dgspai/biblioplex/pull/49),
  [`728698e`](https://github.com/dgspai/biblioplex/commit/728698e3753316284c1ca560225558b3293707cf))


## v0.28.0 (2026-12-04)

### Features

- **web**: Save row sits at the top of the review step
  ([#48](https://github.com/dgspai/biblioplex/pull/48),
  [`fbc5bed`](https://github.com/dgspai/biblioplex/commit/fbc5bed269749cc29016f5211359b0e6e67e7dc6))


## v0.27.0 (2026-12-02)

### Features

- **web**: Health signal on every deck-list row
  ([#47](https://github.com/dgspai/biblioplex/pull/47),
  [`7afe7c7`](https://github.com/dgspai/biblioplex/commit/7afe7c798be10c5acccd02788252e1a23e9e9423))


## v0.26.0 (2026-12-02)

### Features

- Cut step and add guard in the deck builder ([#46](https://github.com/dgspai/biblioplex/pull/46),
  [`36dc7c6`](https://github.com/dgspai/biblioplex/commit/36dc7c6491ee5d46d1ebe9fefb052303f2600c5b))


## v0.25.1 (2026-12-01)

### Bug Fixes

- **web**: Build wizard takes any number of basic lands, snow-covered and Wastes included
  ([#45](https://github.com/dgspai/biblioplex/pull/45),
  [`66773d1`](https://github.com/dgspai/biblioplex/commit/66773d10bf01be42b250b002296c19eb6d8699e6))


## v0.25.0 (2026-11-22)

### Features

- **config**: READ_STATEMENT_TIMEOUT_MS sets the request query timeout
  ([#43](https://github.com/dgspai/biblioplex/pull/43),
  [`7477813`](https://github.com/dgspai/biblioplex/commit/74778133f7d0bb477379295cbc2e4b7cd37e77ff))


## v0.24.0 (2026-11-22)

### Features

- **web**: Service worker serves the last good copy when the server fails
  ([#44](https://github.com/dgspai/biblioplex/pull/44),
  [`5b8356d`](https://github.com/dgspai/biblioplex/commit/5b8356dd26e6f6f9b490cb752ffe8f3a3470286d))


## v0.23.0 (2026-11-21)

### Features

- **combos**: Generic template requirements for combos
  ([#42](https://github.com/dgspai/biblioplex/pull/42),
  [`018fafb`](https://github.com/dgspai/biblioplex/commit/018fafbffaf28b4b51ba3ed15bf58ec09663ca87))

### Additional Release Information

- **combos**: Existing installs must create the combo template tables, then run a full refresh
  (cards and combos) so card text is re-stored with faces on separate lines and template
  requirements are ingested: CREATE TABLE IF NOT EXISTS combo_templates (id integer PRIMARY KEY,
  name text NOT NULL, scryfall_query text, oracle_ids uuid[]); CREATE TABLE IF NOT EXISTS
  combo_requires (combo_id text NOT NULL REFERENCES combos (id) ON DELETE CASCADE, template_id
  integer NOT NULL REFERENCES combo_templates (id), quantity integer NOT NULL DEFAULT 1, PRIMARY KEY
  (combo_id, template_id)); Until the tables exist, the combo endpoints fail.


## v0.22.0 (2026-11-21)

### Features

- **web**: Card detail links to a LigaMagic search
  ([#41](https://github.com/dgspai/biblioplex/pull/41),
  [`e7df194`](https://github.com/dgspai/biblioplex/commit/e7df19444e6b3dae1f5928c82fef128e573fee96))


## v0.21.0 (2026-11-20)

### Documentation

- One changelog, with migration notices from the release job
  ([#39](https://github.com/dgspai/biblioplex/pull/39),
  [`41888e9`](https://github.com/dgspai/biblioplex/commit/41888e9cb93c133808b60ed4b6b25af16f28b3ee))

### Features

- Build review combos grouped by what you need, and clickable
  ([#40](https://github.com/dgspai/biblioplex/pull/40),
  [`b7fc3d5`](https://github.com/dgspai/biblioplex/commit/b7fc3d59c7368d84107a7fab5aaa5fa61917b12e))


## v0.20.0 (2026-11-20)

### Features

- Land row in the advanced filter, docs for recent features
  ([#38](https://github.com/dgspai/biblioplex/pull/38),
  [`1ffffc9`](https://github.com/dgspai/biblioplex/commit/1ffffc9c2f250d361308a123a2d05531fda10a97))


## v0.19.0 (2026-11-20)

### Features

- Advanced filter popup on every card list ([#37](https://github.com/dgspai/biblioplex/pull/37),
  [`f3f35b8`](https://github.com/dgspai/biblioplex/commit/f3f35b82886ad4232ca2a1a8f55b15598f8b6894))


## v0.18.0 (2026-11-19)

### Features

- Mana-base targets on the land step, mobile fixes
  ([#36](https://github.com/dgspai/biblioplex/pull/36),
  [`171831c`](https://github.com/dgspai/biblioplex/commit/171831cf62808a63b30a0b38aa6347487bff590c))


## v0.17.1 (2026-11-18)

### Bug Fixes

- **classify**: Family lands and Thawing Glaciers are fetches
  ([#35](https://github.com/dgspai/biblioplex/pull/35),
  [`5eae340`](https://github.com/dgspai/biblioplex/commit/5eae340e3011b3e2794e791e2d35f3294968b7c1))


## v0.17.0 (2026-11-18)

### Features

- Fetch lands and swap on land recommendations ([#34](https://github.com/dgspai/biblioplex/pull/34),
  [`0142f1e`](https://github.com/dgspai/biblioplex/commit/0142f1e60ab5e0216713a07804cab15fe96aeab8))


## v0.16.0 (2026-11-18)

### Features

- Land profile — colours made, how it enters, utility
  ([#33](https://github.com/dgspai/biblioplex/pull/33),
  [`582f51e`](https://github.com/dgspai/biblioplex/commit/582f51ed4407429ea51d38dd12fe32d4f148b745))


## v0.15.0 (2026-11-18)

### Features

- **classify**: Round 2 rules: reminder text, removal and ramp families, pacify/steal
  ([#32](https://github.com/dgspai/biblioplex/pull/32),
  [`e6d7173`](https://github.com/dgspai/biblioplex/commit/e6d7173b197c9fab9bedb7b55f733dab1778ad1b))


## v0.14.0 (2026-11-18)

### Features

- **classify**: Learn from manual role overrides (protection, impulse engines, cascade)
  ([#31](https://github.com/dgspai/biblioplex/pull/31),
  [`baa1357`](https://github.com/dgspai/biblioplex/commit/baa1357391ce68c48a08e2a04cf306b5ea1b1997))


## v0.13.2 (2026-11-17)

### Bug Fixes

- **web**: Save edited decks as new versions; fix deck detail sideways scroll on phones
  ([#30](https://github.com/dgspai/biblioplex/pull/30),
  [`7662f78`](https://github.com/dgspai/biblioplex/commit/7662f78c0d85d494b2f1a42ef9536f474f3463f7))


## v0.13.1 (2026-11-16)

### Bug Fixes

- **web**: Show in-colours total on build Focus chips
  ([#29](https://github.com/dgspai/biblioplex/pull/29),
  [`7b202ce`](https://github.com/dgspai/biblioplex/commit/7b202ceb9166e5e903edc098e5ef630ca3bf66cd))


## v0.13.0 (2026-11-15)

### Features

- Show deck/owned/total tag counts on build Focus chips
  ([#28](https://github.com/dgspai/biblioplex/pull/28),
  [`e12a3a5`](https://github.com/dgspai/biblioplex/commit/e12a3a579c968935272fc8e5fafae3648c1854ca))


## v0.12.1 (2026-11-15)

### Bug Fixes

- **web**: Show fuzzy name suggestions in card inputs
  ([#27](https://github.com/dgspai/biblioplex/pull/27),
  [`4bd5c0b`](https://github.com/dgspai/biblioplex/commit/4bd5c0ba0c4fff5080726425896417f196bf78db))


## v0.12.0 (2026-11-15)

### Features

- **web**: Link card detail to its EDHREC page ([#26](https://github.com/dgspai/biblioplex/pull/26),
  [`3498375`](https://github.com/dgspai/biblioplex/commit/349837540549b2ebb2cc372f16f0b0ebd397ac5c))


## v0.11.1 (2026-11-15)

### Bug Fixes

- **web**: Hidden type chips no longer filter the land step
  ([#25](https://github.com/dgspai/biblioplex/pull/25),
  [`d24842e`](https://github.com/dgspai/biblioplex/commit/d24842ef571874998afc0d9e57c15d53872f0b8e))


## v0.11.0 (2026-11-15)

### Features

- **web**: Filter build recommendations by card type
  ([#24](https://github.com/dgspai/biblioplex/pull/24),
  [`d54bea2`](https://github.com/dgspai/biblioplex/commit/d54bea2098adda9c0b95994a6a51d54c62d3dde1))


## v0.10.1 (2026-11-14)

### Bug Fixes

- **web**: Sidebar sections reopen the segment last used in them
  ([#23](https://github.com/dgspai/biblioplex/pull/23),
  [`1604814`](https://github.com/dgspai/biblioplex/commit/160481443e7daf1c2a8c3934a488f876fbf977ab))


## v0.10.0 (2026-11-14)

### Features

- **web**: Add to the build or start a deck from any card detail
  ([#22](https://github.com/dgspai/biblioplex/pull/22),
  [`0b87dc1`](https://github.com/dgspai/biblioplex/commit/0b87dc107c6b3d80146b9a7a6861db0facd37507))


## v0.9.0 (2026-11-14)

### Features

- **classify**: Learn from hand-tagged roles, and show the auto verdict while editing
  ([#21](https://github.com/dgspai/biblioplex/pull/21),
  [`c3ee801`](https://github.com/dgspai/biblioplex/commit/c3ee8012e07e618f1db33ff47d655f9859635c54))


## v0.8.0 (2026-11-13)

### Features

- **build**: Tap a card's role tags to change its roles
  ([#20](https://github.com/dgspai/biblioplex/pull/20),
  [`5b03c6e`](https://github.com/dgspai/biblioplex/commit/5b03c6ebdc240996b0f0ae5747aa4ab80468a060))


## v0.7.0 (2026-11-13)

### Features

- **web**: Colour-coded role tags on inventory and build cards
  ([#19](https://github.com/dgspai/biblioplex/pull/19),
  [`8a89c92`](https://github.com/dgspai/biblioplex/commit/8a89c9265af3b4795eefee080c6b94e2d20d08c3))


## v0.6.2 (2026-11-13)

### Bug Fixes

- **build**: Stop phone layout stretching past the screen
  ([#18](https://github.com/dgspai/biblioplex/pull/18),
  [`292de41`](https://github.com/dgspai/biblioplex/commit/292de418752f99abfa0851c73158cc9b736b250a))


## v0.6.1 (2026-11-13)

### Bug Fixes

- **build**: One pile per row for stack view on phones
  ([#17](https://github.com/dgspai/biblioplex/pull/17),
  [`baa3840`](https://github.com/dgspai/biblioplex/commit/baa384029b8b361af6838e73db038a6442e5b05a))


## v0.6.0 (2026-11-13)

### Continuous Integration

- **release**: Read release secrets from a main-only environment
  ([#15](https://github.com/dgspai/biblioplex/pull/15),
  [`18d9254`](https://github.com/dgspai/biblioplex/commit/18d92549cabb577e4480c8b2a20f33f3c647eac8))

### Features

- **build**: Stack view and remembered search options
  ([#16](https://github.com/dgspai/biblioplex/pull/16),
  [`825122c`](https://github.com/dgspai/biblioplex/commit/825122c2787f54f351faf2072c5c3072b03a111c))


## v0.5.1 (2026-11-12)

### Bug Fixes

- **decks**: Bound near-combo suggestions by commander color identity
  ([#14](https://github.com/dgspai/biblioplex/pull/14),
  [`89a8852`](https://github.com/dgspai/biblioplex/commit/89a88526b3e02aec70b3259a27e701ce3996ee33))


## v0.5.0 (2026-11-12)

### Build System

- **deps**: Bump actions/create-github-app-token from 2 to 3
  ([#12](https://github.com/dgspai/biblioplex/pull/12),
  [`2f8a8f0`](https://github.com/dgspai/biblioplex/commit/2f8a8f0e1234e8686e75d672f4770f53887dbf21))

- **deps**: Bump docker/build-push-action from 6 to 7
  ([#11](https://github.com/dgspai/biblioplex/pull/11),
  [`6d23670`](https://github.com/dgspai/biblioplex/commit/6d236701a6b12b6af6b8cd9570cf7d322419419e))

- **deps**: Bump docker/login-action from 3 to 4 ([#9](https://github.com/dgspai/biblioplex/pull/9),
  [`5618d4a`](https://github.com/dgspai/biblioplex/commit/5618d4a737c5cacef554c5d08dde39e4e8bb3eec))

- **deps**: Bump docker/metadata-action from 5 to 6
  ([#8](https://github.com/dgspai/biblioplex/pull/8),
  [`bd6cb95`](https://github.com/dgspai/biblioplex/commit/bd6cb956ef224e3343909ed22b29d2c63ce4bf9e))

- **deps**: Bump docker/setup-buildx-action from 3 to 4
  ([#10](https://github.com/dgspai/biblioplex/pull/10),
  [`6950de3`](https://github.com/dgspai/biblioplex/commit/6950de3a9b7e481c418def42667ff711f8c4787a))

### Features

- **inventory**: Hover and detail show the exact printing owned
  ([#13](https://github.com/dgspai/biblioplex/pull/13),
  [`93f5ba2`](https://github.com/dgspai/biblioplex/commit/93f5ba2a7890947f66ac40c33f0e9c8d66ff70ce))


## v0.4.0 (2026-11-11)

### Documentation

- **readme**: Add install and how-to-use sections
  ([#5](https://github.com/dgspai/biblioplex/pull/5),
  [`5fd1327`](https://github.com/dgspai/biblioplex/commit/5fd1327533da529b7a478255b2841f1047218ed5))

- **readme**: Refresh screenshots for 0.3.0 and add phone layout shots
  ([#6](https://github.com/dgspai/biblioplex/pull/6),
  [`58b5735`](https://github.com/dgspai/biblioplex/commit/58b573547f19136e3dbdb8640b4c2e58981e4345))

### Features

- Card printings with per-printing owned counts ([#7](https://github.com/dgspai/biblioplex/pull/7),
  [`68a2c77`](https://github.com/dgspai/biblioplex/commit/68a2c7761cbac4d53d6f90e53adc31836b9b6e66))


## v0.3.0 (2026-11-11)

### Features

- **web**: Phone layout with bottom tab bar and list/detail navigation
  ([#4](https://github.com/dgspai/biblioplex/pull/4),
  [`74bdb14`](https://github.com/dgspai/biblioplex/commit/74bdb1449c83d1702b6126efd3366abf68850da0))


## v0.2.1 (2026-11-11)

### Bug Fixes

- Resolve CodeQL code scanning alerts ([#3](https://github.com/dgspai/biblioplex/pull/3),
  [`eb1d4ea`](https://github.com/dgspai/biblioplex/commit/eb1d4ea6157fd96213049839a92b4eaa1c3de0bb))

### Continuous Integration

- **release**: Push release commits with a GitHub App token
  ([#2](https://github.com/dgspai/biblioplex/pull/2),
  [`6973b92`](https://github.com/dgspai/biblioplex/commit/6973b92cb3af9912e3fe02741a97db17fb5ab544))


## v0.2.0 (2026-11-11)

### Features

- **release**: Automated semver releases and Docker Hub images
  ([#1](https://github.com/dgspai/biblioplex/pull/1),
  [`f6ba1b2`](https://github.com/dgspai/biblioplex/commit/f6ba1b275e6aa91ffe4f5ca8e42e88b64e12e9eb))


## v0.1.0 (2026-11-10)

First public release.

**First run**
- A fresh install downloads card data on first boot. An interrupted first ingest resumes on the next start.
- The UI shows refresh progress ("N of M steps"), re-runs your search when cards are ready, and says when data is still downloading.
- Commander Spellbook combos are enabled by default.
- The embedding model loads from the local cache; HuggingFace is only contacted when it isn't cached.

**Web UI**
- Design tokens, one field and button system, consistent page widths, dark-mode inputs.
- Empty and error states with a next step, SVG icons, and an About line with repo and bug-report links.
- Plain-language copy throughout (no tracker IDs or git jargon), plural and number formatting.
- Deep links keep `?q=` and `?tab=` for every tab; the combos deep link filters on load.
- Deck builder: resolves the commander when set, filters colourless commanders to colourless cards, and keeps the stored commander and sideboard when editing a saved deck.

**Correctness**
- Searches and card views are always fresh (no ETag/304), so collection, wishlist and label changes show up immediately.
- Request-validation errors use the Scryfall error envelope.
- MCP tools carry `readOnlyHint` / `destructiveHint` annotations.

**Security**
- Compose binds to `127.0.0.1` by default (`BIND_ADDR`).
- CORS is off by default, and cross-site POST/PUT/DELETE requests are rejected by an Origin check.
- `SECURITY.md` documents the threat model and a reverse-proxy recipe.

**Project**
- README rewritten for players, AI tinkerers and self-hosters; reference docs split into `docs/`.
- `CONTRIBUTING.md`, issue and PR templates, GitHub Actions CI, and a Markdown link checker in `make check`.

**Upgrading an existing install:** rebuild both images (`docker compose up -d --build`; nginx config changed). If your `.env` sets `CORS_ORIGINS=*`, clear it to enable the Origin check. No schema changes.
