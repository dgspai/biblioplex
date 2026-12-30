// ======================= Build wizard ===================================
//
// A guided, human-driven walk of docs/edh-guide.md's 7-step framework over
// a mutable decklist held in localStorage. Every step calls an EXISTING
// endpoint — no new server surface. Both entry paths (start empty / paste a
// list) feed one deck state. Step 7 reuses the evaluate_deck grading via
// POST-shaped analyze; the tips engine itself lives server-side.

const BUILD_KEY = "bx.build.v1";
const BUILD_STEPS = [
  "Commander", "Card advantage", "Ramp", "Interaction", "Lands", "Recommendations", "Cut", "Review",
];
// The final step doubles as the turn-7 goldfish test and the read-only review.
const _REVIEW_STEP = BUILD_STEPS.length;
const _BRACKETS = ["Exhibition", "Core", "Upgraded", "Optimized", "cEDH"];
const BUILD_STEP_SLOTS = { 2: ["card_advantage"], 3: ["ramp"], 4: ["targeted_disrupt", "mass_disrupt"] };
// Search projection for wizard card rows — base cols plus usd price so
// rows can show cmc + $ (suggest/manabase already return full cards).
const _BUILD_LIST_PROJ = LIST_PROJECTION_BASE
  + ",layout,price_usd,oracle_text,land_profile,produced_mana,image_uris.normal,card_faces.0.image_uris.normal,card_faces.1.image_uris.normal";

function _isLandType(typeLine) {
  return /\bland\b/i.test(typeLine || "");
}
// The deck's themes (oracle tags) live in _build.themes: they lift matching cards in
// Top score and Cut on every step. Tapping one also filters the current step: the
// sets below, cleared on step change. A second tap excludes.
let _buildOtagSel = new Set();
// Card types picked in the Type chip row; OR-ed, then ANDed with the themes.
let _buildTypeSel = new Set();
// Roles picked on a step that covers two.
const _buildRoleSel = new Set();
const _buildRoleNot = new Set();
let _buildOtagNot = new Set();
let _buildTypeNot = new Set();
const _BUILD_TYPES = ["creature", "instant", "sorcery", "artifact", "enchantment", "planeswalker", "battle", "land"];
// Themes that are not oracle tags; the server's `theme:` search knows both.
const _PLAIN_THEMES = ["creature abilities", "draw on any turn", ..._BUILD_TYPES];
let _buildThemeCards = {};  // {theme: names of the deck cards carrying it}, from /decks/cuts
let _buildIdeas = { for: null, themes: [] };  // GET /commanders/themes for the current commanders
let _buildBracket = null;  // POST /decks/bracket payload: WOTC 1-5 estimate + its signals
let _buildActiveSlot = null;  // review step: slot whose cards are lit in the decklist
// nameLower -> {type_line, cmc, mana_cost, id}; feeds the decklist sidebar.
const _cardMetaCache = {};

let _build = _loadBuild();
let _buildAnalysis = null;
let _buildCmdCard = null;     // resolved commander card (id + color_identity)
let _buildPartnerCard = null; // resolved second commander (partner/background/companion)
let _buildPartnerPool = { for: null, names: [] };  // legal second commanders for _build.commander
let _buildAnalyzeTimer = null;

function _loadBuild() {
  try {
    const s = JSON.parse(localStorage.getItem(BUILD_KEY));
    if (s && typeof s === "object" && s.deck) {
      // v2 folded "Keyword analysis" (old step 2) into Commander.
      if (s.v !== 2) { s.step = Math.max(1, (s.step || 1) - 1); s.v = 2; }
      _pullCommanderFromDeck(s);
      return s;
    }
  } catch (_e) { /* ignore */ }
  return { v: 2, step: 1, commander: "", partner: "", deck: {} };
}
// The commander is its own slot, so a list that also names it in the 99
// must lose one copy, or it counts twice and the extra can't be removed.
function _pullCommanderFromDeck(b = _build) {
  for (const cmd of [b.commander, b.partner].filter(Boolean).map((n) => n.toLowerCase())) {
    const key = Object.keys(b.deck).find((n) => n.toLowerCase() === cmd);
    if (!key) continue;
    b.deck[key] -= 1;
    if (b.deck[key] <= 0) delete b.deck[key];
  }
}
function _buildCmdNames() {
  return [_build.commander, _build.partner].filter(Boolean);
}
// Union of both commanders' identities, WUBRG order; null until resolved.
function _buildCI() {
  if (!_buildCmdCard) return null;
  const have = new Set([_buildCmdCard, _buildPartnerCard].flatMap((c) => (c && c.color_identity) || []));
  return [..."WUBRG"].filter((c) => have.has(c));
}
function _saveBuild() {
  try { localStorage.setItem(BUILD_KEY, JSON.stringify(_build)); } catch (_e) { /* ignore */ }
}

// Search-panel options, keyed by control id; remembered across sessions.
const BUILD_PREFS_KEY = "bx.build.prefs.v1";
const _BUILD_PREF_DEFAULTS = { bsLegal: true, bsSlot: true, bsHide: true, bsOwned: false, bsWish: false, bsFav: false, bsHub: false, bsSort: "top", dlView: "list", dlSort: "cmc", cutSort: "score", recView: "list" };
function _loadBuildPrefs() {
  try {
    const s = JSON.parse(localStorage.getItem(BUILD_PREFS_KEY)) || {};
    // Every save used to store the old EDHREC default, chosen or not.
    if (!s.v && s.bsSort === "edhrec") delete s.bsSort;
    return { ..._BUILD_PREF_DEFAULTS, ...s, bsSlot: true, v: 1 };
  } catch (_e) { return { ..._BUILD_PREF_DEFAULTS }; }
}
const _buildPrefs = _loadBuildPrefs();
function _saveBuildPrefs() {
  try { localStorage.setItem(BUILD_PREFS_KEY, JSON.stringify(_buildPrefs)); } catch (_e) { /* ignore */ }
}
function _buildDecklist() {
  const lines = [];
  if (_build.commander) lines.push("Commander", ..._buildCmdNames().map((n) => "1 " + n), "");
  lines.push("Deck");
  for (const name of Object.keys(_build.deck)) lines.push(_build.deck[name] + " " + name);
  // Sideboard from a loaded saved deck rides along untouched (not editable here).
  const side = _build.sideboard || {};
  if (Object.keys(side).length) {
    lines.push("", "Sideboard");
    for (const name of Object.keys(side)) lines.push(side[name] + " " + name);
  }
  return lines.join("\n");
}
// What a save sends, new deck or new version.
// What a save would store, to tell whether there is anything to lose.
function _buildAsSaved() {
  const list = (cards) => Object.entries(cards || {}).filter(([, qty]) => qty).sort();
  return JSON.stringify([_buildCmdNames(), list(_build.deck), list(_build.sideboard), _themes(), _build.bracket || null]);
}
function _buildDeckBody(name) {
  return {
    name, decklist: _buildDecklist(), commander: _buildCmdNames().join(" // ") || null,
    themes: _themes(), target_bracket: _build.bracket || null, message: "build",
  };
}
function _buildCount() {
  let n = _buildCmdNames().length;
  for (const name of Object.keys(_build.deck)) n += _build.deck[name];
  return n;
}
// Basic lands take any number of copies; everything else is singleton.
function _buildMaxed(name) {
  if (_BASIC_NAMES.has(name)) return false;
  return _buildCmdNames().includes(name) || Object.prototype.hasOwnProperty.call(_build.deck, name);
}
// Rules a card would break in this deck, as "<name> is …" phrases.
function _addProblems(name) {
  const meta = _cardMetaCache[name.toLowerCase()] || {};
  const out = [];
  if (_buildMaxed(name)) out.push("already in the deck");
  const ci = _build.commander && _buildCI();
  if (ci && (meta.color_identity || []).some((c) => !ci.includes(c))) out.push("outside the commander's colours");
  const legal = meta.legalities && meta.legalities.commander;
  if (legal === "banned") out.push("banned in Commander");
  else if (legal && legal !== "legal") out.push("not legal in Commander");
  return out;
}
// The one way into the deck: breaking a rule asks first (any-number cards
// like Relentless Rats are unknown client-side, so it never hard-blocks).
async function _buildAdd(name) {
  if (!name || _buildCmdNames().includes(name)) return false;
  await _ensureCardMeta([name]);
  const problems = _addProblems(name);
  if (problems.length && !confirm(`${name} is ${problems.join(" and ")}. Add anyway?`)) return false;
  _build.deck[name] = (_build.deck[name] || 0) + 1;
  _saveBuild();
  _scheduleBuildAnalyze();
  return true;
}
function _resetFocus() {
  _buildOtagSel = new Set(); _buildTypeSel = new Set(); _buildOtagNot = new Set(); _buildTypeNot = new Set();
  _build.themes = [];
}
function _clearFocusSel() {
  for (const s of [_buildOtagSel, _buildTypeSel, _buildRoleSel, _buildOtagNot, _buildTypeNot, _buildRoleNot]) s.clear();
}
// Off → include → exclude → off; returns the chip class for the new state.
function _cycleSel(inc, exc, k) {
  if (inc.has(k)) { inc.delete(k); exc.add(k); } else if (!exc.delete(k)) inc.add(k);
  return _selClass(inc, exc, k);
}
const _selClass = (inc, exc, k) => inc.has(k) ? " selected" : exc.has(k) ? " not" : "";
// In _fChips' form: excluded values carry a leading "-".
const _themes = () => _build.themes || [];
// Does a deck card pass the theme chips tapped on this step?
function _themeMatch(name) {
  const has = (t) => (_buildThemeCards[t] || []).includes(name);
  return (!_buildOtagSel.size || [..._buildOtagSel].some(has)) && ![..._buildOtagNot].some(has);
}
const _buildSel = (inc, exc) => [...inc, ...[...exc].map((k) => `-${k}`)];

function _resetBuild() {
  _build = { v: 2, step: 1, commander: "", partner: "", deck: {}, sideboard: {} };
  _buildAnalysis = null; _buildCmdCard = null; _buildPartnerCard = null;
  _resetFocus();
  _buildDriftDeck = null;
}

// Drafts live per device, so the saved deck may have moved on elsewhere:
// a linked draft behind its deck's head, or an unlinked one that a saved
// deck with the same commander already covers.
let _buildDriftDeck = null;
// The saved deck is gone: the draft lives on as an unsaved one.
function _unlinkBuild() {
  delete _build.sourceId; delete _build.sourceName; delete _build.sourceVersion; delete _build.savedAs;
  _saveBuild();
}
async function _buildDrift() {
  if (_build.sourceId) {
    let gone = false;
    const d = await api(`/decks/${encodeURIComponent(_build.sourceId)}`).catch((e) => { gone = e.status === 404; return null; });
    if (gone) { _unlinkBuild(); return null; }
    if (d && _build.sourceVersion === undefined) {  // linked before versions were tracked
      _build.sourceVersion = d.version; _saveBuild(); return null;
    }
    return d && d.version !== _build.sourceVersion ? d : null;
  }
  // Partners are saved in either order.
  const pair = (names) => names.toLowerCase().split(" // ").sort().join(" // ");
  const cmd = pair(_buildCmdNames().join(" // "));
  if (!cmd) return null;
  const res = await api("/decks?limit=200").catch(() => null);
  const decks = ((res && res.data) || []).filter((d) => pair(d.commander || "") === cmd);
  if (!decks.length || decks.some((d) => d.id === _build.driftSeen)) return null;
  return { ...decks[0], more: decks.length - 1 };
}
function _buildDriftHtml() {
  const d = _buildDriftDeck;
  if (!d) return "";
  const what = _build.sourceId
    ? `<strong>${escapeHtml(d.name)}</strong> has a newer version (v${d.version}).`
    : `Saved deck <strong>${escapeHtml(d.name)}</strong> (v${d.version}) ${d.more ? `and ${d.more} more have` : "has"} this commander.`;
  return `<span>${what}</span>
    <button type="button" class="btn btn--primary btn--sm" data-build-drift="load">Load it</button>
    <button type="button" class="btn btn--ghost btn--sm" data-build-drift="keep">${_build.sourceId ? "Keep mine" : "Dismiss"}</button>`;
}
async function _checkBuildDrift() {
  _showDrift(await _buildDrift());
}
function _showDrift(deck) {
  _buildDriftDeck = deck;
  const el = $("#buildDrift");
  if (el) { el.innerHTML = _buildDriftHtml(); el.hidden = !_buildDriftDeck; }
}

// Card-detail shortcuts (any tab): add to the in-progress build, or start
// a new build led by this card.
function buildDetailActions(card) {
  if (!card || !card.name) return "";
  const n = escapeHtml(card.name);
  const start = card.is_commander
    ? `<button type="button" data-build-start="${n}">start deck</button>`
    : "";
  if (_buildCmdNames().includes(card.name)) return `<button type="button" disabled>✓ commander</button>${start}`;
  if (_buildMaxed(card.name)) return `<button type="button" data-build-detail-remove="${n}">− build</button>${start}`;
  const ci = _buildCI();
  const add = window.bibliohelpers.inIdentity(card.color_identity, ci)
    ? `<button type="button" data-build-detail-add="${n}">+ build</button>`
    : `<button type="button" disabled title="Outside ${escapeHtml(_buildCmdNames().join(" + "))}'s colours">+ build</button>`;
  return add + start;
}
function _startBuildFrom(name) {
  const n = _buildCount();
  if (n && !window.confirm(`Discard this build (${n} cards) and start a new deck with ${name}?`)) return;
  _resetBuild();
  _build.commander = name;  // _buildCmdCard resolves lazily, as for "use"
  _saveBuild(); _scheduleBuildAnalyze();
  _setTab("build");
}
document.addEventListener("click", async (e) => {
  const add = e.target.closest("[data-build-detail-add]");
  if (add) {
    if (!(await _buildAdd(add.dataset.buildDetailAdd))) return;
    const nm = add.dataset.buildDetailAdd;
    if (_buildMaxed(nm)) add.outerHTML = `<button type="button" data-build-detail-remove="${escapeHtml(nm)}">− build</button>`;
    _syncAddBtns(nm);
    return;
  }
  const rm = e.target.closest("[data-build-detail-remove]");
  if (rm) {
    const nm = rm.dataset.buildDetailRemove;
    _buildRemove(nm);
    rm.outerHTML = `<button type="button" data-build-detail-add="${escapeHtml(nm)}">+ build</button>`;
    _syncAddBtns(nm);
    return;
  }
  const start = e.target.closest("[data-build-start]");
  if (start) _startBuildFrom(start.dataset.buildStart);
});

function _buildRemove(name) {
  delete _build.deck[name];
  _saveBuild();
  _scheduleBuildAnalyze();
}
function _buildRemoveOne(name) {
  if (!_build.deck[name]) return;
  _build.deck[name] -= 1;
  if (_build.deck[name] <= 0) delete _build.deck[name];
  _saveBuild();
  _scheduleBuildAnalyze();
}

// Basic-land handling for step 6. `_pipBasicAllocation(n)` splits n basic
// slots across the deck's colored-pip distribution (from analyze `pips`),
// largest-remainder rounded so the parts sum to exactly n; falls back to
// the commander's color identity, then to Wastes for a colorless deck.
const _BASIC_FOR = { W: "Plains", U: "Island", B: "Swamp", R: "Mountain", G: "Forest", C: "Wastes" };
const _COLOR_OF_BASIC = Object.fromEntries(
  Object.entries(_BASIC_FOR).flatMap(([c, n]) => [[n, c], ["Snow-Covered " + n, c]]));
const _BASIC_NAMES = new Set(Object.keys(_COLOR_OF_BASIC));

