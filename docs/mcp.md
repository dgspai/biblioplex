# MCP server

## Install on an AI agent (MCP)

Biblioplex exposes its HTTP API as Model Context Protocol tools at `/mcp` (streamable HTTP transport, via `fastapi-mcp`): every route except `POST /admin/refresh` and `GET /health/live`, which is 99 tools. **30 of them write data**, including `delete_deck`, `clear_inventory_collection` and `clear_wishlist_collection`, so an MCP client can change or wipe your collection and deck library. One command to wire it into Claude Code against a running stack:

```bash
claude mcp add --transport http biblioplex http://localhost:8000/mcp
```

Any other MCP-capable client (Claude Desktop, Cursor, Zed, Continue, custom SDK) adds the same URL as a streamable-HTTP server. For clients configured with JSON, the usual shape is below (an example: check your client's docs for the exact keys; drop `headers` if you have no token):

```json
{
  "mcpServers": {
    "biblioplex": {
      "type": "http",
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer <MCP_AUTH_TOKEN>" }
    }
  }
}
```

### Authentication

**Bearer auth.** Set `MCP_AUTH_TOKEN` on the server (generate with `openssl rand -hex 32`, add to your `.env` and `docker compose exec api env | grep MCP_AUTH_TOKEN` to verify it forwarded). Clients then pass the token on every request:

```bash
claude mcp add --transport http \
  --header "Authorization: Bearer $MCP_AUTH_TOKEN" \
  biblioplex http://localhost:8000/mcp
```

Empty `MCP_AUTH_TOKEN` (default) leaves `/mcp` open. Non-empty enforces `Authorization: Bearer <token>` on every `/mcp*` request via constant-time compare (`hmac.compare_digest` — timing-attack surface exists even on a shared secret); a missing or wrong token gets a Scryfall-shaped `401`. All non-`/mcp` paths are unaffected: the REST routes, including the mutating ones, stay unauthenticated on port 8000 and behind the web container's `/api/` proxy on 8080. Set a token whenever the API is reachable by anything other than you, and read [SECURITY.md](../SECURITY.md) before exposing it.

### How tools are derived

Tools are auto-derived from the OpenAPI schema — one tool per operationId, named after the route function (`search_cards`, `analyze_decklist`, `get_similar_cards`, …). `POST /admin/refresh` is deliberately excluded from the tool list; it re-downloads Scryfall's bulk data and stays human-triggered.

The tool contract (for contributors): every new endpoint's function name = its OpenAPI operationId = its MCP tool name; decorator `summary` + `description` populate the tool card; `Query`/`Path`/`Body(description=, examples=…)` populate the parameter hints an agent sees before calling.

## Tools

99 tools, one per route, named after the route function. **Writes data?** "yes" means the tool changes stored state; "no (read-only compute)" is a `POST` that only computes over the body you send.

By group:

- **Cards and search (21):** `search_cards`, `validate_search`, `autocomplete_cards`, `get_card_by_name`, `get_card_by_id`, `random_card`, `lookup_collection`, `get_similar_cards`, `get_substitutes`, `get_card_tags`, `get_card_explain`, `get_card_related`, `get_card_printings`, `get_card_combos`, `tag_counts`, `resolve_pt`, `list_tags`, `list_keywords`, `list_sets`, `list_types`, `identity_tag_counts`
- **Labels (2, write):** `set_card_labels`, `clear_card_labels`
- **Combos and commanders (5):** `search_combos`, `get_combo`, `suggest_commanders`, `commander_partners`, `commander_themes`
- **Stateless decklist analysis (18):** `analyze_decklist`, `suggest_decklist`, `decklist_bracket`, `decklist_combos`, `decklist_cuts`, `decklist_recommendations`, `decklist_near_combos`, `decklist_manabase`, `decklist_legality`, `decklist_upgrade`, `decklist_mulligan`, `goldfish_decklist`, `price_decklist`, `synergy_decklist`, `sideboard_suggest_decklist`, `compare_decklists`, `diff_decklists`, `export_decklist`
- **Deck library (20):** `create_deck`, `upload_deck`, `list_decks`, `get_deck`, `update_deck`, `delete_deck`, `evaluate_stored_deck`, `get_deck_shared_cards`, `list_deck_cards`, `get_deck_completion_plan`, `list_deck_folders`, `rename_deck_folder`, `add_deck_version`, `list_deck_versions`, `get_deck_version`, `download_deck_version`, `restore_deck_version`, `list_deck_branches`, `fork_deck`, `set_deck_head`
- **Collection (17):** `sync_deckbox_inventory`, `upload_deckbox_inventory`, `list_inventory_cards`, `get_inventory_summary_stats`, `list_owned_oracle_ids`, `upsert_inventory_card`, `clear_inventory_collection`, `sync_wishlist_csv`, `upload_wishlist_csv`, `list_wishlist_cards`, `get_wishlist_summary_stats`, `list_wanted_oracle_ids`, `upsert_wishlist_card`, `clear_wishlist_collection`, `list_favorite_oracle_ids`, `add_favorite_card`, `remove_favorite_card`
- **Import history (3):** `list_uploads_history`, `download_upload`, `delete_upload_row`
- **Hub (12):** `get_hub`, `list_hub_candidates`, `set_hub_colours`, `get_hub_draft`, `set_hub_draft`, `discard_hub_draft`, `tick_hub_draft`, `complete_hub_draft`, `undo_hub_done`, `set_hub_printing`, `get_hub_switch`, `switch_hub_decks`
- **Health (1):** `health`

Full list, in `tools/list` order:

| # | Tool | HTTP | Writes data? | Description |
|---|---|---|---|---|
| 1 | `health` | GET `/health` | no | Liveness + readiness probe |
| 2 | `search_cards` | GET `/cards/search` | no | DSL search over the card corpus |
| 3 | `autocomplete_cards` | GET `/cards/autocomplete` | no | Prefix + trigram name autocomplete |
| 4 | `get_card_by_name` | GET `/cards/named` | no | Single-card lookup by name (exact or fuzzy) |
| 5 | `get_similar_cards` | GET `/cards/{card_id}/similar` | no | Top-K nearest cards by embedding cosine distance |
| 6 | `get_substitutes` | GET `/cards/{card_id}/substitutes` | no | Slot-constrained top-K similar cards |
| 7 | `get_card_tags` | GET `/cards/{card_id}/tags` | no | Oracle tags (Scryfall Tagger) for a card |
| 8 | `get_card_combos` | GET `/cards/{card_id}/combos` | no | Commander Spellbook combos containing this card |
| 9 | `get_card_explain` | GET `/cards/{card_id}/explain` | no | Predicted-label explainability |
| 10 | `get_card_printings` | GET `/cards/{card_id}/printings` | no | Every printing of a card, with owned counts |
| 11 | `get_card_related` | GET `/cards/{card_id}/related` | no | Related cards (tokens, meld halves, combo pieces) |
| 12 | `random_card` | GET `/cards/random` | no | Random card (optionally satisfying a DSL filter) |
| 13 | `identity_tag_counts` | GET `/cards/identity-tag-counts` | no | Per-tag owned and total card counts within a colour identity |
| 14 | `get_card_by_id` | GET `/cards/{card_id}` | no | Single card lookup by Scryfall UUID |
| 15 | `set_card_labels` | PUT `/cards/{card_id}/labels` | **yes** | Pin a manual slot-label override for one card |
| 16 | `clear_card_labels` | DELETE `/cards/{card_id}/labels` | **yes** | Clear a card's manual override, reverting to the rules verdict |
| 17 | `lookup_collection` | POST `/cards/collection` | no (read-only compute) | Bulk card lookup by id / oracle_id / name |
| 18 | `tag_counts` | POST `/cards/tag-counts` | no (read-only compute) | Per-tag card counts across a set of cards |
| 19 | `resolve_pt` | POST `/cards/resolve-pt` | no (read-only compute) | Resolve Portuguese card names to oracle ids |
| 20 | `validate_search` | POST `/cards/search/validate` | no (read-only compute) | DSL preflight — parse `q`, report ok/error + did_you_mean |
| 21 | `search_combos` | GET `/combos/search` | no | Search Commander Spellbook combos |
| 22 | `get_combo` | GET `/combos/{combo_id}` | no | Single Commander Spellbook combo |
| 23 | `suggest_commanders` | GET `/commanders/suggest` | no | Suggest commanders by oracle tags + color identity |
| 24 | `commander_partners` | GET `/commanders/partners` | no | Cards that can pair with a commander (Partner, Background, Doctor's companion) |
| 25 | `commander_themes` | GET `/commanders/themes` | no | Deck themes a commander suggests, ready for `focus` |
| 26 | `list_tags` | GET `/tags` | no | List oracle-tag slugs with hit counts |
| 27 | `list_keywords` | GET `/keywords` | no | List Scryfall keyword strings with hit counts |
| 28 | `list_sets` | GET `/sets` | no | List Scryfall set codes with release dates and hit counts |
| 29 | `list_types` | GET `/types` | no | List type-line words with hit counts |
| 30 | `analyze_decklist` | POST `/decks/analyze` | no (read-only compute) | Analyze a decklist against the template slot targets |
| 31 | `compare_decklists` | POST `/decks/compare` | no (read-only compute) | Compare two decklists — added, removed, changed, and slot deltas |
| 32 | `diff_decklists` | POST `/decks/diff` | no (read-only compute) | Line-level diff between two decklists |
| 33 | `export_decklist` | POST `/decks/export` | no (read-only compute) | Format a decklist in Arena / MTGO / plain-text style |
| 34 | `price_decklist` | POST `/decks/price` | no (read-only compute) | Sum a decklist's cheapest-printing USD prices with breakdowns |
| 35 | `suggest_decklist` | POST `/decks/suggest` | no (read-only compute) | Suggest fills for underfilled slot targets |
| 36 | `sideboard_suggest_decklist` | POST `/decks/sideboard-suggest` | no (read-only compute) | Suggest sideboard cards for common meta-hate slots |
| 37 | `decklist_combos` | POST `/decks/combos` | no (read-only compute) | Commander Spellbook combos present in a decklist |
| 38 | `decklist_cuts` | POST `/decks/cuts` | no (read-only compute) | Cut suggestions for a deck over 100 |
| 39 | `decklist_recommendations` | POST `/decks/recommendations` | no (read-only compute) | Cards that fit the deck, scored 0-100, in sections; favorites first |
| 40 | `decklist_near_combos` | POST `/decks/near-combos` | no (read-only compute) | Combos the deck is N cards away from completing |
| 41 | `synergy_decklist` | POST `/decks/synergy` | no (read-only compute) | Pairwise card co-occurrence signal (shared tags + combos) |
| 42 | `decklist_mulligan` | POST `/decks/mulligan` | no (read-only compute) | Sample opening hands and report keep-rate heuristics |
| 43 | `goldfish_decklist` | POST `/decks/goldfish` | no (read-only compute) | Deterministic goldfish (solitaire) sim over N turns |
| 44 | `decklist_bracket` | POST `/decks/bracket` | no (read-only compute) | Estimate the WOTC Commander bracket 1–5 for a decklist |
| 45 | `decklist_upgrade` | POST `/decks/upgrade` | no (read-only compute) | Propose per-card swap upgrades ranked by EDHrec-rank delta |
| 46 | `decklist_manabase` | POST `/decks/manabase` | no (read-only compute) | Recommend a mana base for a commander |
| 47 | `decklist_legality` | POST `/decks/legality` | no (read-only compute) | Check a decklist against a format's legality + build rules |
| 48 | `create_deck` | POST `/decks` | **yes** | Store a new deck from pasted text |
| 49 | `list_decks` | GET `/decks` | no | List stored decks |
| 50 | `upload_deck` | POST `/decks/upload` | **yes** | Store a new deck from an uploaded export file |
| 51 | `get_deck_completion_plan` | GET `/decks/completion-plan` | no | What to buy next to finish whole decks |
| 52 | `list_deck_folders` | GET `/decks/folders` | no | List deck folders with their counts |
| 53 | `rename_deck_folder` | POST `/decks/folders/rename` | **yes** | Rename or move a folder subtree |
| 54 | `get_deck` | GET `/decks/{deck_id}` | no | Fetch one stored deck with its current decklist |
| 55 | `update_deck` | PATCH `/decks/{deck_id}` | **yes** | Update a stored deck's metadata and/or decklist |
| 56 | `delete_deck` | DELETE `/decks/{deck_id}` | **yes** | Delete a stored deck and its whole history |
| 57 | `evaluate_stored_deck` | GET `/decks/{deck_id}/evaluate` | no | Evaluate a stored deck against the EDH template |
| 58 | `get_deck_shared_cards` | GET `/decks/{deck_id}/shared-cards` | no | A deck's cards that other decks need too |
| 59 | `add_deck_version` | POST `/decks/{deck_id}/versions` | **yes** | Import a new version onto an existing deck |
| 60 | `list_deck_versions` | GET `/decks/{deck_id}/versions` | no | List a deck's version history |
| 61 | `list_deck_cards` | GET `/decks/{deck_id}/cards` | no | List a deck's cards as table rows with ownership |
| 62 | `list_deck_branches` | GET `/decks/{deck_id}/branches` | no | Compare every synced branch's head against the deck's HEAD |
| 63 | `get_deck_version` | GET `/decks/{deck_id}/versions/{version}` | no | Fetch one past version's decklist |
| 64 | `download_deck_version` | GET `/decks/{deck_id}/versions/{version}/download` | no | Download a past version as a file |
| 65 | `restore_deck_version` | POST `/decks/{deck_id}/versions/{version}/restore` | **yes** | Restore a past version |
| 66 | `fork_deck` | POST `/decks/{deck_id}/fork` | **yes** | Fork a deck into a new, independent deck |
| 67 | `set_deck_head` | POST `/decks/{deck_id}/head` | **yes** | Promote a version to head, or clear the pin |
| 68 | `sync_deckbox_inventory` | POST `/inventory/sync/deckbox` | **yes** | Sync collection inventory from Deckbox URL or CSV text |
| 69 | `upload_deckbox_inventory` | POST `/inventory/sync/upload` | **yes** | Sync collection inventory from an uploaded Deckbox CSV file |
| 70 | `list_inventory_cards` | GET `/inventory` | no | List owned inventory cards with pagination and search |
| 71 | `clear_inventory_collection` | DELETE `/inventory` | **yes** | Clear entire inventory collection |
| 72 | `get_inventory_summary_stats` | GET `/inventory/summary` | no | Get summary metrics of current inventory |
| 73 | `list_owned_oracle_ids` | GET `/inventory/oracle-ids` | no | Flat list of every owned oracle id |
| 74 | `upsert_inventory_card` | POST `/inventory/cards` | **yes** | Set the owned quantity of a single card |
| 75 | `sync_wishlist_csv` | POST `/wishlist/sync` | **yes** | Sync the wishlist from Deckbox CSV text |
| 76 | `upload_wishlist_csv` | POST `/wishlist/sync/upload` | **yes** | Sync the wishlist from an uploaded Deckbox CSV file |
| 77 | `list_wishlist_cards` | GET `/wishlist` | no | List wanted cards with pagination and search |
| 78 | `clear_wishlist_collection` | DELETE `/wishlist` | **yes** | Clear the entire wishlist |
| 79 | `get_wishlist_summary_stats` | GET `/wishlist/summary` | no | Get summary metrics of the wishlist |
| 80 | `list_wanted_oracle_ids` | GET `/wishlist/oracle-ids` | no | Flat list of every wanted oracle id |
| 81 | `upsert_wishlist_card` | POST `/wishlist/cards` | **yes** | Set the wanted quantity of a single card |
| 82 | `list_favorite_oracle_ids` | GET `/favorites/oracle-ids` | no | Flat list of every favorite oracle id |
| 83 | `add_favorite_card` | PUT `/favorites/{oracle_id}` | **yes** | Mark a card as a favorite |
| 84 | `remove_favorite_card` | DELETE `/favorites/{oracle_id}` | **yes** | Unmark a favorite card |
| 85 | `list_uploads_history` | GET `/uploads` | no | List previously imported CSV files |
| 86 | `download_upload` | GET `/uploads/{upload_id}/download` | no | Download a previously imported CSV verbatim |
| 87 | `delete_upload_row` | DELETE `/uploads/{upload_id}` | **yes** | Delete one stored import |
| 88 | `get_hub` | GET `/hub` | no | The pool, its decks, marks and cards |
| 89 | `list_hub_candidates` | GET `/hub/candidates` | no | Decks to add, with what the pool has of each |
| 90 | `set_hub_colours` | PUT `/hub/colours` | **yes** | Set the pen colours, by default or for the pool |
| 91 | `get_hub_draft` | GET `/hub/draft` | no | The draft and its to-do list |
| 92 | `set_hub_draft` | PUT `/hub/draft` | **yes** | Replace the draft |
| 93 | `discard_hub_draft` | DELETE `/hub/draft` | **yes** | Discard the draft |
| 94 | `tick_hub_draft` | PATCH `/hub/draft/ticks` | **yes** | Tick or untick to-do items |
| 95 | `complete_hub_draft` | POST `/hub/draft/done` | **yes** | Save the ticked cards as the pool's new version |
| 96 | `undo_hub_done` | POST `/hub/undo` | **yes** | Take back the last Done |
| 97 | `set_hub_printing` | PATCH `/hub/cards/{oracle_id}` | **yes** | Choose which owned printing a copy is |
| 98 | `get_hub_switch` | GET `/hub/switch` | no | What to move to switch ready decks |
| 99 | `switch_hub_decks` | POST `/hub/switch` | **yes** | Record a finished switch |

## Example prompts

These work against a stack with a collection and a few decks imported. The tool chain in each is what an agent typically calls; every step was checked over REST.

1. **"Which Commander-legal red-green ramp creatures do I already own, and which is most played?"**
   `search_cards(q="in:inventory pred:ramp t:creature id<=rg", order="edhrec")`, then `get_card_by_id` for details. Combines your collection (`in:inventory`) with the role classifier (`pred:`).
2. **"Evaluate my <deck name> deck. What's its bracket, which combos are in it, which am I one card away from, and what should I add for card advantage?"**
   `list_decks` → `evaluate_stored_deck` → `get_deck` → `decklist_bracket` → `decklist_combos` → `decklist_near_combos(missing=1)` → `suggest_decklist` or `search_cards(q="pred:card_advantage ...")`.
3. **"I have $50. Which of my decks can I finish first, and what exactly do I need to buy? Skip cards already on my wishlist."**
   `get_deck_completion_plan(budget=50)` → `list_wanted_oracle_ids` → `lookup_collection` for card details and prices.
4. **"I'm building around Tymna the Weaver. Which partners can she have, and which do I already own?"**
   `commander_partners(name="Tymna the Weaver", fields="name,oracle_id")` → `list_owned_oracle_ids`, intersect on `oracle_id`. Then `decklist_legality` with both under a `Commander` heading checks the pair and the 98 other cards.

## Agent-facing notes

- **No auth on the REST API, no rate limiting.** By design; `/mcp` has optional bearer auth (above). Deploy behind whatever your environment uses; see [SECURITY.md](../SECURITY.md).
- **CORS closed by default** (`CORS_ORIGINS` empty). Cross-site browser writes are rejected; see [SECURITY.md](../SECURITY.md).
- **Statement timeout** on the read pool (`READ_STATEMENT_TIMEOUT_MS`, default 5000). Bounds runaway `ILIKE`/regex queries. The refresh worker uses a separate pool with no timeout.
- **Tool list size.** `tools/list` is about 92 KB, roughly 23k tokens of client context. Biblioplex has no setting to expose a subset of tools.
- **Write-tool flags.** If your client supports tool annotations, write tools are flagged.
- **Error envelope** is Scryfall-shaped for every error, including request-validation failures: `{"object":"error","status":<int>,"code":"<slug>","details":"<msg>"}`. Codes in use: `not_found`, `bad_request`, `unsupported_format`, `unsupported_operator`, `invalid_projection`.
- **Projection** uses comma-separated dotted paths; depth cap 6; missing paths resolve to `null` to keep the response shape stable across cards.
- **Response compression**: `GZipMiddleware(minimum_size=1000)` compresses responses ≥1 KB. Single-card GETs stay uncompressed; large search / analyze responses shrink dramatically. `nginx.conf` has no gzip directive, so in-app compression is not redundant.
- **HTTP caching.** `/cards/search` and `/cards/:id` send no `ETag` and never return `304`; every response is fresh (`Cache-Control: no-cache`), so collection, wishlist and label changes show up in the next search. Only the catalog endpoints (`/tags`, `/keywords`, `/sets`) send a weak `ETag` keyed on the last completed refresh and answer `If-None-Match` with a bodyless `304`.