function _pipBasicAllocation(n) {
  if (n <= 0) return {};
  const pips = (_buildAnalysis && _buildAnalysis.pips) || {};
  // Any land that makes colourless pays {C}, so only a colourless deck asks for Wastes.
  let weights = [..."WUBRG"].map((c) => [c, pips[c] || 0]).filter(([, v]) => v > 0);
  let total = weights.reduce((s, [, v]) => s + v, 0);
  if (total === 0) {
    // No colored pips yet — split evenly over the commander's identity.
    const ci = _buildCI() || [];
    weights = (ci.length ? ci : ["C"]).map((c) => [c, 1]);
    total = weights.length;
  }
  const raw = weights.map(([c, v]) => [c, (n * v) / total]);
  const alloc = raw.map(([c, x]) => [c, Math.floor(x)]);
  let used = alloc.reduce((s, [, x]) => s + x, 0);
  // Hand out the remaining slots by largest fractional remainder.
  const order = raw
    .map(([, x], i) => [i, x - Math.floor(x)])
    .sort((a, b) => b[1] - a[1]);
  let k = 0;
  while (used < n) { alloc[order[k % order.length][0]][1] += 1; used += 1; k += 1; }
  const out = {};
  for (const [c, x] of alloc) if (x > 0) out[_BASIC_FOR[c]] = x;
  return out;
}

// Which basic to cut when swapping a nonbasic in. Two considerations:
//   1. Colours the incoming land provides (`produces`, WUBRG letters) — a
//      dual/tri replaces a source of a colour it actually taps for, so
//      only basics of those colours are candidates. A land that provides
//      none of the deck's basic colours (colourless, or a fetch with no
//      produced_mana) leaves every basic a candidate.
//   2. Among the candidates, the one most OVER its pip-proportional target
//      for the reduced basic count, so the basics stay in the deck's
//      colored-pip proportion rather than just shaving the biggest pile.
// Null when no basics are left.
function _pickBasicToRemove(produces) {
  const basics = Object.keys(_build.deck).filter((n) => _BASIC_NAMES.has(n));
  if (!basics.length) return null;
  const totalBasics = basics.reduce((s, n) => s + _build.deck[n], 0);
  const target = _pipBasicAllocation(Math.max(0, totalBasics - 1));
  let pool = basics;
  if (produces) {
    const covered = new Set(produces.split(""));
    const restricted = basics.filter((n) => covered.has(_COLOR_OF_BASIC[n]));
    if (restricted.length) pool = restricted;
  }
  let victim = null;
  let worst = -Infinity;
  for (const n of pool) {
    const over = _build.deck[n] - (target[n] || 0);
    if (over > worst) { worst = over; victim = n; }
  }
  return victim;
}

// Swap a nonbasic in and pull one basic (chosen by _pickBasicToRemove,
// respecting the land's produced colours) to hold the land count steady.
// Returns the basic removed (or null if none).
async function _buildSwapIn(name, produces) {
  const victim = _pickBasicToRemove(produces);
  if (!(await _buildAdd(name))) return false;
  if (victim) {
    _build.deck[victim] -= 1;
    if (_build.deck[victim] <= 0) delete _build.deck[victim];
  }
  _saveBuild();
  _scheduleBuildAnalyze();
  return victim;
}

// Count the deck's mana SOURCES by colour (what it can produce), to sit
// beside the pip chart (what it needs). Basics are known locally; every
// other card's produced_mana is fetched once via /cards/collection — so
// rocks/dorks/duals all count, and a rainbow land counts for every colour
// in the deck's identity. Fetches (no produced_mana) contribute nothing, since they only
// find a basic indirectly.
async function _buildManaSources() {
  const counts = { W: 0, U: 0, B: 0, R: 0, G: 0, C: 0 };
  const qmap = {};
  for (const n of Object.keys(_build.deck)) qmap[n.toLowerCase()] = _build.deck[n];
  for (const c of _buildCmdNames()) qmap[c.toLowerCase()] = (qmap[c.toLowerCase()] || 0) + 1;
  // Basics locally.
  for (const n of Object.keys(_build.deck)) {
    if (_BASIC_NAMES.has(n)) counts[_COLOR_OF_BASIC[n]] += _build.deck[n];
  }
  // Everything else via one collection lookup (chunked at 75).
  const nonBasic = Object.keys(_build.deck).filter((n) => !_BASIC_NAMES.has(n));
  nonBasic.push(..._buildCmdNames());
  for (let i = 0; i < nonBasic.length; i += 75) {
    const chunk = nonBasic.slice(i, i + 75);
    let body;
    try {
      body = await _buildPost("/cards/collection", { identifiers: chunk.map((n) => ({ name: n })) });
    } catch (_e) { continue; }
    for (const card of (body.data || [])) {
      const q = qmap[(card.name || "").toLowerCase()] || 0;
      let prod = card.produced_mana || [];
      if (!prod.length && Array.isArray(card.card_faces)) {
        prod = card.card_faces.flatMap((f) => f.produced_mana || []);
      }
      for (const c of prod) if (counts[c] !== undefined) counts[c] += q;
    }
  }
  // Rainbow lands list WUBRG; only the commanders' colours are castable.
  const ci = _buildCI();
  if (ci) for (const c of "WUBRG") if (!ci.includes(c)) counts[c] = 0;
  return counts;
}

// Each colour's share of the deck's costs against its share of the mana sources.
function _renderColourBars(pips, sources) {
  const ci = _buildCI() || [..."WUBRG"];
  const colours = [..."WUBRG"].filter((c) => ci.includes(c) || pips[c]);
  if (colours.length < 2) return "";  // one colour has nothing to balance
  const sum = (o) => colours.reduce((n, c) => n + (o[c] || 0), 0);
  const share = (o, c) => Math.round(((o[c] || 0) / (sum(o) || 1)) * 100);
  return `<div class="colour-bars">${colours.map((c) => {
    const need = share(pips, c), have = share(sources, c);
    return `${renderSymbols(`{${c}}`)}<span class="colour-track" aria-hidden="true"><i class="need" style="width: ${need}%"></i><i class="have" style="width: ${have}%"></i></span>
      <span class="colour-share"><span class="need">costs ${need}%</span> <span class="have">sources ${have}%</span></span>`;
  }).join("")}</div>`;
}

async function _buildPost(path, body) {
  const res = await fetch("/api" + path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = res.status + "";
    try { msg = (await res.json()).details || msg; } catch (_e) { /* ignore */ }
    throw new Error(msg);
  }
  return res.json();
}

function _scheduleBuildAnalyze() {
  if (_buildAnalyzeTimer) clearTimeout(_buildAnalyzeTimer);
  _buildAnalyzeTimer = setTimeout(_buildAnalyze, 250);
}
async function _fetchCuts() {
  const cuts = await _buildPost("/decks/cuts", { decklist: _buildDecklist(), focus: _themes(), bracket: _build.bracket || null });
  _buildThemeCards = cuts.themes || {};
  return cuts;
}
async function _buildAnalyze() {
  const cutsReq = _fetchCuts().catch(() => null);
  try {
    _buildAnalysis = await _buildPost("/decks/analyze", { decklist: _buildDecklist() });
  } catch (_e) { _buildAnalysis = null; }
  // Scoreboard only. Re-rendering the step body here would clobber
  // in-progress form input (commander name, paste box, save name) when
  // the debounce lands mid-edit; steps re-render themselves on add/remove.
  try {
    _buildBracket = await _buildPost("/decks/bracket", { decklist: _buildDecklist() });
  } catch (_e) { _buildBracket = null; }
  _buildHealth = _healthMap(await cutsReq);
  _renderBuildScoreboard();
  _refreshLandGoals();
  _advanceLandGap();
  // Refresh only the review step's analysis-driven summary (colour balance,
  // unresolved, ownership) when a later analyze lands — cheap and it avoids
  // re-firing the step's heavy goldfish/combos fetch.
  if (_build.step === _REVIEW_STEP) _renderReviewSummary();
  _renderThemes();
  await _renderDeckPanel();
  _renderTypeChips();  // counts come from the metadata the panel just loaded
}

// Fetch type_line/cmc for any deck cards not yet cached (one collection
// call, chunked). Metadata is immutable per card, so the cache never
// invalidates.
async function _ensureCardMeta(names, wantImg = _buildPrefs.dlView === "stack") {
  const need = [...new Set(names.map((n) => n.toLowerCase()))]
    .filter((n) => !_cardMetaCache[n] || (wantImg && !("imgs" in _cardMetaCache[n])));
  for (let i = 0; i < need.length; i += 75) {
    const chunk = need.slice(i, i + 75);
    try {
      const res = await _buildPost("/cards/collection", { identifiers: chunk.map((n) => ({ name: n })) });
      for (const c of (res.data || [])) {
        _cardMetaCache[(c.name || "").toLowerCase()] = {
          type_line: c.type_line, cmc: c.cmc, mana_cost: c.mana_cost, id: c.id,
          oracle_id: c.oracle_id, imgs: _cardImgs(c),
          color_identity: c.color_identity, legalities: c.legalities,
          usd: c.price_usd,
        };
      }
    } catch (_e) { /* leave uncached */ }
  }
}

const _LAND_STEP = 5;
const _TOP_STEP = 6;
const _CUT_STEP = 7;
// Mana-base model for 37 lands by commander colour count; basics absorb a
// different land target. Categories match the analysis `lands.categories`.
const _LAND_MIX = {
  1: { basic: 27, fetch: 0, dual: 0, tri: 0, rainbow: 0, utility: 4, colorless: 6 },
  2: { basic: 15, fetch: 3, dual: 12, tri: 0, rainbow: 2, utility: 2, colorless: 3 },
  3: { basic: 10, fetch: 4, dual: 13, tri: 2, rainbow: 4, utility: 2, colorless: 2 },
  4: { basic: 6, fetch: 7, dual: 14, tri: 3, rainbow: 4, utility: 1, colorless: 2 },
  5: { basic: 5, fetch: 8, dual: 12, tri: 5, rainbow: 5, utility: 1, colorless: 1 },
};
const _TAPLAND_CAP = 6;
const _landKind = (k) => _LAND_LABEL[(_LAND_GAP_FACETS[k] || [k])[0]] || k;  // the chip by the same name
const _LAND_GAP_FACETS = {
  fetch: ["fetch"], dual: ["dual"], tri: ["tri"], rainbow: ["five"],
  utility: ["mono"], colorless: ["colorless"],
};
function _buildLandTarget() {
  return (_buildAnalysis && _buildAnalysis.land_target) || 37;
}
// Lands so far, with spell // land MDFCs as part of a land.
function _buildLandsHave() {
  const a = _buildAnalysis || {};
  return ((a.counts && a.counts.land) || 0) + ((a.lands && a.lands.mdfc) || 0);
}
const _colourless = () => !!_buildCmdCard && !(_buildCI() || []).length;
function _buildLandMix() {
  if (_colourless()) return { basic: 0 };  // any land pays its costs, so only the total matters
  const n = (_buildCI() || []).length;
  const mix = { ..._LAND_MIX[Math.min(5, Math.max(1, n))] };
  mix.basic += _buildLandTarget() - 37;
  return mix;
}
function _buildLandGoalsHtml() {
  const l = (_buildAnalysis && _buildAnalysis.lands) || {};
  const have = l.categories || {};
  const mix = _buildLandMix();
  const fmt = (x) => (Number.isInteger(x) ? String(x) : x.toFixed(1));
  const cats = Object.keys(mix).filter((k) => mix[k] || have[k])
    .map((k) => {
      const n = have[k] || 0, short = n < mix[k];
      return `<span class="${short ? "land-short" : ""}">${_landKind(k)} ${n}${short ? `/${mix[k]}` : ""}</span>`;
    })
    .join(" · ");
  const cd = (_buildAnalysis && _buildAnalysis.curve_deltas) || {};
  const over = Object.keys(cd).filter((k) => cd[k] > 0).map((k) => `MV${k} +${cd[k]}`).join(", ");
  // Tri/rainbow taplands earn their slot: shown in the count, not held against the cap.
  const tapped = (l.etb || {}).tapped || 0;
  const mdfc = l.mdfc ? ` <span class="help">(MDFCs ${fmt(l.mdfc)})</span>` : "";
  return `<p class="build-slot-goals">lands ${fmt(_buildLandsHave())} / ${_buildLandTarget()}${mdfc} · `
    + `<span class="${(l.taplands || 0) > _TAPLAND_CAP ? "land-short" : ""}">tapped ${tapped}</span></p>`
    + (cats ? `<p class="build-land-mix">${cats}</p>` : "")
    + (l.basic_searchers > (have.basic || 0) ? `<p class="build-land-mix"><span class="land-short">${plural(l.basic_searchers, "card")} ${l.basic_searchers === 1 ? "searches" : "search"} for ${plural(have.basic || 0, "basic")}</span></p>` : "")
    + (over ? `<p class="help">Curve over at ${escapeHtml(over)}</p>` : "");
}
const _buildLandDry = new Set();  // kinds with nothing left to offer, so the next gap gets its turn
// Facets for the category furthest under target; untapped only when over the tapland cap.
function _buildLandGapFacets() {
  const l = (_buildAnalysis && _buildAnalysis.lands) || {};
  const have = l.categories || {};
  const mix = _buildLandMix();
  let best = null, gap = 0;
  for (const k of Object.keys(_LAND_GAP_FACETS)) {
    const g = mix[k] - (have[k] || 0);
    if (g > gap && !_buildLandDry.has(k)) { gap = g; best = k; }
  }
  const out = best ? [..._LAND_GAP_FACETS[best]] : [];
  if ((l.taplands || 0) > _TAPLAND_CAP) out.push("untapped", "conditional");
  return out;
}
async function _ensureCmdCard() {
  const named = (n) => api(`/cards/named?exact=${encodeURIComponent(n)}`).catch(() => null);
  if (_build.commander && (!_buildCmdCard || _buildCmdCard.name !== _build.commander)) {
    _buildCmdCard = await named(_build.commander);
  }
  if (!_build.partner) _buildPartnerCard = null;
  else if (!_buildPartnerCard || _buildPartnerCard.name !== _build.partner) _buildPartnerCard = await named(_build.partner);
}
const _LAND_COLOR_GROUP = {
  five: "5-color", four: "4-color", tri: "3-color", dual: "2-color",
  mono: "1-color", colorless: "Colorless", none: "No-mana",
};
const _LAND_GROUPS = ["Fetch", ...Object.values(_LAND_COLOR_GROUP)].map((c) => `${c} lands`);
// Display order + assignment precedence for the decklist sidebar. Lands
// win over creature (Dryad Arbor is a land); artifact/enchantment creatures
// sit under Creatures.
const _DECK_TYPE_ORDER = [
  "Commander", "Creatures", "Planeswalkers", "Instants", "Sorceries",
  "Artifacts", "Enchantments", "Battles", ..._LAND_GROUPS, "Lands", "Other",
];
// On the land step, lands split by how many colours they make; fetches first.
function _landBucket(bucket, profile) {
  if (bucket !== "Lands" || _build.step !== _LAND_STEP || !profile) return bucket;
  if ((profile.utility || []).includes("fetch")) return "Fetch lands";
  const c = _LAND_COLOR_GROUP[profile.colors];
  return c ? `${c} lands` : bucket;
}
function _deckBucket(name) {
  if (_buildCmdNames().includes(name)) return "Commander";
  return _typeBucket((_cardMetaCache[name.toLowerCase()] || {}).type_line);
}
function _typeBucket(typeLine) {
  const tl = (typeLine || "").toLowerCase();
  if (tl.includes("land")) return "Lands";
  if (tl.includes("creature")) return "Creatures";
  if (tl.includes("planeswalker")) return "Planeswalkers";
  if (tl.includes("instant")) return "Instants";
  if (tl.includes("sorcery")) return "Sorceries";
  if (tl.includes("artifact")) return "Artifacts";
  if (tl.includes("enchantment")) return "Enchantments";
  if (tl.includes("battle")) return "Battles";
  return "Other";
}

// One decklist row. `mark` is "hit"/"dim"/"" — the in-place emphasis used on
// the build steps (dim what the current slot doesn't touch); it's left ""
// inside the review step's relevant/not-relevant split, where the section
// itself already says which is which.
function _dlRow(e, mark) {
  const cost = e.meta.mana_cost ? renderSymbols(e.meta.mana_cost) : "";
  const nm = escapeHtml(e.name);
  const rm = _buildCmdNames().includes(e.name) ? ""
    : _BASIC_NAMES.has(e.name)
      ? `<button type="button" class="build-dl-rm build-dl-step" data-build-basic-minus="${nm}" aria-label="Remove one ${nm}">−</button><button type="button" class="build-dl-rm build-dl-step" data-build-basic-plus="${nm}" aria-label="Add one ${nm}">+</button>`
      : `<button type="button" class="build-dl-rm" data-build-basic-minus="${nm}" title="Remove one">×</button>`;
  const h = _buildHealth[e.name.toLowerCase()];
  const health = h ? `<span class="dl-health ${h.kind}">${escapeHtml(h.text)}</span>` : "";
  if (h && h.kind === "bad" && mark === "dim") mark = null;  // a rule break is never faded
  const cls = (mark ? ` ${mark === "hit" ? "slot-hit" : "dim"}` : "") + (h ? ` health-${h.kind}` : "");
  // On the review step a resolved row can be dragged onto a slot chip to
  // recategorise the card (drag = move to that slot; see _highlightDeckSlot's
  // neighbours). Non-review steps have no drop target, so no drag affordance.
  const drag = _build.step === _REVIEW_STEP && e.meta.id
    ? ` draggable="true" title="Drag onto a slot to recategorise"`
    : "";
  const dcls = drag ? " build-dl-draggable" : "";
  const tags = e.isLand ? landTags(e.landProfile) : _roleEdit(e.meta.id, e.labels);
  if (_buildPrefs.dlView === "stack") {
    return _stackCard({ id: e.meta.id, name: e.name, imgs: e.meta.imgs, qty: e.qty, tags: health + _hubWhereTag(e.meta.oracle_id) + tags, ctl: rm, cls: cls + dcls, attrs: drag });
  }
  return `<div class="build-dl-row${cls}${dcls}" data-id="${escapeHtml(e.meta.id || "")}" data-name="${escapeHtml(e.name.toLowerCase())}" data-preview=""${drag}>
    <span class="build-dl-qty">${e.qty}</span>
    <span class="build-dl-name">${escapeHtml(e.name)}${_ownedBadge(e.meta.oracle_id)}</span>
    <span class="build-dl-end">${tags}<span class="build-dl-cost">${cost}</span>${rm}</span>${_hubWhereTag(e.meta.oracle_id)}${health}</div>`;
}

const _byName = (a, b) => a.name.localeCompare(b.name);
const _usd = (e) => Number(e.meta.usd ?? -1);
const _DL_SORT = {
  cmc: { label: "Mana value", cmp: (a, b) => (a.meta.cmc ?? 0) - (b.meta.cmc ?? 0) || _byName(a, b) },
  name: { label: "Name", cmp: _byName },
  usd: { label: "Price", cmp: (a, b) => _usd(b) - _usd(a) || _byName(a, b) },
};
// `key` is the pref (dlSort / cutSort); the cut list adds its own rank order first.
function _dlSortSelect(key = "dlSort") {
  const sorts = key === "cutSort" ? { score: { label: "Cut score" }, ..._DL_SORT } : _DL_SORT;
  const opts = Object.entries(sorts).map(([v, o]) =>
    `<option value="${v}"${_buildPrefs[key] === v ? " selected" : ""}>${o.label}</option>`).join("");
  const attr = key === "cutSort" ? "data-build-cut-sort" : "data-build-dl-sort";
  return `<select class="build-dl-sort" ${attr} aria-label="Sort">${opts}</select>`;
}

// Type-grouped (Creatures / Lands / …) block for a set of entries. `markFn`
// returns the per-row emphasis, or null for none.
function _dlTypeGroups(entries, markFn) {
  const groups = {};
  for (const label of _DECK_TYPE_ORDER) groups[label] = [];
  for (const e of entries) groups[_landBucket(_deckBucket(e.name), e.landProfile)].push(e);
  const stack = _buildPrefs.dlView === "stack";
  let html = "";
  for (const label of _DECK_TYPE_ORDER) {
    const list = groups[label];
    if (!list.length) continue;
    list.sort((_DL_SORT[_buildPrefs.dlSort] || _DL_SORT.cmc).cmp);
    const n = list.reduce((s, e) => s + (e.qty || 1), 0);
    html += `<div class="build-dl-group${stack ? " build-stack" : ""}"><div class="build-dl-title">${label} · ${n}</div>`
      + list.map((e) => _dlRow(e, markFn ? markFn(e) : null)).join("") + `</div>`;
  }
  return stack ? `<div class="build-stacks">${html}</div>` : html;
}

// Decklist rows for `names`: cached metadata plus the latest analysis.
// Lands carry their land profile instead of role tags.
async function _deckEntries(names) {
  await _ensureCardMeta(names);
  const byName = {};
  for (const c of (_buildAnalysis && _buildAnalysis.cards) || []) byName[c.name.toLowerCase()] = c;
  const entries = names.map((name) => {
    const a = byName[name.toLowerCase()];
    return {
      name,
      qty: _buildCmdNames().includes(name) ? 1 : _build.deck[name],
      meta: _cardMetaCache[name.toLowerCase()] || {},
      labels: a ? a.predicted_labels : null,
      isLand: a ? !!a.is_land : _isLandType((_cardMetaCache[name.toLowerCase()] || {}).type_line),
      landProfile: a ? a.land_profile : null,
    };
  });
  return { entries, byName };
}

async function _renderDeckPanel() {
  const el = $("#buildDeckList");
  if (!el) return;
  await symbolsReady;  // so mana costs render as glyphs, not {2}{R} text
  const names = [...Object.keys(_build.deck), ..._buildCmdNames()];
  const head = (n) => `<div class="build-decklist-head">Deck · ${n}${_dlSortSelect()}${_viewToggle("dlView")}</div>`;
  if (!names.length) { el.innerHTML = head(0); return; }
  const { entries, byName } = await _deckEntries(names);
  const focus = _panelFocusSlots();
  const fills = (e) => _cardFillsSlots(e.name.toLowerCase(), focus, byName);
  const themed = _buildOtagSel.size || _buildOtagNot.size;
  const mark = themed ? (e) => (_themeMatch(e.name) ? "hit" : "dim") : null;

  let html = head(_buildCount());
  if (_build.step === _REVIEW_STEP && _buildActiveSlot) {
    // Split: the slot's cards up top, the rest below — each still by type.
    const inSlot = entries.filter(fills);
    const rest = entries.filter((e) => !fills(e));
    const lbl = escapeHtml(_buildActiveSlot.replace(/_/g, " "));
    const qsum = (list) => list.reduce((s, e) => s + (e.qty || 1), 0);
    html += `<div class="build-dl-section"><div class="build-dl-section-title">${lbl} · ${qsum(inSlot)}</div>${_dlTypeGroups(inSlot, mark)}</div>`
      + `<div class="build-dl-section build-dl-section-rest"><div class="build-dl-section-title">everything else · ${qsum(rest)}</div>${_dlTypeGroups(rest, mark)}</div>`;
  } else {
    // Build steps: dim what the tapped themes, or the step's slot, don't touch.
    html += _dlTypeGroups(entries, mark || (focus ? (e) => (fills(e) ? "hit" : "dim") : null));
  }
  el.innerHTML = html;
  _hubPaintCount();  // card ids came with the metadata above
}

let _buildScoreOpen = false;  // phones only: one line of totals until tapped
function _renderBuildScoreboard() {
  const el = $("#buildScoreboard");
  if (!el) return;
  if (!_buildAnalysis) { el.innerHTML = ""; return; }
  const a = _buildAnalysis;
  const lands = (a.counts && a.counts.land) || 0;
  const bracket = bracketHtml(_buildBracket, _buildCount(), _build.bracket);
  const land = { have: lands, want: _buildLandTarget() };
  const slot = (code, cls, n, want) =>
    `<span class="role-tag ${cls}${n < want ? " short" : ""}">${code} ${n}${n < want ? `/${want}` : ""}</span>`;
  const line = PRED_LABELS.map((l) => slot(_ROLE_CODE[l], `pred-${l}`, (a.counts || {})[l] || 0, (a.targets || {})[l] || 0)).join("")
    + slot("LAND", "", land.have, land.want)
    + (bracket && _build.bracket && _buildBracket.bracket > _build.bracket
      ? `<span class="role-tag over-bracket" aria-label="Bracket ${_buildBracket.bracket}, target ${_build.bracket}">B${_buildBracket.bracket}</span>` : "");
  el.classList.toggle("open", _buildScoreOpen);
  el.innerHTML = `
    <button type="button" class="build-score-line" data-build-score aria-expanded="${_buildScoreOpen}" aria-label="Deck totals"><strong>${_buildCount()}</strong>${line}</button>
    <div class="help deck-stats">${plural(_buildCount(), "card")} (incl. ${_build.partner ? "commanders" : "commander"}) · ${lands} lands / ${_buildLandTarget()}${_build.commander ? " · " + escapeHtml(_buildCmdNames().join(" + ")) : ""}<span id="buildHubCount"></span>${bracket ? " · " + bracket : ""}</div>
    ${_renderDeckSlots({
      ...a,
      targets: { ...a.targets, land: _buildLandTarget() },
      deltas: { ...a.deltas, land: lands - _buildLandTarget() },
    }, _build.step === _REVIEW_STEP)}
    ${_renderDeckCurve(a.curve, _CURVE_TARGET_MAP)}`;
  _hubPaintCount();
}

// Projections return `image_uris: {normal: null}` for DFCs, so faces come first.
const _cardImgs = (c) => window.bibliohelpers.cardFaceImages(c).map((f) => f.url);

// List/Stack switch for a panel; `key` is its pref (dlView / recView).
function _viewToggle(key) {
  const b = (v, l) => `<button type="button" data-build-view="${key}" data-v="${v}" aria-pressed="${_buildPrefs[key] === v}">${l}</button>`;
  return `<span class="build-view" role="group" aria-label="View">${b("list", "List")}${b("stack", "Stack")}</span>`;
}

// One card image in a stack. Focusable so a tap (no hover on touch) or Tab
// lifts it out of the pile; it is its own preview, so no hover popup.
function _stackCard({ id, name, imgs = [], qty, ctl, tags = "", cls = "", attrs = "" }) {
  const [img, back] = imgs;
  const face = img
    ? `<img src="${escapeHtml(img)}"${back ? ` data-back="${escapeHtml(back)}"` : ""} alt="${escapeHtml(name)}" loading="lazy">`
    : `<span class="build-stack-name">${escapeHtml(name)}</span>`;
  const flip = back ? `<button type="button" data-build-flip aria-label="Flip ${escapeHtml(name)}">⟲</button>` : "";
  const n = qty > 1 ? `<span class="build-stack-qty">×${qty}</span>` : "";
  return `<div class="build-stack-card${cls}" tabindex="0" data-no-hover data-id="${escapeHtml(id || "")}" data-name="${escapeHtml(name.toLowerCase())}"${attrs}>
    ${face}<span class="build-stack-ctl">${tags}${n}${flip}${ctl}</span></div>`;
}

function _addBtn(name, inDeck, compact) {
  const n = escapeHtml(name);
  if (inDeck) {
    return compact
      ? `<button type="button" class="build-rm" data-build-remove="${n}" aria-label="Remove ${n}">✓</button>`
      : `<button type="button" class="build-rm" data-build-remove="${n}">✓ remove</button>`;
  }
  const have = _build.deck[name] ? ` (${_build.deck[name]})` : "";
  return compact
    ? `<button type="button" class="build-add" data-build-add="${n}" aria-label="Add ${n}">+${have}</button>`
    : `<button type="button" class="build-add" data-build-add="${n}">+ add${have}</button>`;
}

// The same card can sit in several rows (two combos, a section and a search).
function _syncAddBtns(name) {
  const n = CSS.escape(name);
  for (const b of buildPaneEl.querySelectorAll(`[data-build-add="${n}"], [data-build-remove="${n}"]`)) {
    b.outerHTML = _addBtn(name, _buildMaxed(name), !!b.closest(".build-stack-card"));
  }
}

// A card's role tags as a button that opens the role editor; a card with
// no roles yet shows a lone "+" to start one.
function _roleEdit(id, labels) {
  if (!id) return roleTags(labels);
  const tags = roleTags(labels) || `<span class="role-tags"><span class="role-tag">+</span></span>`;
  return `<button type="button" class="role-edit" data-role-edit="${escapeHtml(id)}" data-roles="${escapeHtml((labels || []).join(","))}" aria-label="Edit roles">${tags}</button>`;
}

// Suggestion/search results with an add (or remove) control per card.
let _buildLastCards = [];
// Land step: a nonbasic not yet in the deck can replace a basic.
function _swapBtn(c, compact) {
  if (_build.step !== _LAND_STEP || !_isLandType(c.type_line) || _BASIC_NAMES.has(c.name)) return "";
  if (_buildMaxed(c.name) || !Object.keys(_build.deck).some((n) => _BASIC_NAMES.has(n))) return "";
  const prod = (c.produced_mana || []).filter((x) => "WUBRG".includes(x)).join("");
  return `<button type="button" class="build-add" data-build-swap="${escapeHtml(c.name)}" data-build-swap-produces="${prod}">${compact ? "⇄" : "⇄ swap"}</button>`;
}
// Lands count by type, so their tags say what they make, never a role.
function _cardTags(c) {
  return _isLandType((c.type_line || "").split(" // ")[0])
    ? landTags(c.land_profile)
    : _roleEdit(c.id, c.predicted_labels) + landTags(c.land_profile, false);
}
function _scoreChip(c) {
  return c.score == null ? "" : `<span class="build-score" aria-label="Score ${c.score} of 100">${c.score}</span>`;
}
function _buildCardRows(cards) {
  _buildLastCards = cards || [];
  const control = (c, compact) => _addBtn(c.name, _buildMaxed(c.name), compact) + _swapBtn(c, compact);
  if (!cards || !cards.length) return `<p class="empty">Nothing to suggest.</p>`;
  if (_buildPrefs.recView === "stack") {
    // Grouped by type like the decklist; the chosen sort holds within a group.
    const groups = {};
    for (const c of cards) (groups[_landBucket(_typeBucket(c.type_line), c.land_profile)] ||= []).push(c);
    return `<div class="build-stacks">${_DECK_TYPE_ORDER.filter((l) => groups[l]).map((l) =>
      `<div class="build-stack"><div class="build-dl-title">${l} · ${groups[l].length}</div>${groups[l].map((c) =>
        _stackCard({ id: c.id, name: c.name, imgs: _cardImgs(c), tags: _ownedBadge(c.oracle_id) + _hubWhereTag(c.oracle_id) + _scoreChip(c) + _cardTags(c), ctl: control(c, true) })).join("")}</div>`
    ).join("")}</div>`;
  }
  return `<ul class="build-cards">${cards.map((c) => {
    const cost = c.mana_cost ? renderSymbols(c.mana_cost) : "";
    const usd = c.price_usd != null ? formatUsd(c.price_usd) : "";
    // Cost is trusted symbol HTML (renderSymbols escapes its own text), so
    // keep it out of the escaped text join and prepend it.
    const textMeta = [c.reason, c.type_line, usd].filter(Boolean).map(escapeHtml).join(" · ");
    const meta = [cost, textMeta].filter(Boolean).join(" · ");
    return `<li data-id="${escapeHtml(c.id || "")}" data-preview="">
      <div class="build-card-main"><span class="build-card-name">${escapeHtml(c.name)}${_ownedBadge(c.oracle_id)}</span>${_hubWhereTag(c.oracle_id)}${_scoreChip(c)}${_cardTags(c)}
      <span class="help">${meta}</span></div>
      <div class="build-card-ctl">${control(c, false)}</div></li>`;
  }).join("")}</ul>`;
}

// A collapsed "find your own card" panel embedded in a step. `slotPred` is
// the step's recommended filter (e.g. "pred:ramp", "t:land") — offered as a
// toggle so search complements the auto-suggestions. Results reuse the
// +add rows, so adding from here behaves like adding a suggestion.
function _buildSearchPanelHtml(slotPred, open, sort = _buildPrefs.bsSort) {
  const on = (id) => (_buildPrefs[id] ? " checked" : "");
  const slotChk = slotPred
    ? `<label><input type="checkbox" id="bsSlot"${on("bsSlot")}> This role</label>`
    : "";
  const sortOpts = [["top", "Top score"], ["edhrec", "EDHREC rank"], ["name", "Name"], ["usd", "Price"], ["released", "Newest"], ["relevance", "Best match"]]
    .map(([v, l]) => `<option value="${v}"${sort === v ? " selected" : ""}>${l}</option>`).join("");
  const summary = open ? "Recommendations" : "Search cards to add";
  return `<details class="build-search"${open ? " open" : ""}><summary>${summary}</summary>
    <div class="build-search-body" data-slot="${escapeHtml(slotPred || "")}">
${slotPred === "t:land" ? "" : `<div id="buildTypeChips" class="build-themes"></div>`}
      <div class="build-search-q">
        <input type="search" id="bsQ" enterkeyhint="search" aria-label="Search cards" spellcheck="false" autocapitalize="off" autocomplete="off" placeholder="Search cards">
        <button type="button" class="icon-btn" data-filter-for="bsQ" aria-label="Advanced filter" title="Advanced filter"><svg class="icon" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true" focusable="false"><path d="M2 4h12M4.5 8h7M7 12h2"/></svg></button>
        <button type="button" class="btn" id="bsToolsBtn" aria-expanded="false" aria-controls="bsTools">Filters</button>
      </div>
      <div class="build-search-opts" id="bsTools">
        ${slotChk}
        <label><input type="checkbox" id="bsOwned"${on("bsOwned")}> Owned</label>
        <label><input type="checkbox" id="bsWish"${on("bsWish")}> Wishlist</label>
        <label><input type="checkbox" id="bsFav"${on("bsFav")}> Favorites</label>
        <label id="bsHubOpt"${_hubHasDecks() ? "" : " hidden"}><input type="checkbox" id="bsHub"${on("bsHub")}> In the Hub</label>
        <label><input type="checkbox" id="bsHide"${on("bsHide")}> Not in deck</label>
        <label><input type="checkbox" id="bsLegal"${on("bsLegal")}> Legal</label>
        <select id="bsSort" aria-label="Sort">${sortOpts}</select>
        ${_viewToggle("recView")}
      </div>
      <div id="bsResults"></div>
    </div>
  </details>`;
}

// Land-step facet chips: OR within a group, AND across groups.
const _buildLandSel = new Set();
const _buildLandNot = new Set();
let _buildLandAuto = false;  // the picks are ours (biggest gap), not the user's
function _clearLandFacets() { _buildLandSel.clear(); _buildLandNot.clear(); }
// Searching for a land by name, or for any card, outranks the picks we made.
function _dropAutoFacets() {
  if (!_buildLandAuto) return;
  _buildLandAuto = false;
  _clearLandFacets();
  const el = buildPaneEl.querySelector(".build-land-facets");
  if (el) el.outerHTML = _landFacetChipsHtml();
}
const _landFacetChip = (f) => `<button type="button" class="chip${_selClass(_buildLandSel, _buildLandNot, f)}" data-land-facet="${f}"`
  + ` aria-pressed="${_buildLandSel.has(f) || _buildLandNot.has(f)}">${_LAND_LABEL[f] || f}</button>`;
function _landFacetChipsHtml() {
  return `<div class="build-land-facets" role="group" aria-label="Land filters">${_LAND_FACETS.map((g) => g.map(_landFacetChip).join(""))
    .join('<span class="build-land-sep"></span>')}</div>`;
}
function _landFacetQuery() {
  const sel = _buildSel(_buildLandSel, _buildLandNot);
  return _LAND_FACETS.map((g) => _fChips(sel.filter((f) => g.includes(f.replace(_fNeg, ""))), (f) => `land:${f}`)).filter(Boolean);
}

// The land step takes lands and spell // land cards, not an artifact that turns into a land.
const _playsAsLand = (c) => _isLandType((c.type_line || "").split(" // ")[0]) || c.layout === "modal_dfc";
// Every role this card fills is full while another is still short.
function _onlyFullRoles(c) {
  const d = (_buildAnalysis && _buildAnalysis.deltas) || {};
  const roles = c.predicted_labels || [];
  return roles.length > 0 && roles.every((r) => d[r] >= 0) && Object.values(d).some((v) => v < 0);
}

const _BUILD_PAGE = 20;
let _buildSearchAll = [];
let _buildShown = _BUILD_PAGE;
let _buildSearchNext = null;  // fetches the next server page; null when there is none
let _buildSearchSeq = 0;
const _TOP_LIMITS = [12, 50];  // per section: first look, then "More" (the API maximum)
function _searchRowsHtml() {
  const more = _buildSearchAll.length > _buildShown || _buildSearchNext
    ? `<button type="button" class="build-more" data-build-more>More</button>` : "";
  return _buildCardRows(_buildSearchAll.slice(0, _buildShown)) + more;
}
async function _runBuildSearch(topLimit = _TOP_LIMITS[0]) {
  const body = $(".build-search-body");
  const out = $("#bsResults");
  if (!body || !out || !body.parentElement.open) return;
  clearTimeout(_buildSearchTimer);
  const mine = ++_buildSearchSeq;  // a slower, older search must not overwrite this one
  const slotPred = body.dataset.slot || "";
  const parts = [];
  const q = ($("#bsQ").value || "").trim();
  if (q) parts.push(`(${q})`);
  if ($("#bsLegal") && $("#bsLegal").checked) {
    parts.push("f:commander");
    await _ensureCmdCard();
    const ci = (_buildCI() || []).join("").toLowerCase();
    // Empty identity = colourless commander: `id<=c` (cardinality 0), not "no filter".
    if (_buildCmdCard) parts.push(ci ? `id<=${ci}` : "id<=c");
  }
  const slotChk = $("#bsSlot");
  if (slotPred && (!slotChk || slotChk.checked)) parts.push(slotPred);
  if (slotPred === "t:land") for (const f of _landFacetQuery()) parts.push(f);
  // Included themes/types are OR-ed; each excluded one is AND-ed out.
  const themes = _fChips(_buildSel(_buildOtagSel, _buildOtagNot), (t) => `theme:"${t}"`);
  const types = !slotPred.startsWith("t:") && _fChips(_buildSel(_buildTypeSel, _buildTypeNot), (t) => `t:${t}`);
  const roles = _fChips(_buildSel(_buildRoleSel, _buildRoleNot), (r) => `pred:${r}`);
  for (const p of [themes, types, roles]) if (p) parts.push(p);
  const from = [["#bsOwned", "is:owned"], ["#bsWish", "is:wanted"]].filter(([id]) => $(id) && $(id).checked).map(([, term]) => term);
  if (from.length) parts.push(_fAny(from));
  if ($("#bsFav") && $("#bsFav").checked) parts.push("is:favorite");
  if (_hubHasDecks() && $("#bsHub") && $("#bsHub").checked) parts.push("is:hub");
  const sort = ($("#bsSort") && $("#bsSort").value) || "edhrec";
  if (!parts.length && sort !== "top") { out.innerHTML = `<p class="empty">Type a search or enable a filter.</p>`; return; }
  out.innerHTML = `<p class="empty">Searching…</p>`;
  _buildLastTop = null;
  try {
    if (sort === "top") {
      // Scored server-side against the whole deck; cards already in it never come back.
      const top = await _buildPost(`/decks/recommendations?limit=${topLimit}`, {
        decklist: _buildDecklist(), q: parts.join(" ") || null, focus: _themes(), bracket: _build.bracket || null,
      });
      if (mine !== _buildSearchSeq) return;
      top.more = topLimit < _TOP_LIMITS[1] && top.sections.some((s) => s.cards.length === topLimit);
      for (const s of top.sections) {
        if (slotPred === "t:land") s.cards = s.cards.filter(_playsAsLand);
        if (!slotPred && !q && s.key === "similar") s.cards = s.cards.filter((c) => !_onlyFullRoles(c));
      }
      _buildLastTop = top;
      out.innerHTML = _topSectionsHtml(top);
      if (!_buildLastCards.length) _advanceLandGap(true);
      return;
    }
    // Full pages (no limit): hide-in-deck filters client-side,
    // and a deck can hold most of the top 40.
    const query = `/cards/search?q=${encodeURIComponent(parts.join(" "))}&order=${sort}&projection=${encodeURIComponent(_BUILD_LIST_PROJ)}`;
    const fetchPage = async (page) => {
      const res = await api(`${query}&page=${page}`);
      if (mine !== _buildSearchSeq) return null;
      _buildSearchNext = res.has_more ? () => fetchPage(page + 1) : null;
      let cards = res.data || [];
      if ($("#bsHide") && $("#bsHide").checked) cards = cards.filter((c) => !_buildMaxed(c.name));
      if (slotPred === "t:land") cards = cards.filter(_playsAsLand);
      return cards;
    };
    const cards = await fetchPage(1);
    if (!cards) return;
    _buildSearchAll = cards;
    _buildShown = _BUILD_PAGE;
    out.innerHTML = _searchRowsHtml();
    if (!cards.length && !_buildSearchNext) _advanceLandGap(true);
  } catch (err) {
    if (mine !== _buildSearchSeq) return;
    out.innerHTML = `<p class="empty">${escapeHtml(err.message || "no matches")}</p>`;
    if (err.status === 404) _advanceLandGap(true);
  }
}

// Parse a plaintext decklist body into a {name: qty} map, skipping the
// section headings. Shared by the paste box and the saved-deck loader.
// Names under a "Commander" heading, in order; headings are count-less lines.
function _listCommanders(text) {
  const out = [];
  let inCmd = false;
  for (const raw of (text || "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const m = line.match(/^(\d+)\s*x?\s+(.+)$/i);
    if (!m) { inCmd = /^commanders?$/i.test(line); continue; }
    if (inCmd) out.push(m[2].trim());
  }
  return out;
}
function _parseListToDeck(text) {
  const deck = {};
  for (const line of (text || "").split("\n")) {
    const m = line.trim().match(/^(\d+)\s*x?\s+(.+)$/i);
    if (m && !/^(commander|deck|mainboard|sideboard|companion|about|maybeboard|tokens)$/i.test(m[2].trim())) {
      const nm = m[2].trim();
      deck[nm] = (deck[nm] || 0) + parseInt(m[1], 10);
    }
  }
  return deck;
}

// Populate the step-1 "load a saved deck" picker from the deck library.
async function _fillSavedDecks() {
  const sel = $("#buildLoadDeck");
  if (!sel) return;
  try {
    const res = await api("/decks?limit=200");
    const opts = (res.data || []).map((d) =>
      `<option value="${escapeHtml(d.id)}">${escapeHtml(d.name || "(untitled)")} · ${d.total_cards || 0}</option>`
    ).join("");
    sel.innerHTML = `<option value="">— choose a saved deck —</option>` + opts;
  } catch (_e) { /* library unavailable */ }
}

// Load a saved deck into the wizard via GET /decks/:id/cards — server-
// parsed rows with clean names + type/cmc/mana_cost (handles set-code
// decklists a naive text parse would mangle). The commander section sets
// the commander; main becomes the deck; sideboard is dropped. Rows also
// seed the metadata cache so the decklist sidebar groups immediately.
async function _loadSavedDeck(id, ask = true) {
  if (!id) return false;
  const n = _buildCount();
  if (ask && n && _build.savedAs !== _buildAsSaved() && !window.confirm(`Replace this build (${n} cards)?`)) return false;
  const path = `/decks/${encodeURIComponent(id)}`;
  const [res, meta] = await Promise.all([
    api(path + "/cards").catch(() => null),
    api(path).catch(() => ({})),
  ]);
  if (!res) return false;
  const before = { cmd: _build.commander, themes: _themes(), bracket: _build.bracket };
  _build.commander = ""; _build.partner = ""; _build.bracket = null;
  _build.deck = {};
  _build.sideboard = {};
  _build.sourceId = id;
  _build.sourceName = meta.name || "";
  _build.sourceVersion = meta.version;
  _buildDriftDeck = null;
  // The deck's stored (effective) commander wins over the list's own
  // commander rows; it may be an override naming a card in the main board.
  const stored = meta.commander || "";
  const companion = (meta.companion || "").toLowerCase();
  const listCmds = [];
  for (const r of (res.data || [])) {
    if (!r.name) continue;
    _cardMetaCache[r.name.toLowerCase()] = {
      type_line: r.type_line, cmc: r.cmc, mana_cost: r.mana_cost, id: r.id,
      oracle_id: r.oracle_id,
    };
    if (r.section === "sideboard") {
      _build.sideboard[r.name] = (_build.sideboard[r.name] || 0) + (r.qty || 1);
      continue;
    }
    // The first two non-companion commander rows are the command zone; the
    // companion and anything further stay in the deck so they aren't lost.
    if (r.section === "commander" && listCmds.length < 2 && r.name.toLowerCase() !== companion) {
      listCmds.push(r.name); continue;
    }
    _build.deck[r.name] = (_build.deck[r.name] || 0) + (r.qty || 1);
  }
  if (stored && stored !== listCmds.join(" // ")) {
    _build.commander = stored;
    for (const n of listCmds) _build.deck[n] = (_build.deck[n] || 0) + 1;
  } else {
    _build.commander = listCmds[0] || ""; _build.partner = listCmds[1] || "";
  }
  _pullCommanderFromDeck();
  _build.step = 1;
  _buildAnalysis = null; _buildCmdCard = null; _buildPartnerCard = null;
  _resetFocus();
  // A deck saved without a plan keeps what was just chosen for the same commander.
  const same = before.cmd && before.cmd === _build.commander ? before : { themes: [], bracket: null };
  _build.themes = (meta.themes || []).length ? meta.themes : same.themes;
  _build.bracket = meta.target_bracket || same.bracket;
  _build.savedAs = _buildAsSaved();
  _saveBuild();
  _scheduleBuildAnalyze();
  _renderBuild();
  return true;
}

const _THEMES_HTML = `<div id="buildThemes" class="build-themes" role="group" aria-label="Deck themes"></div>`;
function _renderBuild() {
  const pane = buildPaneEl;
  if (!pane) return;
  const step = _build.step;
  if (step !== _REVIEW_STEP) _buildActiveSlot = null;  // slot-split is review-only
  const cur = BUILD_STEPS[step - 1];
  // Lateral step menu — jump straight to any step.
  const nav = BUILD_STEPS.map((title, i) => {
    const n = i + 1;
    const cls = n === step ? "active" : (n < step ? "done" : "");
    return `<button type="button" class="build-navstep ${cls}" data-build-goto="${n}">
      <span class="build-dot">${n}</span> ${escapeHtml(title)}</button>`;
  }).join("");
  pane.innerHTML = `
    <div class="build-layout">
      <nav class="build-sidenav" aria-label="Build steps">${nav}</nav>
      <div class="build-main">
        <div id="buildDrift" class="build-drift"${_buildDriftDeck ? "" : " hidden"}>${_buildDriftHtml()}</div>
        <div id="buildScoreboard" class="build-scoreboard"></div>
${step === 1 ? "" : _THEMES_HTML}
        <div class="build-step">
          <h2>${escapeHtml(cur)}</h2>
          <div id="buildStepBody"><p class="empty">Loading…</p></div>
        </div>
        <div class="build-nav">
          <button type="button" id="buildBack" ${step <= 1 ? "disabled" : ""}>◀ Back</button>
          <button type="button" id="buildNext" ${step >= BUILD_STEPS.length ? "disabled" : ""}>Next ▶</button>
          <button type="button" id="buildReset" class="btn btn--ghost btn--sm">Reset build</button>
        </div>
      </div>
      <aside class="build-decklist" id="buildDeckList" aria-label="Decklist"></aside>
    </div>`;
  // Phones scroll the step menu sideways: keep the current step in view.
  const active = pane.querySelector(".build-navstep.active");
  active.parentElement.scrollLeft = active.offsetLeft - (active.parentElement.clientWidth - active.offsetWidth) / 2;
  _renderBuildScoreboard();
  _renderThemes();
  _renderBuildStep();
  // Always re-analyze on a step render so the sticky scoreboard reflects
  // the true current deck, even after a debounced add that hadn't landed
  // before a navigation.
  _scheduleBuildAnalyze();
}

let _buildPrevStep = null;
async function _renderBuildStep() {
  const body = $("#buildStepBody");
  if (!body) return;
  const step = _build.step;
  const entering = step !== _buildPrevStep;
  _buildPrevStep = step;
  if (entering) { _buildLastCut = null; _clearFocusSel(); _buildPrefs.bsSlot = true; }
  try {
    if (step === 1) _renderBuildStep1(body);
    else if (BUILD_STEP_SLOTS[step]) await _renderBuildStepSlots(body, BUILD_STEP_SLOTS[step]);
    else if (step === _LAND_STEP) await _renderBuildStep6(body, entering);
    else if (step === _TOP_STEP) await _renderBuildTopStep(body);
    else if (step === _CUT_STEP) await _renderBuildCutStep(body);
    else if (step === _REVIEW_STEP) await _renderBuildStep7(body);
    _renderTypeChips();
  } catch (err) {
    body.innerHTML = `<p class="state-error" role="alert">Error: ${escapeHtml(err.message || "network")}</p>`;
  }
}

function _renderBuildStep1(body) {
  const brackets = _BRACKETS.map((name, i) =>
    `<option value="${i + 1}"${_build.bracket === i + 1 ? " selected" : ""}>${i + 1} · ${name}</option>`).join("");
  body.innerHTML = `
    <div class="build-cmd">
      <label>Commander
        <span class="ac-host">
          <input type="text" id="buildCmdInput" enterkeyhint="go" autocomplete="off" value="${escapeHtml(_build.commander)}" placeholder="e.g. Krenko, Mob Boss">
          <ul id="buildCmdAc" class="ac-dropdown" role="listbox" hidden></ul>
        </span>
      </label>
      <label>Target bracket
        <select id="buildBracket"><option value="">Any</option>${brackets}</select>
      </label>
    </div>
    <div id="buildPartner"></div>
    <div id="buildCmdError" aria-live="polite"></div>
    ${_build.commander ? `<div id="buildCmdText"></div>${_THEMES_HTML}<div id="buildThemeIdeas" class="build-themes" role="group" aria-label="Theme ideas"></div><div id="buildCmdCombos"></div>` : ""}
    <div class="build-cmd">
      <label>Load a saved deck
        <select id="buildLoadDeck"><option value="">— choose a saved deck —</option></select>
      </label>
      <button type="button" id="buildLoadDeckBtn">Load</button>
    </div>
    <h3>Suggest a commander</h3>
    <div class="build-cmd">
      <input type="text" id="buildCmdColors" spellcheck="false" autocapitalize="off" placeholder="Colours (blank = any)" maxlength="5">
      <label class="check"><input type="checkbox" id="buildCmdOwned"${_buildPrefs.bsOwned ? " checked" : ""}> Owned</label>
      <button type="button" id="buildSuggestCmd">Suggest commanders</button>
    </div>
    <div id="buildCmdSuggest"></div>
    <details class="build-paste"><summary>Paste a list</summary>
      <textarea id="buildPaste" rows="8" placeholder="1 Sol Ring&#10;1 Cultivate&#10;…"></textarea>
      <button type="button" id="buildLoadPaste">Load list</button>
    </details>
    ${_build.commander ? _buildSearchPanelHtml(null, false) : ""}`;
  attachSuggest($("#buildCmdInput"), $("#buildCmdAc"),
    async (q) => (await _commanderNames(q)).slice(0, 10),
    _setCommander);
  _renderThemes();
  _fillSavedDecks();
  _renderThemeIdeas();
  _renderCmdCombos();
  const search = body.querySelector(".build-search");
  if (search) search.addEventListener("toggle", () => _runBuildSearch());
  _renderPartnerField();
  _renderCmdText();
}

async function _renderCmdText() {
  const el = $("#buildCmdText");
  if (!el) return;
  await _ensureCmdCard();
  el.innerHTML = [_buildCmdCard, _buildPartnerCard].filter(Boolean).map((c) => `
    ${_buildPartnerCard ? `<h3>${escapeHtml(c.name)}</h3>` : ""}
    <p class="help">${escapeHtml(c.type_line || "")}</p>
    <p class="oracle">${renderSymbols(c.oracle_text || "")}</p>`).join("");
}

function _cmdError(html) {
  const el = $("#buildCmdError");
  if (el) el.innerHTML = html && `<p class="state-error" role="alert">${html}</p>`;
}
const _plainName = (s) => s.normalize("NFD").replace(/[\p{M}'’]/gu, "").replace(/[^\p{L}\p{N}]+/gu, " ").toLowerCase();
const _holdsWords = (name, q) => _plainName(q).split(/\s+/).every((w) => _plainName(name).includes(w));
// Legal commanders for a typed name: names holding every word, then near spellings, each by EDHREC rank.
async function _commanderNames(q) {
  const names = (await api(`/cards/search?q=${encodeURIComponent("is:commander f:commander " + q)}&order=edhrec&projection=name`)).data.map((c) => c.name);
  const holds = names.filter((n) => _holdsWords(n, q));
  return [...holds, ...names.filter((n) => !holds.includes(n))];
}
// The one way to set the commander: resolve first (an unresolved name used to fail
// steps later), then store the card's own name.
async function _setCommander(name) {
  const v = name.trim();
  _cmdError("");
  const names = v ? await _commanderNames(v).catch(() => []) : [];
  // A near spelling is only offered: "Sol Ring" must not set whoever sounds like it.
  const pick = names.find((n) => n.toLowerCase() === v.toLowerCase()) || names.find((n) => _holdsWords(n, v));
  const card = pick ? await api(`/cards/named?exact=${encodeURIComponent(pick)}`).catch(() => null) : null;
  if (v && !card) {
    _cmdError(`Couldn't find a commander called “${escapeHtml(v)}”. Check the spelling, or pick one from the suggestions.`);
    return;
  }
  const next = card ? card.name : "";
  if (next !== _build.commander) {
    _build.commander = next; _buildCmdCard = card;
    _build.partner = ""; _buildPartnerCard = null;
    _pullCommanderFromDeck();
    _resetFocus();
    _saveBuild();
    _scheduleBuildAnalyze();
  }
  _renderThemes();
  await _renderBuildStep();
  await _checkBuildDrift();
}
async function _setPartner(name) {
  const v = name.trim();
  const partner = v ? _buildPartnerPool.names.find((n) => n.toLowerCase() === v.toLowerCase())
    || _buildPartnerPool.names.find((n) => _holdsWords(n, v)) : "";
  if (partner === undefined) {
    _cmdError(`${escapeHtml(_build.commander)} can't share the command zone with “${escapeHtml(v)}”. Pick one from the suggestions.`);
    return;
  }
  _build.partner = partner; _buildPartnerCard = null;
  _pullCommanderFromDeck();
  _saveBuild();
  _scheduleBuildAnalyze();
  await _renderBuildStep();
  await _checkBuildDrift();
}

// Second commander slot: only for a commander that can pair, offering only
// the cards it can legally pair with (GET /commanders/partners).
async function _renderPartnerField() {
  const el = $("#buildPartner");
  if (!el || !_build.commander) return;
  if (_buildPartnerPool.for !== _build.commander) {
    const res = await api(`/commanders/partners?name=${encodeURIComponent(_build.commander)}&fields=name`).catch(() => ({ data: [] }));
    _buildPartnerPool = { for: _build.commander, names: (res.data || []).map((c) => c.name) };
  }
  if (!_buildPartnerPool.names.length) { el.innerHTML = ""; return; }
  el.innerHTML = `
    <div class="build-cmd">
      <label>Second commander
        <span class="ac-host">
          <input type="text" id="buildPartnerInput" enterkeyhint="go" autocomplete="off" value="${escapeHtml(_build.partner || "")}" placeholder="${escapeHtml(_buildPartnerPool.names[0])}">
          <ul id="buildPartnerAc" class="ac-dropdown" role="listbox" hidden></ul>
        </span>
      </label>
    </div>`;
  attachSuggest($("#buildPartnerInput"), $("#buildPartnerAc"), async (q) => {
    const f = q.toLowerCase();
    return _buildPartnerPool.names.filter((n) => n.toLowerCase().includes(f)).slice(0, 10);
  }, _setPartner);
}

const _themeLabel = (t) => escapeHtml(t.replace(/^typal-/, "").replace(/-/g, " ").replace(/\bpp\b/, "+1/+1"));
// Spells carrying the theme: lands would make every deck look on plan.
function _themeCount(t) {
  const lands = new Set(((_buildAnalysis && _buildAnalysis.cards) || []).filter((c) => c.is_land).map((c) => c.name));
  return (_buildThemeCards[t] || []).filter((n) => t === "land" || !lands.has(n)).length;
}
function _themeChip(t) {
  const v = escapeHtml(t);
  return `<span class="chip build-theme${_selClass(_buildOtagSel, _buildOtagNot, t)}"><button type="button" data-build-otag="${v}">${_themeLabel(t)} <span class="chip-count">${_themeCount(t)}</span></button><button type="button" data-build-theme-rm="${v}" aria-label="Remove ${_themeLabel(t)}">×</button></span>`;
}
// One row on every step. The box is written once, so re-renders never wipe typing.
function _renderThemes() {
  const el = $("#buildThemes");
  if (!el) return;
  if (!el.querySelector("#buildThemeChips")) {
    el.innerHTML = `<span id="buildThemeChips" class="build-themes"></span>
      <input type="search" id="buildThemeQ" list="buildThemeList" placeholder="Find a theme" aria-label="Find a theme" spellcheck="false" autocapitalize="off" autocomplete="off">
      <datalist id="buildThemeList"></datalist>`;
  }
  $("#buildThemeChips").innerHTML = _themes().map(_themeChip).join("");
}
async function _setThemes(themes) {
  _build.themes = themes;
  for (const s of [_buildOtagSel, _buildOtagNot]) for (const t of s) if (!themes.includes(t)) s.delete(t);
  _saveBuild();
  _renderThemes();
  _renderThemeIdeas();
  if (_build.step === _CUT_STEP) await _renderBuildStep();
  else await _runBuildSearch();
  _scheduleBuildAnalyze();
}
async function _addTheme(tag) {
  if (!_themes().includes(tag)) await _setThemes([..._themes(), tag]);
}

// Commander step: themes the commander suggests, one tap from being the deck's themes.
async function _renderThemeIdeas() {
  if (!$("#buildThemeIdeas") || !_build.commander) return;
  const key = _buildCmdNames().join(" // ");
  if (_buildIdeas.for !== key) {
    const res = await api(`/commanders/themes?name=${encodeURIComponent(key)}`).catch(() => null);
    if (!res) return;
    _buildIdeas = { for: key, themes: res.data };
  }
  const el = $("#buildThemeIdeas");
  if (el) el.innerHTML = _buildIdeas.themes.filter((i) => !_themes().includes(i.theme)).map((i) =>
    `<button type="button" class="chip" data-build-theme-add="${escapeHtml(i.theme)}">+ ${_themeLabel(i.theme)} <span class="chip-count">${i.owned} owned</span></button>`).join("");
}

// Card types on this step's results; counts are the cards of that type in the deck.
function _renderTypeChips() {
  const el = $("#buildTypeChips");
  if (!el) return;
  const typeLines = Object.keys(_build.deck).map((n) => ((_cardMetaCache[n.toLowerCase()] || {}).type_line || "").toLowerCase());
  const slots = BUILD_STEP_SLOTS[_build.step] || [];
  const counts = (_buildAnalysis && _buildAnalysis.counts) || {};
  const roles = slots.length < 2 ? "" : slots.map((r) =>
    `<button type="button" class="chip build-otag${_selClass(_buildRoleSel, _buildRoleNot, r)}" data-build-role="${r}">${r.replace(/_/g, " ")} <span class="chip-count">${counts[r] || 0}</span></button>`).join("");
  // Role steps list spells only.
  el.innerHTML = roles + _BUILD_TYPES.filter((t) => t !== "land" || !slots.length).map((t) => {
    const n = typeLines.filter((tl) => tl.includes(t)).length;
    return `<button type="button" class="chip build-otag${_selClass(_buildTypeSel, _buildTypeNot, t)}" data-build-type="${t}">${t} <span class="chip-count">${n}</span></button>`;
  }).join("");
}

async function _renderBuildStepSlots(body, slots) {
  // Recommendations ARE a slot-filtered search: one results area, its filter shown and
  // tweakable. The scoreboard's slot boxes carry the goal.
  await _buildAnalyze();
  // A land counts as a land, never as its role: the land step is where to pick one.
  const slotPred = `(${slots.map((s) => `pred:${s}`).join(" or ")}) (-t:land or is:mdfc)`;
  body.innerHTML = _buildSearchPanelHtml(slotPred, true);
  await _runBuildSearch();
}

async function _renderBuildStep6(body, entering) {
  // Land count / curve / manabase come from analysis — refresh it first so
  // the goal line is never stale (e.g. right after a bulk basics fill).
  await Promise.all([_buildAnalyze(), _ensureCmdCard()]);
  if (entering) {
    _buildLandDry.clear();
    _pickLandGap();
  }
  body.innerHTML = `
    <div id="buildLandGoals">${_buildLandGoalsHtml()}</div>
    <div id="buildColours"></div>
    <span id="buildFill">${_fillBasicsHtml()}</span>
    <div id="buildSwapNote" class="help"></div>
    ${_landFacetChipsHtml()}
    ${_buildSearchPanelHtml("t:land", true)}`;
  await Promise.all([_renderLandColours(), _runBuildSearch()]);
}

// Basics to add: up to the mix first, then whatever the land total still lacks.
function _basicsNeed() {
  const have = ((_buildAnalysis && _buildAnalysis.lands) || {}).categories || {};
  const gap = Math.round(_buildLandTarget() - _buildLandsHave());
  const goal = _buildLandMix().basic;
  if (!goal) return 0;
  const left = goal - (have.basic || 0);
  return Math.max(0, left > 0 ? Math.min(gap, left) : gap);
}
function _fillBasicsHtml() {
  const need = _basicsNeed();
  if (!need) return "";
  const alloc = _pipBasicAllocation(need);
  const allocTxt = Object.keys(alloc).map((n) => `${alloc[n]} ${n}`).join(", ");
  const rest = Math.round(_buildLandTarget() - _buildLandsHave()) - need;
  return `<button type="button" id="buildFillBasics">Add ${escapeHtml(allocTxt)}${rest > 0 ? ` · ${plural(rest, "land")} left` : ""}</button>`;
}
function _pickLandGap() {
  _clearLandFacets();
  for (const f of _buildLandGapFacets()) _buildLandSel.add(f);
  _buildLandAuto = true;
}
// Our pick has done its job once its goal is met or nothing fills it: move on to the next one.
function _advanceLandGap(empty = false) {
  if (_build.step !== _LAND_STEP || !_buildLandAuto) return;
  const have = ((_buildAnalysis && _buildAnalysis.lands) || {}).categories || {};
  const mix = _buildLandMix();
  const picked = Object.keys(_LAND_GAP_FACETS).find((k) => _buildLandSel.has(_LAND_GAP_FACETS[k][0]));
  if (!picked || (!empty && (have[picked] || 0) < mix[picked])) return;
  if (empty) _buildLandDry.add(picked);
  _repickLandGap();
  _runBuildSearch();
}
function _repickLandGap() {
  _pickLandGap();
  const el = buildPaneEl.querySelector(".build-land-facets");
  if (el) el.outerHTML = _landFacetChipsHtml();
}
function _refreshLandGoals() {
  const goals = $("#buildLandGoals");
  if (goals) goals.innerHTML = _buildLandGoalsHtml();
  const fill = $("#buildFill");
  if (fill) fill.innerHTML = _fillBasicsHtml();
  if ($("#buildColours")) _renderLandColours();
}
async function _renderLandColours() {
  if (_colourless()) return;  // no colours to balance
  await symbolsReady;
  const html = _renderColourBars((_buildAnalysis && _buildAnalysis.pips) || {}, await _buildManaSources());
  const el = $("#buildColours");
  if (el) el.innerHTML = html;
}

// Combos in the deck, then one card away: missing card owned (+ add) or to buy.
// A row opens the combo in a dialog (openComboDialog); its href still opens the Combos tab.
function _comboLink(c, title, extra) {
  const res = (c.results || []).join(", ");
  return `<li><a class="build-combo" href="?tab=combos&combo=${encodeURIComponent(c.id)}">
    <span>${title}</span>${res ? `<span class="build-combo-res">${escapeHtml(res)}</span>` : ""}</a>${extra || ""}</li>`;
}

// Template slots the deck still has to fill ("Persist Creature").
function _comboGapReqs(c) {
  return (c.requires || []).filter((r) => r.missing > 0);
}

// One tap adds every missing piece.
function _comboAddBtn(names) {
  if (!names.length) return "";  // only a generic piece is missing
  const left = names.filter((n) => !_build.deck[n]);
  if (names.length < 2 || left.length === 1) return _addBtn(left[0] || names[0], !left.length);
  return left.length
    ? `<button type="button" class="build-add" data-build-add-combo="${escapeHtml(JSON.stringify(left))}">+ add ${left.length}</button>`
    : `<button type="button" disabled>✓ added</button>`;
}

function _renderComboPanel(present, near) {
  const shown = 3;  // per group; the rest unfold
  present = present || [];
  near = near || [];
  const owned = near.filter((c) => ((c.gap || []).length || _comboGapReqs(c).length)
    && (c.gap || []).every((g) => g.owned)
    && _comboGapReqs(c).every((r) => (r.owned || 0) >= r.missing));
  const buy = near.filter((c) => !owned.includes(c));
  const needOf = (c) => (c.gap || []).map((g) => escapeHtml(g.name)).concat(_comboGapReqs(c).map(_comboReqLabel)).join(", ");
  const nearRow = (c, add) => {
    const gap = (c.gap || []).map((g) => g.name);
    const need = needOf(c);
    const have = (c.in_deck || []).join(", ");
    const title = `<strong>${need}</strong>${have ? ` + ${escapeHtml(have)}` : ""}`;
    return _comboLink(c, title, add ? _comboAddBtn(gap) : "");
  };
  // A filled slot reads as the card filling it; unchecked ones keep the template name.
  const presentTitle = (c) => (c.cards || []).map(escapeHtml).concat((c.requires || []).map((r) =>
    (r.in_deck || []).length ? escapeHtml(r.in_deck.slice(0, r.quantity).join(" + ")) : _comboReqLabel(r))).join(" + ");
  const ul = (rows) => `<ul class="build-combos">${rows.join("")}</ul>`;
  // Combos sharing a key are one decision: the first shows, the rest fold under it.
  const fold = (combos, keyOf, row, more) => {
    const sets = new Map();
    for (const c of combos) {
      const key = keyOf(c);
      sets.set(key, [...(sets.get(key) || []), c]);
    }
    return [...sets].map(([key, [first, ...rest]]) => row(first, true) + (rest.length
      ? `<li><details class="build-combos-more"><summary>${rest.length} more with ${more || key}</summary>${ul(rest.map((c) => row(c, false)))}</details></li>` : ""));
  };
  const byNeed = (combos, add) => fold(combos, needOf, (c, first) => nearRow(c, add && first));
  const group = (label, total, rows) => {
    if (!rows.length) return "";
    const rest = rows.slice(shown);
    return `<h4 class="build-combos-h">${label} · ${total}</h4>${ul(rows.slice(0, shown))}`
      + (rest.length ? `<details class="build-combos-more"><summary>${rest.length} more</summary>${ul(rest)}</details>` : "");
  };
  const html = group("In the deck", present.length,
    fold(present, (c) => (c.results || []).join() || c.id, (c) => _comboLink(c, presentTitle(c)), "the same result"))
    + group("From your collection", owned.length, byNeed(owned, true))
    + group("Missing cards", buy.length, byNeed(buy, false));
  return html ? `<h3>Combos</h3>${html}` : "";
}

// Final step — the turn-7 goldfish test AND the read-only review, merged.
// A build loaded from a saved deck saves back onto it as a new version.
function _buildSaveRowHtml() {
  const name = _build.sourceId ? _build.sourceName
    : _build.commander ? _buildCmdNames().join(" & ") + " (built)" : "New EDH deck";
  const save = _build.sourceId
    ? `<button type="button" id="buildSaveVersion" class="btn btn--primary">Save new version</button>
      <button type="button" id="buildSaveDeck">Save as new deck</button>`
    : `<button type="button" id="buildSaveDeck" class="btn btn--primary">Save as deck</button>`;
  return `<input type="text" id="buildSaveName" placeholder="deck name" value="${escapeHtml(name)}">
      ${save}
      <button type="button" id="buildCopyList">Copy decklist</button>`;
}

const _CUT_FLAG_LABEL = {
  over_max_copies: "extra copies", color_identity: "off colour",
  not_legal: "not legal", no_usable_mana: "no usable mana", no_land_to_find: "finds no land",
  no_spell_to_discount: "discounts nothing",
};
// One signal per deck row: a rule break, else (over 100) the top cut reason
// for just enough ranked cards to cover what the free cuts leave.
function _healthMap(cuts) {
  const out = {};
  if (!cuts) return out;
  for (const f of cuts.flags) out[f.name.toLowerCase()] = { kind: "bad", text: _CUT_FLAG_LABEL[f.reason] || f.reason };
  let left = cuts.over - cuts.flags.reduce((s, f) => s + f.cut, 0);
  for (const c of cuts.ranked) {
    if (left <= 0) break;
    const key = c.name.toLowerCase();
    const top = c.reasons.filter((r) => r.weight > 0).sort((a, b) => b.weight - a.weight)[0];
    if (out[key] || !top) continue;
    out[key] = { kind: "cut", text: top.text };
    left--;
  }
  return out;
}
let _buildHealth = {};

// The kept cards this one competes with: "vs Harrow · staple, Nature's Lore · staple".
function _cutVs(vs) {
  if (!vs || !vs.length) return "";
  return `<span class="cut-vs">${vs.map((v, i) => {
    const id = (_cardMetaCache[v.name.toLowerCase()] || {}).id || "";
    const why = v.why ? ` · ${escapeHtml(v.why)}` : "";
    return `<span class="cut-vs-alt">${i ? "" : "vs "}<span class="cut-vs-name" data-id="${escapeHtml(id)}">${escapeHtml(v.name)}</span>${why}${i < vs.length - 1 ? "," : ""}</span>`;
  }).join(" ")}</span>`;
}
function _cutRow(name, n, chips, vs) {
  const meta = _cardMetaCache[name.toLowerCase()] || {};
  const btn = `<button type="button" class="cut-btn" data-build-cut="${escapeHtml(name)}" data-n="${n}" aria-label="Cut ${escapeHtml(name)}">−${n}</button>`;
  if (_buildPrefs.dlView === "stack") return _stackCard({ id: meta.id, name, imgs: meta.imgs, tags: chips, ctl: btn });
  return `<div class="cut-row" data-id="${escapeHtml(meta.id || "")}" data-preview=""><span class="cut-what"><span class="cut-name">${escapeHtml(name)}</span>${chips}${_cutVs(vs)}</span>
    ${btn}</div>`;
}
// Cut rows follow the deck's List/Stack view; a stack is one pile in rank order.
function _cutRows(rows) {
  return _buildPrefs.dlView === "stack" && rows.length
    ? `<div class="build-stacks cut-stacks"><div class="build-stack">${rows.join("")}</div></div>`
    : rows.join("");
}

// Free cuts, then every ranked card: in any included slot, in no excluded one.
function _cutList(cuts, inc, exc) {
  const cardsOf = (keep) => new Set(cuts.slots.filter((s) => keep.has(s.slot)).flatMap((s) => s.cards));
  const want = inc.size && cardsOf(inc);
  const drop = cardsOf(exc);
  // Lands at or under target are swapped on purpose: only the LAND chip brings them up.
  const land = cuts.slots.find((s) => s.slot === "land");
  if (land && land.count <= land.target && !inc.has("land")) for (const n of land.cards) drop.add(n);
  const list = cuts.ranked.filter((c) => (!want || want.has(c.name)) && !drop.has(c.name));
  const sort = _DL_SORT[_buildPrefs.cutSort];
  if (sort) {
    const meta = (c) => ({ name: c.name, meta: _cardMetaCache[c.name.toLowerCase()] || {} });
    list.sort((a, b) => sort.cmp(meta(a), meta(b)));
  }
  return list;
}
// What one tap cuts: every free cut, then the top of the shown list, down to 100.
function _cutPlan(cuts, list) {
  const plan = cuts.flags.map((f) => [f.name, f.cut]);
  let left = cuts.over - plan.reduce((s, [, n]) => s + n, 0);
  const free = new Set(plan.map(([name]) => name));
  for (const c of list) {
    if (left <= 0) break;
    if (free.has(c.name)) continue;
    plan.push([c.name, 1]);
    left--;
  }
  return plan;
}
const _planCount = (plan) => plan.reduce((s, [, n]) => s + n, 0);
let _buildLastCut = null;  // the last one-tap cut, for Undo; gone on step change
function _cutPanelHtml(cuts, inc, exc, undo) {
  const undoBtn = undo ? `<button type="button" data-build-cut-undo>Undo ${_planCount(undo)} cuts</button>` : "";
  if (!cuts || cuts.over <= 0) {
    const cut = (undo || []).map(([name, n]) => escapeHtml(n > 1 ? `${n} ${name}` : name)).join(", ");
    return `<p class="empty">${cut ? `Cut ${cut}.` : "Nothing to cut."}</p>${undoBtn}`;
  }
  const list = _cutList(cuts, inc, exc);
  const n = _planCount(_cutPlan(cuts, list));
  let html = `<h3 class="build-decklist-head">${cuts.over} to cut${n ? `<button type="button" class="btn btn--primary btn--sm" data-build-cut-all>Cut top ${n}</button>` : ""}${undoBtn}${_dlSortSelect("cutSort")}${_viewToggle("dlView")}</h3>`;
  html += _cutRows(cuts.flags.map((f) =>
    _cutRow(f.name, f.cut, `<span class="cut-why">${escapeHtml(_CUT_FLAG_LABEL[f.reason] || f.reason)}</span>`)));
  html += `<div class="cut-slots">` + cuts.slots.map((s) =>
    `<button type="button" class="chip${s.count > s.target ? "" : " cut-slot-under"}${exc.has(s.slot) ? " not" : ""}" data-build-cut-slot="${s.slot}" aria-pressed="${inc.has(s.slot) || exc.has(s.slot)}">${s.slot === "land" ? "LAND" : roleTags([s.slot])} ${s.count} / ${s.target}</button>`).join("") + `</div>`;
  return html + _cutRows(list.map((c) => _cutRow(c.name, 1, c.reasons.map((r) =>
    `<span class="cut-why${r.weight < 0 ? " keep" : ""}">${escapeHtml(r.text)}</span>`).join(""), c.vs)));
}

const _buildCutInc = new Set();
const _buildCutNot = new Set();
const _TOP_SECTIONS = { favorites: "Favorites", commander: "For your commander", similar: "Like your deck", staples: "Staples" };

let _buildLastTop = null;  // last Top score result, re-rendered on a view switch
function _topSectionsHtml(top) {
  // Favorites lead; the rest follow their best card.
  const lead = (s) => (s.key === "favorites" ? Infinity : s.cards[0].score);
  const sections = ((top && top.sections) || []).filter((s) => s.cards.length).sort((a, b) => lead(b) - lead(a));
  const html = sections.length
    ? sections.map((s) => `<h3>${escapeHtml(_TOP_SECTIONS[s.key] || s.key)}</h3>${_buildCardRows(s.cards)}`).join("")
    : `<p class="empty">Nothing to suggest.</p>`;
  const more = top && top.more ? `<button type="button" class="build-more" data-build-more>More</button>` : "";
  _buildLastCards = sections.flatMap((s) => s.cards);
  return html + more;
}

// Combos one card away: owned and to-buy fetched apart, so neither crowds out the other;
// "Owned only" drops the to-buy half.
const _nearCombo = (decklist, owned, missing = 1) =>
  _buildPost(`/decks/near-combos?missing=${missing}&limit=100&owned=${owned}`, { decklist }).then((b) => b.combos || []).catch(() => []);
async function _nearCombos(decklist) {
  const [owned, buy] = await Promise.all([_nearCombo(decklist, true), _buildPrefs.bsOwned ? [] : _nearCombo(decklist, false)]);
  return owned.concat(buy);
}

// Below bracket 4 one combo is already too many, so none are suggested.
const _combosWanted = () => !_build.bracket || _build.bracket >= 4;
let _buildCmdCombos = { for: null, combos: [] };
// Commander step: the commander's own combos, whose other pieces are all in the collection.
async function _renderCmdCombos() {
  if (!$("#buildCmdCombos")) return;
  const names = _buildCmdNames();
  const key = names.join(" // ");
  if (key && _combosWanted() && _buildCmdCombos.for !== key) {
    const combos = await _nearCombo(["Commander", ...names.map((n) => `1 ${n}`)].join("\n"), true, 2);
    _buildCmdCombos = { for: key, combos };
  }
  const el = $("#buildCmdCombos");
  if (!el || key !== _buildCmdNames().join(" // ")) return;
  const more = "#buildCmdCombos > details", open = $(more) && $(more).open;
  el.innerHTML = key && _combosWanted() ? _renderComboPanel([], _buildCmdCombos.combos) : "";
  if (open && $(more)) $(more).open = true;
}

async function _renderBuildTopStep(body) {
  body.innerHTML = `<div id="buildTopCombos"></div>${_buildSearchPanelHtml(null, true, "top")}`;
  const decklist = _buildDecklist();
  const [present, near] = await Promise.all([
    _buildPost("/decks/combos", { decklist }).catch(() => null),
    _combosWanted() ? _nearCombos(decklist) : [],
    _runBuildSearch(),
  ]);
  const el = $("#buildTopCombos");
  if (el && _build.step === _TOP_STEP) el.innerHTML = _renderComboPanel(present && present.combos, near);
}

let _buildCuts = null;  // what the Cut step shows, so "Cut top N" cuts exactly that
async function _renderBuildCutStep(body) {
  const over = _buildCount() > 100;
  const [cuts] = await Promise.all([over ? _fetchCuts() : null, _ensureCardMeta(Object.keys(_build.deck))]);
  if (cuts) cuts.ranked = cuts.ranked.filter((c) => _themeMatch(c.name));
  _buildCuts = cuts;
  body.innerHTML = _cutPanelHtml(cuts, _buildCutInc, _buildCutNot, _buildLastCut);
}

// Two render phases so the heavy goldfish/combos fetch runs once (on entry)
// while the analysis-driven summary (colour balance, unresolved, ownership)
// repaints cheaply whenever a later analyze lands, via _renderReviewSummary.
async function _renderBuildStep7(body) {
  body.innerHTML = `
    <div class="build-cmd" id="buildSaveRow">${_buildSaveRowHtml()}</div>
    <div id="buildSaveStatus" class="help"></div>
    <div id="buildReviewSummary"></div>
    <div id="buildHand"></div>
    <div id="buildTurn7"><p class="help">Goldfishing…</p></div>`;
  _renderReviewSummary();
  _buildHand = null;  // the deck may have changed since the last hand
  _renderSampleHand();
  const decklist = _buildDecklist();
  const [gf, combos] = await Promise.all([
    _buildPost("/decks/goldfish?turns=7", { decklist, hands: 400, seed: 42 }).catch(() => null),
    _buildPost("/decks/combos", { decklist }).catch(() => null),
    _ensureCmdCard(),
    _buildAnalyze(),  // the land odds need this deck's land count, not a stale one
  ]);
  const t7 = $("#buildTurn7");
  if (!t7) return;  // navigated away while goldfishing
  const lands = (_buildAnalysis && _buildAnalysis.counts && _buildAnalysis.counts.land) || 0;
  const cmdMv = _buildCmdCard ? _buildCmdCard.cmc : 0;
  const mana = (gf && gf.avg_mana_by_turn) || [];
  t7.innerHTML = `
    <h3>Lands in opening hand</h3>${_renderLandOdds(_buildLibrary().length, lands)}
    ${mana.length ? `<h3>Mana by turn${cmdMv ? ` · commander at ${cmdMv}` : ""}</h3>
      ${_miniBars(mana.map((m, i) => ({ label: `T${i + 1}`, value: m, text: m.toFixed(1) })), "Mana by turn", cmdMv)}` : ""}
    ${_renderComboPanel(combos && combos.combos, [])}`;
}

// P(k lands in an n-card hand), k = 0..n, from `size` cards holding `lands` lands.
function _landOdds(size, lands, n = 7) {
  const comb = (a, b) => {
    if (b < 0 || b > a) return 0;
    let r = 1;
    for (let i = 1; i <= b; i++) r = (r * (a - b + i)) / i;
    return r;
  };
  const all = comb(size, n);
  return Array.from({ length: n + 1 }, (_, k) => (all ? (comb(lands, k) * comb(size - lands, n - k)) / all : 0));
}

function _renderLandOdds(size, lands) {
  return _miniBars(_landOdds(size, lands).map((p, k) => ({
    label: String(k), value: p, text: `${Math.round(p * 100)}%`, muted: k < 2 || k > 4,
  })), "Lands in opening hand");
}

// Column chart in the curve's style; `mark` draws a dashed level across it.
function _miniBars(cols, label, mark) {
  const max = Math.max(1e-9, mark || 0, ...cols.map((c) => c.value));
  const pct = (v) => Math.round((v / max) * 100);
  const line = mark ? `<div class="deck-curve-target" style="bottom: ${pct(mark)}%"></div>` : "";
  return `<div class="deck-curve" aria-label="${escapeHtml(label)}">${cols.map((c) => `<div class="deck-curve-col">
      <span class="deck-curve-count">${escapeHtml(c.text)}</span>
      <div class="deck-curve-track">${line}<div class="deck-curve-bar${c.muted ? " is-muted" : ""}" style="height: ${pct(c.value)}%"></div></div>
      <span class="deck-curve-label">${escapeHtml(c.label)}</span></div>`).join("")}</div>`;
}

let _buildHand = null;  // { library: shuffled names, drawn: cards shown }
function _buildLibrary() {
  const lib = [];
  for (const [name, qty] of Object.entries(_build.deck)) for (let i = 0; i < qty; i++) lib.push(name);
  return lib;
}
function _shuffled(list, rng = Math.random) {
  const a = list.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}
function _newHand(rng) {
  _buildHand = { library: _shuffled(_buildLibrary(), rng), drawn: 7 };
}
async function _renderSampleHand() {
  if (!$("#buildHand")) return;
  if (!_buildHand) _newHand();
  const hand = _buildHand.library.slice(0, _buildHand.drawn);
  await _ensureCardMeta(hand, true);
  const el = $("#buildHand");
  if (!el) return;
  const meta = (n) => _cardMetaCache[n.toLowerCase()] || {};
  const lands = hand.filter((n) => _isLandType(meta(n).type_line)).length;
  const front = (n) => (meta(n).imgs || [])[0];
  const card = (n) => (front(n)
    ? `<img src="${escapeHtml(front(n))}" alt="${escapeHtml(n)}" loading="lazy">`
    : `<span class="build-hand-name">${escapeHtml(n)}</span>`);
  el.innerHTML = `<h3>Sample hand · ${plural(lands, "land")}</h3>
    <div class="build-hand">${hand.map(card).join("")}</div>
    <div class="build-cmd">
      <button type="button" data-build-hand="new">New hand</button>
      <button type="button" data-build-hand="draw"${_buildHand.drawn >= _buildHand.library.length ? " disabled" : ""}>Draw</button>
    </div>`;
}

// A few missing cards are named; a long list stays a number.
function _missingText(total, missing) {
  return missing.length && missing.length <= 3 ? `missing ${missing.map((m) => escapeHtml(m.name)).join(", ")}` : `${total} missing`;
}
function _missingDecklist(missing) {
  return missing.map((m) => `${m.qty_missing} ${m.name}`).join("\n");
}
let _buildFinishCost = { key: null, text: "" };
async function _renderFinishCost(missing) {
  const key = _missingDecklist(missing || []);
  if (key && _buildFinishCost.key !== key) {
    const res = await _buildPost("/decks/price", { decklist: key }).catch(() => null);
    _buildFinishCost = { key, text: res ? ` · ${formatUsd(res.total_usd)} to complete` : "" };
  }
  const el = $("#buildFinishCost");
  if (el) el.textContent = key ? _buildFinishCost.text : "";
}

// Analysis-driven half of the review: colour balance, unresolved names, and
// inventory coverage. The colour bars are the ones step 6 draws, so the two steps agree.
// Idempotent, so it can repaint on its own when a debounced analyze lands.
async function _renderReviewSummary() {
  const el = $("#buildReviewSummary");
  if (!el) return;
  const a = _buildAnalysis;
  if (!a) { el.innerHTML = _buildCount() ? "" : `<p class="empty">Add cards first — nothing to review yet.</p>`; return; }
  const unresolved = (a.unresolved || []).length
    ? `<div class="build-review-block"><h3>Unresolved (${a.unresolved.length})</h3>
        <p class="help">These names didn't resolve to a card — fix the spelling in an earlier step.</p>
        <ul class="build-unresolved">${a.unresolved.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul></div>`
    : "";
  const inv = a.inventory_summary;
  const invBlock = inv
    ? `<div class="build-review-block"><h3>Ownership</h3>
        <p class="help">${inv.owned_cards_in_deck} / ${plural(inv.total_cards_in_deck, "card")} owned (${formatPct(inv.coverage_pct)}) · ${_missingText(inv.total_missing_count, a.missing_cards || [])}${inv.missing_on_wishlist ? ` · ${inv.missing_on_wishlist} on wishlist` : ""}${_hubBuildCount()}<span id="buildFinishCost"></span></p></div>`
    : "";
  const lands = (a.counts && a.counts.land) || 0;
  // Same inputs as step 6: await the glyph fetch, then the mana-source tally.
  await symbolsReady;
  const sources = _colourless() ? null : await _buildManaSources();
  const el2 = $("#buildReviewSummary");
  if (!el2) return;  // navigated away while tallying sources
  el2.innerHTML = `
    ${sources ? `<div class="build-review-block"><h3>Colour balance</h3>
      <p class="help">Mana base: <strong>${lands}</strong> / ${_buildLandTarget()} lands.</p>
      ${_renderColourBars(a.pips || {}, sources)}</div>` : ""}
    ${unresolved}
    ${invBlock}`;
  _renderFinishCost(a.missing_cards);
}

// Toggle which slot splits the decklist on the review step. The chip's active
// state lives in the scoreboard and the split itself in the decklist panel, so
// re-render both. (On non-review steps the panel dims by the step's own slot;
// nothing here to toggle.)
function _highlightDeckSlot(label) {
  _buildActiveSlot = _buildActiveSlot === label ? null : label;
  _renderBuildScoreboard();
  _renderDeckPanel();
}

// Which slot(s) the decklist panel should key off for the current step: the
// step's own focus slot on the build steps (so the sidebar dims everything
// that isn't the slot being worked), the clicked slot on the review step, or
// null where the step has no single focus (commander, keyword analysis).
function _panelFocusSlots() {
  const s = _build.step;
  if (s === _REVIEW_STEP) return _buildActiveSlot ? [_buildActiveSlot] : null;
  if (BUILD_STEP_SLOTS[s]) return BUILD_STEP_SLOTS[s];
  if (s === _LAND_STEP) return ["land"];
  return null;
}

// A card fills a focus set if it carries one of the labels and isn't a land
// (mirrors the tally's land-exclusion, so the lit set matches the counts) —
// except the land focus, which matches lands.
function _cardFillsSlots(nameLower, slots, byName) {
  const c = byName[nameLower];
  if (!c || !slots) return false;
  if (slots.includes("land")) return !!c.is_land;
  return !c.is_land && (c.predicted_labels || []).some((l) => slots.includes(l));
}

// Recategorise a card by dropping it on a slot: ADD the slot to the card's
// existing labels rather than replace them, so a card that fills two slots
// keeps both. `plan` is the classifier's residue label — mutually exclusive
// with the functional slots — so adding a functional label drops plan, and
// dropping onto plan resets the card to plan-only. Then re-tally so the
// scoreboard + split reflect the change. Same override as the card-detail
// editor (PUT /cards/:id/labels).
async function _recategoriseCard(cardId, label) {
  const cur = ((_buildAnalysis && _buildAnalysis.cards) || [])
    .find((c) => c.id === cardId)?.predicted_labels || [];
  if (cur.includes(label)) return;  // drop only ever adds a role
  try {
    await putCardLabels(cardId, window.bibliohelpers.toggleRole(cur, label));
    await _buildAnalyze();
  } catch (err) {
    showBanner(`Recategorise failed: ${err.message || "network"}`);
  }
}

// Drag a decklist row onto a slot chip (review step) to move that card into
// the slot. `land` is not a drop target — lands are typed by type_line, not
// labels, so a label can't make a card count as land.
let _dragCardId = null;
const _isDropSlot = (el) => {
  const s = el && el.closest("[data-build-slot]");
  return s && s.dataset.buildSlot !== "land" ? s : null;
};
buildPaneEl.addEventListener("dragstart", (e) => {
  const row = e.target.closest(".build-dl-row[draggable], .build-stack-card[draggable]");
  _dragCardId = row && row.dataset.id ? row.dataset.id : null;
  if (_dragCardId && e.dataTransfer) {
    e.dataTransfer.effectAllowed = "move";
    try { e.dataTransfer.setData("text/plain", _dragCardId); } catch (_e) { /* ignore */ }
  }
});
buildPaneEl.addEventListener("dragover", (e) => {
  const slot = _isDropSlot(e.target);
  if (!slot || !_dragCardId) return;
  e.preventDefault();  // required to make the chip a valid drop target
  if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
  slot.classList.add("drag-over");
});
buildPaneEl.addEventListener("dragleave", (e) => {
  const slot = _isDropSlot(e.target);
  if (slot && !slot.contains(e.relatedTarget)) slot.classList.remove("drag-over");
});
buildPaneEl.addEventListener("drop", async (e) => {
  const slot = _isDropSlot(e.target);
  if (!slot) return;
  e.preventDefault();
  slot.classList.remove("drag-over");
  const id = _dragCardId
    || (e.dataTransfer ? e.dataTransfer.getData("text/plain") : "");
  _dragCardId = null;
  if (id) await _recategoriseCard(id, slot.dataset.buildSlot);
});

// Role editor: one popover for the whole tab. Every toggle saves at once
// (a global override, same as the card-detail editor) and re-tallies.
const _rolePop = document.createElement("div");
_rolePop.className = "role-pop";
_rolePop.hidden = true;
document.body.appendChild(_rolePop);
let _rolePopFor = null;
let _rolePopCard = null;  // fresh /cards/:id payload: auto verdict + override flag

function _renderRolePop(roles) {
  const c = _rolePopCard;
  const auto = c ? window.bibliohelpers.autoRoles(c.label_scores) : [];
  const same = window.bibliohelpers.sameRoles(roles, auto);
  _rolePop.innerHTML = PRED_LABELS.map((l) =>
    `<button type="button" class="role-tag role-opt pred-${l}${auto.includes(l) ? " is-auto" : ""}" data-role="${l}" aria-pressed="${roles.includes(l)}">${l.replace(/_/g, " ")}</button>`
  ).join("") + (c && c.labels_overridden
    ? `<button type="button" class="btn btn--ghost btn--sm" data-role-reset>${same ? "✎ matches auto · reset" : "Reset to auto"}</button>`
    : "");
}
function _openRolePop(btn) {
  const id = btn.dataset.roleEdit;
  _rolePopFor = id;
  _rolePopCard = null;
  const roles = (btn.dataset.roles || "").split(",").filter(Boolean);
  _renderRolePop(roles);
  _rolePop.dataset.roles = roles.join(",");
  _rolePop.hidden = false;
  const r = btn.getBoundingClientRect();
  const w = _rolePop.offsetWidth;
  _rolePop.style.left = `${Math.max(16, Math.min(r.left, window.innerWidth - w - 16))}px`;
  const below = r.bottom + 6;
  _rolePop.style.top = `${below + _rolePop.offsetHeight > window.innerHeight ? Math.max(16, r.top - _rolePop.offsetHeight - 6) : below}px`;
  const first = _rolePop.querySelector("button");
  if (first) first.focus();
  // Search/decklist payloads lack the override flag, so fetch the card once.
  api(`/cards/${encodeURIComponent(id)}`).then((card) => {
    if (_rolePopFor !== id) return;
    _rolePopCard = card;
    const focused = _rolePop.contains(document.activeElement) ? document.activeElement.dataset.role : null;
    _renderRolePop((_rolePop.dataset.roles || "").split(",").filter(Boolean));
    const back = focused && _rolePop.querySelector(`[data-role="${focused}"]`);
    if (back) back.focus();
  }).catch(() => { /* popover still works without the auto marker */ });
}
function _closeRolePop() {
  _rolePop.hidden = true;
  _rolePopFor = null;
}
async function _setRoles(id, labels) {
  try {
    const card = await putCardLabels(id, labels);
    const now = card.predicted_labels || [];
    for (const c of _buildLastCards) if (c.id === id) c.predicted_labels = now;
    for (const b of buildPaneEl.querySelectorAll(`[data-role-edit="${CSS.escape(id)}"]`)) b.outerHTML = _roleEdit(id, now);
    if (_rolePopFor === id) { _rolePopCard = card; _renderRolePop(now); _rolePop.dataset.roles = now.join(","); }
    _scheduleBuildAnalyze();
  } catch (err) {
    showBanner(`Role update failed: ${err.message || "network"}`);
  }
}
_rolePop.addEventListener("click", async (e) => {
  const id = _rolePopFor;
  if (!id) return;
  const cur = (_rolePop.dataset.roles || "").split(",").filter(Boolean);
  const opt = e.target.closest("[data-role]");
  if (opt) { await _setRoles(id, window.bibliohelpers.toggleRole(cur, opt.dataset.role)); return; }
  if (e.target.closest("[data-role-reset]")) await _setRoles(id, null);
});
document.addEventListener("click", (e) => {
  if (!_rolePop.hidden && !_rolePop.contains(e.target) && !e.target.closest("[data-role-edit]")) _closeRolePop();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !_rolePop.hidden) _closeRolePop();
});

buildPaneEl.addEventListener("change", async (e) => {
  if (e.target.matches("[data-build-dl-sort], [data-build-cut-sort]")) {
    _buildPrefs[e.target.matches("[data-build-cut-sort]") ? "cutSort" : "dlSort"] = e.target.value;
    _saveBuildPrefs();
    await _renderDeckPanel();
    if (_build.step === _CUT_STEP) await _renderBuildStep();
    return;
  }
  const id = e.target.id;
  if (id === "buildBracket") {
    _build.bracket = Number(e.target.value) || null;
    _saveBuild();
    _renderBuildScoreboard();
    await Promise.all([_renderCmdCombos(), _runBuildSearch()]);
    return;
  }
  if (!(id in _BUILD_PREF_DEFAULTS)) return;
  _buildPrefs[id] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
  _saveBuildPrefs();
  if (id === "bsSlot") _dropAutoFacets();
  if (_buildLandDry.size) {  // another filter may fill a kind that was empty
    _buildLandDry.clear();
    if (_buildLandAuto) _repickLandGap();
  }
  if (id.startsWith("bs")) await _runBuildSearch();
});
// One delegated listener for the whole wizard.
buildPaneEl.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.defaultPrevented) return;  // the suggestion list took it
  if (e.target.id === "bsQ") { e.preventDefault(); _runBuildSearch(); }
  if (e.target.id === "buildCmdColors") { e.preventDefault(); $("#buildSuggestCmd").click(); }
  if (e.target.id === "buildCmdInput") _setCommander(e.target.value);
  if (e.target.id === "buildPartnerInput") _setPartner(e.target.value);
  if (e.target.id === "buildThemeQ") { e.preventDefault(); _pickTheme(e.target); }
});
// Find a theme: any keyword or oracle tag, tags matched anywhere in its name. Picking one, or Enter, adds it.
async function _findThemes(v) {
  const [tags, keywords] = await Promise.all([`/tags?q=${encodeURIComponent(v)}&distinct=true&limit=15`,
    `/keywords?prefix=${encodeURIComponent(v)}&limit=5`].map((url) => api(url).then((r) => r.data || [], () => [])));
  const tagged = new Set(tags.map((t) => t.slug.replace(/-/g, " ")));
  return [..._PLAIN_THEMES.filter((t) => t.includes(v.toLowerCase())).map((slug) => ({ slug })),
    ...keywords.map((k) => ({ slug: k.keyword.toLowerCase(), count: k.count })).filter((k) => !tagged.has(k.slug)), ...tags];
}
async function _pickTheme(input) {
  const v = input.value.trim();
  if (!v) return;
  clearTimeout(_buildThemeTimer);
  const words = (s) => s.toLowerCase().replace(/^typal-/, "").replace(/-/g, " ");
  const found = await _findThemes(v);
  const pick = found.find((t) => words(t.slug) === words(v)) || found[0];
  if (!pick) { input.setCustomValidity(`No theme called “${v}”`); input.reportValidity(); return; }
  input.value = "";
  $("#buildThemeList").innerHTML = "";
  await _addTheme(pick.slug);
}
let _buildThemeTimer = null;
let _buildSearchTimer = null;
buildPaneEl.addEventListener("input", (e) => {
  if (e.target.id === "bsQ") {
    _dropAutoFacets();
    clearTimeout(_buildSearchTimer);
    _buildSearchTimer = setTimeout(_runBuildSearch, 400);
  }
  if (e.target.id !== "buildThemeQ") return;
  e.target.setCustomValidity("");
  const v = e.target.value.trim();
  const list = $("#buildThemeList");
  if (Array.from(list.options).some((o) => o.value === v)) {
    e.target.value = "";
    list.innerHTML = "";
    _addTheme(v);
    return;
  }
  clearTimeout(_buildThemeTimer);
  if (v.length < 2) return;
  _buildThemeTimer = setTimeout(async () => {
    list.innerHTML = (await _findThemes(v)).map((t) =>
      `<option value="${escapeHtml(t.slug)}"${t.count ? ` label="${plural(t.count, "card")}"` : ""}></option>`).join("");
  }, 200);
});
buildPaneEl.addEventListener("click", async (e) => {
  const tools = e.target.closest("#bsToolsBtn");
  if (tools) { tools.setAttribute("aria-expanded", String(tools.getAttribute("aria-expanded") !== "true")); return; }
  const named = e.target.closest(".build-dl-name, .cut-name, .cut-vs-name");
  const namedId = named && named.closest("[data-id]")?.dataset.id;
  if (namedId) { openCardDialog(namedId); return; }
  const roleBtn = e.target.closest("[data-role-edit]");
  if (roleBtn) { _openRolePop(roleBtn); return; }
  const facet = e.target.closest("[data-land-facet]");
  if (facet) {
    const f = facet.dataset.landFacet;
    // A pick of ours clears on the first tap; only the user's own go on to exclude.
    if (!_buildLandAuto || !_buildLandSel.delete(f)) _cycleSel(_buildLandSel, _buildLandNot, f);
    _buildLandAuto = false;
    facet.outerHTML = _landFacetChip(f);
    await _runBuildSearch();
    return;
  }
  const flip = e.target.closest("[data-build-flip]");
  if (flip) {
    const img = flip.closest(".build-stack-card").querySelector("img");
    [img.src, img.dataset.back] = [img.dataset.back, img.getAttribute("src")];
    return;
  }
  const view = e.target.closest("[data-build-view]");
  if (view) {
    const key = view.dataset.buildView;
    _buildPrefs[key] = view.dataset.v;
    _saveBuildPrefs();
    for (const b of buildPaneEl.querySelectorAll(`[data-build-view="${key}"]`)) b.setAttribute("aria-pressed", String(b.dataset.v === view.dataset.v));
    if (key === "dlView") {
      await _renderDeckPanel();
      if (_build.step === _CUT_STEP) await _renderBuildStep();
    } else {
      if ($("#bsResults") && _buildLastTop) $("#bsResults").innerHTML = _topSectionsHtml(_buildLastTop);
      else if ($("#bsResults") && _buildSearchAll.length) $("#bsResults").innerHTML = _searchRowsHtml();
    }
    return;
  }
  // Add/remove swap the clicked button IN PLACE (not a full step re-render)
  // so a search/suggest list survives adding several cards from it; the
  // scoreboard refreshes via the debounced analyze inside _buildAdd/Remove.
  const combo = e.target.closest("[data-build-add-combo]");
  if (combo) {
    for (const nm of JSON.parse(combo.dataset.buildAddCombo)) if (!_build.deck[nm] && await _buildAdd(nm)) _syncAddBtns(nm);
    await _renderCmdCombos();
    return;
  }
  const add = e.target.closest("[data-build-add]");
  if (add) {
    const nm = add.dataset.buildAdd;
    if (!(await _buildAdd(nm))) return;
    const row = add.closest("[data-id]");
    const swap = row && row.querySelector("[data-build-swap]");
    if (swap) swap.remove();
    _syncAddBtns(nm);
    if ($("#bsResults") && !$("#bsResults").querySelector("[data-build-add]")) await _runBuildSearch();
    await _renderCmdCombos();
    return;
  }
  const rm = e.target.closest("[data-build-remove]");
  if (rm) {
    const nm = rm.dataset.buildRemove;
    _buildRemove(nm);
    _syncAddBtns(nm);
    return;
  }
  // Step 6: pip-weighted basic fill, per-basic decrement, and swap-in.
  if (e.target.closest("#buildFillBasics")) {
    const alloc = _pipBasicAllocation(_basicsNeed());
    for (const n of Object.keys(alloc)) _build.deck[n] = (_build.deck[n] || 0) + alloc[n];
    _saveBuild();
    await _renderBuildStep();
    return;
  }
  const handBtn = e.target.closest("[data-build-hand]");
  if (handBtn) {
    if (handBtn.dataset.buildHand === "draw" && _buildHand) _buildHand.drawn += 1;
    else _newHand();
    await _renderSampleHand();
    return;
  }
  const cutSlot = e.target.closest("[data-build-cut-slot]");
  if (cutSlot) {
    const v = cutSlot.dataset.buildCutSlot;
    _cycleSel(_buildCutInc, _buildCutNot, v);
    await _renderBuildStep();
    return;
  }
  if (e.target.closest("[data-build-cut-all]")) {
    _buildLastCut = _cutPlan(_buildCuts, _cutList(_buildCuts, _buildCutInc, _buildCutNot));
    for (const [name, n] of _buildLastCut) for (let i = 0; i < n; i++) _buildRemoveOne(name);
    await _renderBuildStep();
    return;
  }
  if (e.target.closest("[data-build-cut-undo]")) {
    for (const [name, n] of _buildLastCut) _build.deck[name] = (_build.deck[name] || 0) + n;
    _buildLastCut = null;
    _saveBuild();
    _scheduleBuildAnalyze();
    await _renderBuildStep();
    return;
  }
  const cut = e.target.closest("[data-build-cut]");
  if (cut) {
    for (let i = 0; i < Number(cut.dataset.n); i++) _buildRemoveOne(cut.dataset.buildCut);
    await _renderBuildStep();
    return;
  }
  const bm = e.target.closest("[data-build-basic-minus]");
  if (bm) { _buildRemoveOne(bm.dataset.buildBasicMinus); await _renderBuildStep(); return; }
  const bp = e.target.closest("[data-build-basic-plus]");
  if (bp) {
    const n = bp.dataset.buildBasicPlus;
    _build.deck[n] = (_build.deck[n] || 0) + 1;
    _saveBuild();
    _scheduleBuildAnalyze();
    await _renderBuildStep();
    return;
  }
  const sw = e.target.closest("[data-build-swap]");
  if (sw) {
    const nm = sw.dataset.buildSwap;
    const victim = await _buildSwapIn(nm, sw.dataset.buildSwapProduces || "");
    if (victim === false) return;
    await _renderBuildStep();
    const note = $("#buildSwapNote");
    if (note) {
      note.textContent = victim
        ? `Swapped in ${nm} — removed 1 ${victim}.`
        : `Added ${nm} — no basic left to remove (deck is now ${_buildCount()}).`;
    }
    return;
  }

  if (e.target.closest("[data-build-score]")) { _buildScoreOpen = !_buildScoreOpen; _renderBuildScoreboard(); return; }
  // Step 8 review — clicking a scoreboard slot lights its cards in the decklist.
  const slot = e.target.closest("[data-build-slot]");
  if (slot) { _highlightDeckSlot(slot.dataset.buildSlot); return; }

  const goto = e.target.closest("[data-build-goto]");
  if (goto) { _build.step = parseInt(goto.dataset.buildGoto, 10); _saveBuild(); _renderBuild(); return; }
  if (e.target.closest("#buildBack")) { _build.step = Math.max(1, _build.step - 1); _saveBuild(); _renderBuild(); return; }
  if (e.target.closest("#buildNext")) { _build.step = Math.min(BUILD_STEPS.length, _build.step + 1); _saveBuild(); _renderBuild(); return; }
  if (e.target.closest("#buildReset")) {
    if (!window.confirm("Discard this build and start over?")) return;
    _resetBuild();
    _saveBuild(); _renderBuild(); return;
  }

  if (e.target.closest("#buildSuggestCmd")) {
    const colors = ($("#buildCmdColors").value || "").trim();
    const qs = `?limit=10&owned=${$("#buildCmdOwned").checked}${colors ? `&exact=true&colors=${encodeURIComponent(colors)}` : ""}`;
    const out = $("#buildCmdSuggest");
    try {
      const [res] = await Promise.all([api(`/commanders/suggest${qs}`), symbolsReady]);
      if (!(res.data || []).length) { out.innerHTML = `<p class="empty">No commanders found.</p>`; return; }
      out.innerHTML = `<ul class="build-cards">${res.data.map((c) =>
        `<li data-id="${escapeHtml(c.id)}" data-preview=""><span class="build-card-name">${escapeHtml(c.name)}${_ownedBadge(c.oracle_id)}</span>${_hubWhereTag(c.oracle_id)}
          <span class="help">${renderSymbols((c.color_identity || []).map((x) => `{${x}}`).join("") || "{C}")} · ${escapeHtml(c.type_line || "")}</span>
          <button type="button" class="build-add" data-build-use-cmd="${escapeHtml(c.name)}">use</button></li>`).join("")}</ul>`;
    } catch (err) { out.innerHTML = `<p class="empty">${escapeHtml(err.message || "error")}</p>`; }
    return;
  }
  const useCmd = e.target.closest("[data-build-use-cmd]");
  if (useCmd) {
    await _setCommander(useCmd.dataset.buildUseCmd);
    return;
  }
  if (e.target.closest("#buildLoadPaste")) {
    const txt = ($("#buildPaste").value || "").trim();
    if (!txt) return;
    _build.deck = _parseListToDeck(txt);
    const cmds = _listCommanders(txt);
    if (cmds.length) {
      _build.commander = cmds[0]; _build.partner = cmds[1] || "";
      _buildCmdCard = null; _buildPartnerCard = null;
      _resetFocus();
    }
    _pullCommanderFromDeck();
    _saveBuild(); _scheduleBuildAnalyze(); _renderBuildStep(); return;
  }
  const drift = e.target.closest("[data-build-drift]");
  if (drift && _buildDriftDeck) {
    const d = _buildDriftDeck;
    if (drift.dataset.buildDrift === "load") { await _loadSavedDeck(d.id, false); return; }
    if (_build.sourceId) _build.sourceVersion = d.version; else _build.driftSeen = d.id;
    _showDrift(null);
    _saveBuild();
    return;
  }
  if (e.target.closest("#buildLoadDeckBtn")) {
    await _loadSavedDeck($("#buildLoadDeck") && $("#buildLoadDeck").value);
    return;
  }

  const roleChip = e.target.closest("[data-build-role]");
  if (roleChip) {
    roleChip.className = `chip build-otag${_cycleSel(_buildRoleSel, _buildRoleNot, roleChip.dataset.buildRole)}`;
    await _runBuildSearch();
    return;
  }

  const typeChip = e.target.closest("[data-build-type]");
  if (typeChip) {
    const t = typeChip.dataset.buildType;
    typeChip.className = `chip build-otag${_cycleSel(_buildTypeSel, _buildTypeNot, t)}`;
    await _runBuildSearch();
    return;
  }

const themeAdd = e.target.closest("[data-build-theme-add]");
  if (themeAdd) { await _addTheme(themeAdd.dataset.buildThemeAdd); return; }
  const themeRm = e.target.closest("[data-build-theme-rm]");
  if (themeRm) { await _setThemes(_themes().filter((t) => t !== themeRm.dataset.buildThemeRm)); return; }
  const otag = e.target.closest("[data-build-otag]");
  if (otag) {
    otag.parentElement.className = `chip build-theme${_cycleSel(_buildOtagSel, _buildOtagNot, otag.dataset.buildOtag)}`;
    await _renderDeckPanel();
    if (_build.step === _CUT_STEP) await _renderBuildStep();
    else await _runBuildSearch();
    return;
  }

  if (e.target.closest("#buildCopyList")) {
    try { await navigator.clipboard.writeText(_buildDecklist()); $("#buildSaveStatus").textContent = "Copied."; }
    catch (_e) { $("#buildSaveStatus").textContent = "Copy failed — select the text manually."; }
    return;
  }
  if (e.target.closest("[data-build-more]")) {
    if ($("#bsResults") && _buildLastTop) { await _runBuildSearch(_TOP_LIMITS[1]); return; }
    _buildShown += _BUILD_PAGE;
    while (_buildSearchNext && _buildSearchAll.length < _buildShown) {
      const cards = await _buildSearchNext().catch(() => null);
      if (!cards) break;
      _buildSearchAll.push(...cards);
    }
    if ($("#bsResults")) $("#bsResults").innerHTML = _searchRowsHtml();
    return;
  }
  const openDeck = e.target.closest("[data-open-deck]");
  if (openDeck) {
    e.preventDefault();
    _setTab("decks");
    await _loadDeck(openDeck.dataset.openDeck);
    return;
  }
  const hubUpdate = e.target.closest("[data-hub-update]");
  if (hubUpdate) { await _hubEdit({ add: [hubUpdate.dataset.hubUpdate] }); return; }
  if (e.target.closest("#buildSaveDeck")) {
    const name = ($("#buildSaveName").value || "New EDH deck").trim();
    const st = $("#buildSaveStatus");
    const dup = !_build.sourceId && await _buildDrift();
    if (dup && !window.confirm(`"${dup.name}" already has this commander. Save another deck anyway?`)) return;
    try {
      const deck = await _buildPost("/decks", { ..._buildDeckBody(name), format: "commander" });
      _build.sourceId = deck.id; _build.sourceName = deck.name; _build.sourceVersion = deck.version;
      _build.savedAs = _buildAsSaved();
      _showDrift(null);
      _saveBuild();
      $("#buildSaveRow").innerHTML = _buildSaveRowHtml();
      st.innerHTML = `Saved as <a href="?tab=decks&amp;deck=${encodeURIComponent(deck.id)}" data-open-deck="${escapeHtml(deck.id)}">${escapeHtml(deck.name)}</a>. ${_hubAddButton(deck.id)}`;
    } catch (err) { st.textContent = "Save failed: " + (err.message || "error"); }
    return;
  }
  if (e.target.closest("#buildSaveVersion")) {
    const name = ($("#buildSaveName").value || _build.sourceName).trim();
    const st = $("#buildSaveStatus");
    const newer = await _buildDrift();
    if (!_build.sourceId) {
      $("#buildSaveRow").innerHTML = _buildSaveRowHtml();
      $("#buildSaveName").value = name;
      st.textContent = "This deck was deleted. Save it as a new one.";
      return;
    }
    if (newer && !window.confirm(`"${newer.name}" has v${newer.version}, saved after this draft. Save over it anyway?`)) return;
    try {
      const deck = await _deckApiSend(`/decks/${encodeURIComponent(_build.sourceId)}`, "PATCH",
        _buildDeckBody(name));
      _build.sourceName = deck.name; _build.sourceVersion = deck.version;
      _build.savedAs = _buildAsSaved();
      _showDrift(null);
      _saveBuild();
      st.innerHTML = `Saved a new version of <strong>${escapeHtml(deck.name)}</strong>. ${await _hubUpdateButton(deck.id)}`;
    } catch (err) { st.textContent = "Save failed: " + (err.message || "error"); }
    return;
  }
});

_bootFromUrl();
