// -------- Hub: decks that share cards (docs/design/hub.md) --------

const hubListEl = $("#hubList");
const hubDetailEl = $("#hubDetail");
const hubSwapBarEl = $("#hubSwapBar");
const hubSwapListEl = $("#hubSwapList");
const hubCardsListEl = $("#hubCardsList");
const hubAddDialogEl = $("#hubAddDialog");
const hubMarkDialogEl = $("#hubMarkDialog");
const hubQEl = $("#hubQ");
const hubSortEl = $("#hubSort");
const hubSortDirEl = $("#hubSortDir");
const HUB_STROKES = ["|", "—", "(", ")"];
const HUB_SECTIONS = { here: "In the deck", away: "Not in the deck", shared: "Shared", solo: "Solo", missing: "Missing" };
const HUB_FACE_KEY = "bx.hubFace.v1";

let _hubData = null;
let _hubDraft = null;
let _hubPool = null; // GET /hub as the deck builder last loaded it
let _hubPoolNames = {};
let _hubSwap = null;
let _hubView = "main"; // Pools menu: "main" or "switch"
let _hubDeck = null; // selected deck id, or "pool"
let _hubArgs = { from: null, to: null };
let _hubFilter = { deck: "", section: "" };
let _hubTodoOn = false;
let _hubMatch = null; // oracle ids the server matched, when the text is search syntax
const _hubCrossed = new Set(); // rows of the Switch list crossed out: only on this screen, never saved
let _hubPick = null; // { id, copy } shown in the card detail
let _hubList = []; // { id, copy, move } of the cards listed, in order, for previous and next
const HUB_PAGE_SIZE = 50;
let _hubPage = 1;
let _hubPageFor = ""; // the filter and sort that page belongs to
let _hubSwitchCounts = new Map(); // "from>to" -> cards that move
const _hubGroupTicked = new Map(); // group id -> keys its checkbox ticked
let _hubSeq = 0;
let _hubRead = ""; // the answers on screen, to leave it alone when nothing changed
let _hubReturned = 0;
let _hubMatchSeq = 0;
let _hubMatchTimer = 0;
let _hubChain = Promise.resolve();
let _hubFace = "outline";
const _hubLookups = new Map();
try {
  if (localStorage.getItem(HUB_FACE_KEY) === "image") _hubFace = "image";
} catch (_e) { /* private mode */ }

// ---- pure helpers (tests/test_web_hub.py) ----

// Centre of spot 1..56 on a 65x90 card, clockwise from top centre (generate.py SPOTS).
function _hubSpotXY(spot) {
  const x = (i) => 62.1 - i * 5.92;
  const y = (j) => 2.25 + j * 4.75;
  const k = spot - 1;
  if (k < 5) return [x(5 - k), y(0)];
  if (k < 23) return [x(0), y(k - 5)];
  if (k < 33) return [x(k - 23), y(18)];
  if (k < 51) return [x(10), y(18 - (k - 33))];
  return [x(10 - (k - 51)), y(0)];
}

// The stencil's strokes in mm (generate.py symbol()): the half circles flank the cross.
function _hubStencilPath(stroke) {
  return {
    "|": "M0 -1.4V1.4", "—": "M-2.05 0H2.05",
    "(": "M-1.5 -1.4A2.05 2.05 0 0 0 -1.5 1.4", ")": "M1.5 -1.4A2.05 2.05 0 0 1 1.5 1.4",
  }[stroke] || "";
}

function _hubHex(hex) {
  return /^#[0-9a-f]{6}$/i.test(hex) ? hex : "#888888";
}

// A mark as a tag in its pen's colour, where Collection rows have role tags.
function _hubChip(deck, named = false, inked = true, extra = "") {
  return `<span class="role-tag hub-tag${inked ? "" : " no-ink"}${extra}" style="--ink:${_hubHex(deck.colour.hex)}">${deck.spot} ${deck.stroke}`
    + `<span${named ? "" : ` class="visually-hidden"`}> ${escapeHtml(deck.colour.name)}</span></span>`;
}

function _hubPlace(where, names) {
  if (where.place === "solo") return `Solo · ${names[where.deck_id] || "deck"}`;
  return where.place === "shared" ? "Shared" : "Collection";
}

// Where a card is and where it goes. A ready deck's cards are in that deck.
function _hubMove(from, to, item, names) {
  const at = (deck, where) => (deck ? `Ready · ${names[deck] || "deck"}` : _hubPlace(where, names));
  const ends = [at(item.ready_decks[0], from), at(item.to_ready, to)];
  return ends[0] === ends[1] ? ends[0] : ends.join(" → ");
}

function _hubGroups(actions, names) {
  const groups = new Map();
  actions.forEach((a, i) => {
    const title = _hubMove(a.from, a.to, a, names);
    const id = JSON.stringify([a.ready_decks[0] || a.from, a.to_ready || a.to]);
    if (!groups.has(id)) groups.set(id, { id, title, actions: [], indices: [] });
    groups.get(id).actions.push(a);
    groups.get(id).indices.push(i);
  });
  return [...groups.values()];
}

function _hubCopies({ copy, of }) {
  return of > 1 ? `${copy} of ${of}` : "";
}

// The version to look for, when several are owned; its number only when the set has more of them.
// Its language too, because the name printed on the card differs.
function _hubVersion(card, id) {
  const owned = (card && card.printings) || [];
  const p = owned.find((o) => o.id === id);
  if (!p) return "";
  const alike = owned.filter((o) => o.set_name === p.set_name).length > 1;
  const languages = [...new Set((p.owned?.copies || []).map((c) => c.language).filter(Boolean))];
  return [
    owned.length > 1 && `${p.set_name}${alike ? ` #${p.collector_number}` : ""}`,
    languages.join() !== "English" && languages.join(" or "),
  ].filter(Boolean).join(" · ");
}

// What is owned of one version: "2 × Portuguese · Near Mint · 1 foil".
function _hubOwnedLines(p) {
  return (p?.owned?.copies || []).filter((c) => c.language || c.condition).map((c) =>
    `${c.quantity} × ${[c.language, _copyCondition(c), c.foil_quantity && `${c.foil_quantity} foil`].filter(Boolean).join(" · ")}`);
}

// Ticks stay on this device until the server has them: { key: [value, the revision they were made on] }.
// One request at a time, the oldest revision first, so the server can tell a late tick from a new one.
function _hubTickQueue(send, store, on) {
  const waiting = new Map(Object.entries(store.read()));
  let seen = 0;
  let answers = 0;
  let failed = false;
  let running = null;
  const keep = (gone = []) => store.write({
    ...Object.fromEntries(Object.entries(store.read()).filter(([k]) => !gone.includes(k))),
    ...Object.fromEntries(waiting),
  });
  const drop = (keys) => { for (const k of keys) waiting.delete(k); keep(keys); };
  const oldest = () => Math.min(...[...waiting.values()].map(([, rev]) => rev));
  async function drain() {
    while (waiting.size) {
      const rev = oldest();
      const batch = [...waiting].filter(([, t]) => t[1] === rev);
      let answer;
      try {
        answer = await send(Object.fromEntries(batch.map(([k, [value]]) => [k, value])), rev);
      } catch (err) {
        // Only an answer that says no ends the wait; a lost connection does not.
        failed = ![404, 413, 422].includes(err.status);
        if (failed) { on.failed(err); return; }
        const lost = waiting.size;
        drop([...waiting.keys()]);
        on.lost(lost, err);
        return;
      }
      failed = false;
      answers++;
      seen = answer.rev;
      const saved = [];
      for (const [k, t] of batch) {
        if (waiting.get(k) === t) saved.push(k);
        else if (!answer.refused.includes(k)) waiting.set(k, [waiting.get(k)[0], seen]);
      }
      drop(saved);
      on.saved(answer);
    }
  }
  const start = () => {
    if (waiting.size && !running) running = drain().finally(() => { running = null; });
    return running || Promise.resolve();
  };
  return {
    set(ticks) {
      for (const [k, v] of Object.entries(ticks)) waiting.set(k, [v, seen]);
      keep();
      return start();
    },
    start,
    see(rev) { seen = rev; },
    seen: () => seen,
    clear() { drop([...waiting.keys()]); failed = false; },
    value: (key) => waiting.get(key)?.[0],
    idle: () => running || Promise.resolve(),
    answers: () => answers,
    unsent: () => [Object.fromEntries([...waiting].map(([k, [value]]) => [k, value])), oldest()],
    stuck: () => (failed ? waiting.size : 0),
  };
}

// A second tap on a group takes back only what the first ticked.
function _hubGroupKeys(mine, actions, value) {
  const keys = actions.filter((a) => a.ticked !== value).map((a) => a.key);
  if (value) { for (const k of keys) mine.add(k); return keys; }
  const back = keys.filter((k) => mine.has(k));
  mine.clear();
  return back.length ? back : keys;
}

// The Switch list: what comes out, then what goes in, then what cannot be moved.
// Shared before Solo, which moves as one stack.
function _hubSwitchPlan(items, missing, sorted = _hubSortedList) {
  const pick = (kind, action, place) => sorted(items.filter((m) => m.action === action && (!place || m.place === place)))
    .map((m) => ({ ...m, kind }));
  const rows = [...pick("out", "take_out", "shared"), ...pick("out", "take_out", "solo"),
    ...pick("add", "add", "shared"), ...pick("add", "add", "solo"), ...pick("held", "in_ready_deck"),
    ...sorted(missing).map((m) => ({ ...m, kind: "missing" }))];
  const total = (kind) => rows.filter((r) => r.kind === kind).length;
  const [out, add, held] = [total("out"), total("add"), total("held")];
  const stay = items.filter((i) => i.action === "keep").length;
  // A swapped card is one change, and a card in another ready deck still has to come over.
  return { rows, out, add, stay, held, changes: Math.max(out, add + held + total("missing")) };
}

// The order the physical box may be in; ties by name.
function _hubSorted(items, sort = hubSortEl.value, cards = (_hubData && _hubData.cards) || {}, dir = "asc") {
  const value = (item) => {
    const card = cards[item.oracle_id] || {};
    if (sort === "colour") return card.colour ?? 99;
    if (sort === "type") return _DECK_TYPE_ORDER.indexOf(_typeBucket(card.type_line));
    if (sort === "cmc") return card.cmc ?? 99;
    if (sort === "marks") return (item.result || item.marks || []).length;
    return 0;
  };
  const way = dir === "desc" ? -1 : 1;
  return [...items].sort((a, b) => way * (value(a) - value(b))
    || (sort === "name" ? way : 1) * a.name.localeCompare(b.name));
}

// A copy that leaves the pool is found where it is now.
function _hubSection(c) {
  return c.place === "collection" ? c.from.place : c.place;
}

// One row for each physical card.
function _hubFiltered(cards, { q = "", match = null, deck = "", section = "" } = {}) {
  const text = q.trim().toLowerCase();
  return Object.entries(cards)
    .filter(([id, card]) => (match ? match.has(id) : card.name.toLowerCase().includes(text)))
    .flatMap(([id, { copies, ...card }]) => copies.map((c) => ({ ...card, ...c, oracle_id: id, of: copies.length })))
    .filter((c) => (!deck || c.decks.includes(deck)) && (!section || _hubIsIn(c, deck, section, [_hubSection(c)])));
}

// In the ready deck or not, else at one of these places.
function _hubIsIn(card, deck, section, places) {
  if (section === "here" || section === "away") return card.ready_decks.includes(deck) === (section === "here");
  return places.includes(section);
}

// A decklist's groups: commander first, then by type.
function _hubByType(rows, deckId) {
  return ["Commander", ..._DECK_TYPE_ORDER.filter((l) => l !== "Commander")].map((label) => [label, rows.filter((c) =>
    label === (c.commander_of.includes(deckId) ? "Commander" : _typeBucket(c.type_line)))]).filter(([, list]) => list.length);
}

function _hubInPool(copy) {
  return copy.place === "shared" || copy.place === "solo";
}

// The cards that need a new sleeve if a deck takes a retired one's mark.
function _hubSleeves(cards, actions, retiredId, deckId) {
  const ink = new Map(actions.map((a) => [a.oracle_id + a.copy, a.ink]));
  return Object.entries(cards).flatMap(([id, card]) => card.copies.filter((c) => _hubInPool(c)
    && (ink.get(id + c.copy) || c.marks).includes(retiredId) && !c.decks.includes(deckId))).length;
}

// The deck's cards without the ink of any of these decks, which all have the mark it would get.
function _hubToDraw(cards, actions, inkIds, deckId) {
  const ink = new Map(actions.map((a) => [a.oracle_id + a.copy, a.ink]));
  return Object.entries(cards).flatMap(([id, card]) => card.copies.filter((c) => _hubInPool(c)
    && c.decks.includes(deckId) && !(ink.get(id + c.copy) || c.marks).some((i) => inkIds.includes(i)))).length;
}

// Where to find a card for a new deck: a free Shared copy first, a ready deck's last.
function _hubWhere(card, names, editing = null) {
  const copies = card.copies.filter(_hubInPool);
  if (copies.some((c) => editing && c.ready_decks[0] === editing)) return "";
  const free = copies.filter((c) => !c.ready_decks.length);
  if (free.some((c) => c.place === "shared")) return "Shared";
  if (free.some((c) => c.deck_id === editing)) return "";
  if (free.length) return `Solo · ${names[free[0].deck_id] || "deck"}`;
  return copies.length ? `Ready · ${names[copies[0].ready_decks[0]] || "deck"}` : "";
}

// "Tivit" for "Tivit, Seller of Secrets"; decks with the same one keep their own names.
function _hubShortNames(decks) {
  const short = decks.map((d) => d.commanders.map((c) => c.name.split(",")[0]).filter(Boolean).join(" & "));
  return Object.fromEntries(decks.map((d, i) =>
    [d.deck_id, short[i] && short.indexOf(short[i]) === short.lastIndexOf(short[i]) ? short[i] : d.name]));
}

// How many cards of a list, as [oracle id, quantity], the pool has.
function _hubHas(cards, list) {
  return list.reduce((n, [id, qty]) => n + Math.min(qty, cards[id] ? cards[id].copies.filter(_hubInPool).length : 0), 0);
}

// A move concerns a section or a Solo deck at either end.
function _hubActionShown(a, { q = "", match = null, deck = "", section = "" }) {
  if (match ? !match.has(a.oracle_id) : !a.name.toLowerCase().includes(q.trim().toLowerCase())) return false;
  if (deck && ![a.from.deck_id, a.to.deck_id, ...a.result, ...a.dropped].includes(deck)) return false;
  return !section || _hubIsIn(a, deck, section, [a.from.place, a.to.place]);
}

// The spot numbers printed around the stencil's frame.
function _hubNumbers(used) {
  const on = new Set(used);
  let out = "";
  for (let spot = 1; spot <= 56; spot++) {
    let [x, y] = _hubSpotXY(spot);
    if (spot <= 5 || spot >= 52) y = -3.8;
    else if (spot <= 23) x = 69.2;
    else if (spot <= 33) y = 93.8;
    else x = -4.2;
    out += `<text${on.has(spot) ? ` class="used"` : ""} x="${x.toFixed(1)}" y="${y.toFixed(1)}">${spot}</text>`;
  }
  return out;
}

// One card with every mark at its true spot; a dashed ring means still to draw.
// Scaled 1.1: the largest that keeps neighbouring spots apart.
function _hubDrawing(marks, href) {
  const layer = (list, body) => list.map((m) => {
    const [x, y] = _hubSpotXY(m.spot);
    return `<g transform="translate(${x.toFixed(1)} ${y.toFixed(1)})" style="--ink:${_hubHex(m.colour.hex)}">${body(m)}</g>`;
  }).join("");
  const stroke = (cls) => (m) => `<path class="${cls}${m.other ? " other" : ""}" transform="scale(1.1)" d="${_hubStencilPath(m.stroke)}"/>`;
  const fresh = marks.filter((m) => m.draw);
  return `<svg viewBox="-8 -7 81 104" aria-hidden="true" focusable="false">`
    + (href ? `<image href="${escapeHtml(href)}" width="65" height="90" preserveAspectRatio="none"/>` : "")
    + _hubNumbers(marks.filter((m) => !m.other).map((m) => m.spot))
    + `<rect width="65" height="90" rx="3.2"/>`
    + layer(fresh, () => `<circle class="hub-ring-under" r="3.9"/><circle class="hub-ring" r="3.9"/>`)
    + ["hub-under", "hub-halo", "hub-ink"].map((cls) => layer(marks, stroke(cls))).join("")
    + `</svg>`;
}

// One spot enlarged: a real mark is 5 mm, too small to read on the whole card.
function _hubZoom(marks) {
  const layer = (cls) => marks.map((m) =>
    `<path class="${cls}" style="--ink:${_hubHex(m.colour.hex)}" d="${_hubStencilPath(m.stroke)}"/>`).join("");
  return `<svg class="hub-zoom" viewBox="-2.8 -2.8 5.6 5.6" aria-hidden="true" focusable="false">${layer("hub-halo")}${layer("hub-ink")}</svg>`;
}

function _hubMarkList(marks) {
  const spots = new Map();
  for (const m of marks) spots.set(m.spot, [...(spots.get(m.spot) || []), m]);
  const row = (m) => `<li><span class="hub-mark-id">${m.spot} ${m.stroke} ${escapeHtml(m.colour.name)}</span>`
    + `${m.state === "retired" ? `<span class="deck-branch-chip-sm">${m.mark_of ? "Old mark" : "Retired"}</span>` : ""}`
    + `${m.draw ? `<strong>To draw</strong>` : ""}`
    + `<button type="button" class="hub-name" data-hub-deck="${escapeHtml(m.mark_of || m.deck_id)}">${escapeHtml(m.name)}</button></li>`;
  return [...spots].sort(([a], [b]) => a - b).map(([spot, list]) =>
    `<div class="hub-spot-group"><div class="hub-spot-zoom">${_hubZoom(list)}<span>${spot}</span></div>`
    + `<ul class="hub-marklist">${list.map(row).join("")}</ul></div>`).join("");
}

// PUT takes the whole draft, so every change is merged with what is there.
function _hubDraftBody(draft, { add = [], retire = [], remove = [], mark = null } = {}) {
  const added = new Map(((draft && draft.added) || []).map((d) =>
    [d.deck_id, { deck_id: d.deck_id, spot: d.spot, stroke: d.stroke, colour: d.colour }]));
  const retired = new Set((draft && draft.retired) || []);
  for (const id of remove) { added.delete(id); retired.delete(id); }
  for (const id of add) {
    if (!retired.delete(id) && !added.has(id)) added.set(id, { deck_id: id });
  }
  for (const id of retire) { added.delete(id); retired.add(id); }
  if (mark) added.set(mark.deck_id, { ...added.get(mark.deck_id), ...mark });
  return { added: [...added.values()], retired: [...retired] };
}

// ---- data ----

// keepalive lets a tick survive a reload, but browsers refuse such a body over 64 KB.
function _hubPatch(ticks, rev) {
  const keepalive = new Blob([JSON.stringify({ ticks, rev })]).size < 60000;
  return _deckApiSend("/hub/draft/ticks", "PATCH", { ticks, rev }, { keepalive });
}

const HUB_UNSENT = "bx.hubUnsent";
const _hubTickStore = {
  read() {
    try { return JSON.parse(localStorage.getItem(HUB_UNSENT)) || {}; } catch (_e) { return {}; }
  },
  write(ticks) {
    try {
      if (Object.keys(ticks).length) localStorage.setItem(HUB_UNSENT, JSON.stringify(ticks));
      else localStorage.removeItem(HUB_UNSENT);
    } catch (_e) { /* private mode */ }
  },
};

let _hubRetryTimer = 0;
const _hubTicks = _hubTickQueue(_hubPatch, _hubTickStore, {
  saved({ ticks, refused }) {
    const elsewhere = _hubSetTicks(new Set(ticks));
    _hubPaintTicks();
    _hubSay("");
    if (refused.length) {
      _hubReloadAndSay(`${plural(refused.length, "card")} changed on another device after you ticked here. The newer change was kept.`);
    } else if (elsewhere) _hubLoad();
  },
  failed() {
    clearTimeout(_hubRetryTimer);
    _hubRetryTimer = setTimeout(() => _hubTicks.start(), 10000);
    _hubPaintTicks();
    _hubSay("");
  },
  lost(n, err) {
    _hubReloadAndSay(err.status === 404
      ? `This list was finished or discarded on another device. ${plural(n, "tick")} made here ${n === 1 ? "was" : "were"} not saved.`
      : `Not saved: ${err.message}`);
  },
});
window.addEventListener("online", () => _hubTicks.start());
window.addEventListener("pagehide", () => {
  const [ticks, rev] = _hubTicks.unsent();
  if (Object.keys(ticks).length) _hubPatch(ticks, rev).catch(() => {});
});

// The screen shows what the server has, and the ticks it does not have yet. Returns whether that is news.
function _hubSetTicks(ticked) {
  let news = false;
  for (const a of (_hubDraft && _hubDraft.actions) || []) {
    const value = _hubTicks.value(a.key) ?? ticked.has(a.key);
    news ||= a.ticked !== value;
    a.ticked = value;
  }
  return news;
}

async function _hubReloadAndSay(msg) {
  await _hubLoad();
  _hubSay(msg, true);
}

// Unsent ticks are said until they are sent, also after another message is gone.
function _hubSay(msg, isError) {
  const stuck = !msg && _hubTicks.stuck();
  if (stuck) { msg = `${plural(stuck, "tick")} not sent yet. Kept on this device.`; isError = true; }
  for (const id of ["#hubStatus", "#hubCardsStatus"]) _deckStatus($(id), msg, isError);
}

function _hubFetchDraft() {
  return api("/hub/draft").catch((err) => {
    if (err.status === 404) return null;
    throw err;
  });
}

// Which screen of the Pools menu, for the steps of Back.
function _hubScreen(params = _hubView === "switch" && new URLSearchParams({ view: "switch", ..._hubArgs })) {
  return params && params.get("view") === "switch" ? `switch ${params.get("from")} ${params.get("to")}` : "";
}

function _hubUrlSuffix(tab) {
  const p = new URLSearchParams();
  const put = (values) => { for (const [k, v] of Object.entries(values)) if (v) p.set(k, v); };
  if (tab === "hubcards") put({ q: hubQEl.value.trim(), ..._hubFilter, todo: _hubTodoOn ? "1" : "" });
  else if (_hubView === "switch") put({ view: "switch", ..._hubArgs });
  else put({ deck: _hubDeck });
  return p.toString() ? `&${p}` : "";
}

function _hubStateFromUrl(params, tab) {
  // The open card is in the history step, not in the address; on a phone only in the step of its page.
  _hubPick = (!_isPhone() || history.state?.detail) && history.state?.pick || null;
  if (tab === "hubcards") {
    hubQEl.value = params.get("q") || "";
    _hubFilter = { deck: params.get("deck") || "", section: params.get("section") || "" };
    _hubTodoOn = params.get("todo") === "1";
    return;
  }
  _hubView = params.get("view") === "switch" ? "switch" : "main";
  _hubDeck = params.get("deck");
  _hubArgs = { from: params.get("from"), to: params.get("to") };
}

function _hubSwitchQuery() {
  return new URLSearchParams(Object.entries(_hubArgs).filter(([, v]) => v)).toString();
}

async function _hubLoad(quiet = false) {
  const seq = ++_hubSeq;
  try {
    let data, draft, answers;
    do { // A tick saved meanwhile would be missing from what was read.
      await _hubTicks.idle();
      answers = _hubTicks.answers();
      data = await api("/hub");
      if (_currentTab === "hubcards" && _hubTodoOn && !data.draft && data.pending) {
        await _hubChangeDraft({});
        data = await api("/hub");
      }
      draft = data.draft ? await _hubFetchDraft() : null;
    } while (answers !== _hubTicks.answers());
    // Offline, the service worker answers with an older copy than the one on screen.
    if (draft && _hubDraft && draft.rev < _hubTicks.seen()) [data, draft] = [_hubData, _hubDraft];
    let swap = null;
    if (_hubView === "switch") {
      try {
        swap = await api(`/hub/switch?${_hubSwitchQuery()}`);
      } catch (err) {
        if (seq !== _hubSeq) return;
        if (!(err.status < 500)) throw err;
        _hubView = "main";
        _hubSay(err.message, true);
      }
    }
    const read = JSON.stringify([data, draft, swap]);
    if (seq !== _hubSeq || (quiet && read === _hubRead)) return;
    _hubRead = read;
    _hubData = data;
    _hubSwitchCounts = new Map();
    _hubDraft = draft;
    _hubSwap = swap;
    if (!draft) _hubTodoOn = false;
    if (draft) {
      _hubTicks.see(draft.rev);
      _hubSetTicks(new Set(draft.actions.filter((a) => a.ticked).map((a) => a.key)));
    }
    _hubRender();
    _hubTicks.start();
    if (_HUB_SYNTAX.test(hubQEl.value)) _hubFindSyntax();
  } catch (err) {
    if (seq !== _hubSeq || quiet) return;
    _hubSay(`Error: ${err.message || "network"}`, true);
  }
}

// Back on the page, another device may have changed the pool. An open dialog keeps what it shows.
function _hubReturn() {
  if (document.visibilityState !== "visible" || !_currentTab.startsWith("hub")) return;
  if (document.querySelector("dialog[open]") || Date.now() - _hubReturned < 1000) return;
  _hubReturned = Date.now();
  _hubTicks.start();
  _hubLoad(true);
}
document.addEventListener("visibilitychange", _hubReturn);
window.addEventListener("focus", _hubReturn);
window.addEventListener("pageshow", (e) => { if (e.persisted) _hubReturn(); });

async function _hubGo(view, { deck = null, from = null, to = null } = {}) {
  _hubView = view;
  _hubDeck = deck;
  _hubArgs = { from, to };
  _hubCrossed.clear();
  _hubPick = null;
  _hubSay("");
  _setTab("hub");
  if (view === "switch") $("#hubSwapDetail").innerHTML = DETAIL_PLACEHOLDER;
}

function _hubShowCards(filter = {}, todo = false, pick = null) {
  _hubFilter = { deck: "", section: "", ...filter };
  _hubTodoOn = todo;
  _hubMatch = null;
  hubQEl.value = "";
  _hubClearPick();
  _hubPick = pick;
  _hubPageFor = "";
  _hubSay("");
  return _setTab("hubcards");
}

// Serialised, so two quick changes don't overwrite each other.
// Resolves to whether the change is saved already, because no card needs work.
function _hubChangeDraft(change) {
  const run = async () => {
    await _hubTicks.idle();
    // The draft 404s when there is none, so ask the overview first.
    const current = (await api("/hub")).draft ? await _hubFetchDraft() : null;
    const body = _hubDraftBody(current, change);
    const draft = await _deckApiSend("/hub/draft", "PUT", body);
    if (draft.actions.length) return false;
    const changed = draft.added.length || draft.retired.length;
    if (changed) await _deckApiSend("/hub/draft/done", "POST", _hubShown(draft));
    else await _deckApiSend("/hub/draft", "DELETE");
    return !!changed;
  };
  const result = _hubChain.then(run);
  _hubChain = result.catch(() => {});
  return result;
}

// A new deck is asked for its mark, one after another. Closing keeps the suggested ones.
async function _hubAdd(ids) {
  if (await _hubChangeDraft({ add: ids })) {
    await _hubGo("main", { deck: ids.length === 1 ? ids[0] : "pool" });
    return;
  }
  await _hubShowCards({}, true);
  for (const id of ids) {
    const deck = _hubDraft && _hubData.decks.find((d) => d.deck_id === id);
    if (deck && !deck.saved_mark && !await _hubOpenMark(id)) return;
  }
}

async function _hubEdit(change, todo = {}) {
  try {
    if (change.add) { await _hubAdd(change.add); return; }
    if (await _hubChangeDraft(change) || !todo) await _hubLoad();
    else _hubShowCards(todo, true);
  } catch (err) {
    _hubSay(err.message || "failed", true);
  }
}

// ---- main view ----

function _hubNames() {
  return _hubShortNames(_hubData.decks);
}

// The rows the Shared and Solo counts add up to, a deck's or all.
function _hubBoxed(deck = "") {
  return _hubFiltered(_hubData.cards, { deck }).filter((c) => c.place !== "missing");
}

function _hubReady(d) {
  return _hubData.ready.find((r) => r.deck_id === d.deck_id);
}

// A ready deck says how much of its list it holds.
function _hubDeckSize(d) {
  const ready = _hubReady(d);
  if (ready && ready.cards < ready.of) return `${ready.cards} of ${plural(ready.of, "card")}`;
  const cards = d.state === "retired" ? 0 : _hubBoxed(d.deck_id).length;
  return cards ? plural(cards, "card") : "";
}

function _hubDeckState(d) {
  if (d.update) return plural(d.update.cards, "change");
  if (d.state === "retiring") return "Retiring";
  return d.to_do ? `${d.to_do} to do` : d.state === "not_marked" ? "Not marked" : "";
}

function _hubDeckRow(d) {
  const meta = [d.commanders.map((c) => c.name).filter(Boolean).join(" · "), _hubDeckSize(d), _hubDeckState(d)];
  return `<li class="${d.deck_id === _hubDeck ? "selected" : ""}" data-hub-deck="${escapeHtml(d.deck_id)}" tabindex="0">`
    + `<div class="name">${escapeHtml(d.name)}<span class="role-tags">${_hubChip(d)}</span>`
    + `${d.ready ? ` <span class="deck-current">Ready</span>` : ""}</div>`
    + `<div class="meta">${meta.filter(Boolean).map((m) => `<span>${escapeHtml(m)}</span>`).join("")}</div></li>`;
}

function _hubRenderList() {
  const current = _hubData.decks.filter((d) => d.state !== "retired");
  const retired = _hubData.decks.filter((d) => d.state === "retired" && !d.mark_of);
  if (!_hubData.decks.length && !_hubData.draft) {
    hubListEl.innerHTML = `<div class="state-empty"><h3>No decks yet</h3>`
      + `<button type="button" class="btn btn--primary" data-hub="add">Add decks</button></div>`;
    return;
  }
  hubListEl.innerHTML = `<ul class="cards"><li class="${_hubDeck === "pool" ? "selected" : ""}" data-hub-deck="pool" tabindex="0">`
    + `<div class="name">${escapeHtml(_hubPoolName())}</div>`
    + `<div class="meta"><span>${plural(current.length, "deck")}</span><span>${plural(_hubBoxed().length, "card")}</span></div></li>`
    + `${current.map(_hubDeckRow).join("")}</ul>`
    + _hubFold("Retired", retired.length, `<ul class="cards">${retired.map(_hubDeckRow).join("")}</ul>`, retired.some((d) => d.deck_id === _hubDeck));
}

function _hubFold(title, count, body, open = false) {
  if (!count) return "";
  return `<details class="hub-fold" data-fold="${escapeHtml(title)}"${open ? " open" : ""}>`
    + `<summary>${escapeHtml(title)} <span class="chip-count">${count}</span></summary>${body}</details>`;
}

function _hubName(c) {
  return c.oracle_id
    ? `<button type="button" class="hub-name" data-card="${escapeHtml(c.oracle_id)}" data-copy="${c.copy || ""}">${escapeHtml(c.name)}</button>`
    : escapeHtml(c.name);
}

function _hubCardList(cards, extra = () => "") {
  return `<ul class="hub-cards">${_hubSortedList(cards).map((c) => `<li><span>${_hubName(c)}`
    + `${c.copies > 1 ? ` ×${c.copies}` : ""}</span>${extra(c)}</li>`).join("")}</ul>`;
}

function _hubMissing(missing, names) {
  const cards = new Map();
  for (const m of missing) {
    const same = cards.get(m.oracle_id) || { ...m, copies: 0, deck_ids: [] };
    cards.set(m.oracle_id, { ...same, copies: same.copies + 1, deck_ids: [...new Set([...same.deck_ids, ...m.deck_ids])] });
  }
  return _hubCardList([...cards.values()], (c) => `<span class="help">${escapeHtml(c.deck_ids.map((i) => names[i]).join(", "))}</span>`);
}

function _hubUnresolved(list, names) {
  return _hubCardList(list, (c) => `<span class="help">${escapeHtml(names[c.deck_id] || "")}</span>`);
}

function _hubPoolName() {
  return (_hubData.pool && _hubData.pool.name) || "Pool";
}

// Only a ready deck has cards that are in it, or not.
function _hubSections(deck) {
  return Object.entries(HUB_SECTIONS).filter(([section]) => !["here", "away"].includes(section) || _hubReady({ deck_id: deck }));
}

// Each count opens the Cards menu with that filter, so both always agree.
function _hubCounts(deck = "") {
  const ready = _hubReady({ deck_id: deck });
  // A deck built in part: what counts is what is in it, not where each card would go back to.
  const hidden = ready && ready.cards < ready.of ? ["shared", "solo"] : ["here", "away"];
  const rows = _hubSections(deck).filter(([section]) => !hidden.includes(section)).map(([section, label]) => {
    const n = _hubFiltered(_hubData.cards, { deck, section }).length;
    return n ? `<li data-hub-section="${section}" data-for="${escapeHtml(deck)}" tabindex="0"><span class="name">${label}</span><span class="help">${n}</span></li>` : "";
  });
  return `<ul class="cards hub-counts">${rows.join("")}</ul>`;
}

function _hubLeft() {
  if (_hubDraft) return _hubDraft.actions.filter((a) => !a.ticked).length;
  return _hubData.pending;
}

function _hubTodoLabel() {
  return `To do ${_hubLeft() || ""}`.trim();
}

function _hubTodoButton() {
  return _hubData.draft || _hubData.pending ? _hubButton("todo", _hubTodoLabel(), "btn--primary") : "";
}

function _hubPoolHtml() {
  const { unresolved, pool } = _hubData;
  const boxed = _hubBoxed();
  const current = new Set(_hubData.decks.filter((d) => d.state !== "retired").map((d) => d.deck_id));
  const marks = boxed.reduce((n, c) => n + c.marks.filter((i) => current.has(i)).length, 0);
  const todo = _hubTodoButton();
  return `<div class="detail-header"><h2>${escapeHtml(_hubPoolName())}</h2></div>`
    + `<p class="typeline">${plural(boxed.length, "card")} · ${plural(marks, "mark")}</p>`
    + `<div class="hub-actions">${todo}${_hubButton("add", "Add decks", todo ? "" : "btn--primary")}`
    + `${_hubData.can_undo ? _hubButton("undo", "Undo last Done", "btn--ghost") : ""}</div>`
    + _hubCounts()
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, _hubNames()))
    + (pool ? _hubFold("Pen colours", pool.colours.length, `<div id="hubPoolColours"></div>`) : "");
}

function _hubButton(action, label, kind = "", extra = "") {
  return `<button type="button" class="btn ${kind}" data-hub="${action}"${extra}>${escapeHtml(label)}</button>`;
}

// One possible deck is a button; several are a list, whose choice opens the Switch screen.
function _hubSwitchPick(way, ids, names) {
  if (ids.length < 2) {
    return ids.map((id) => _hubButton("switch", `Switch ${way} ${names[id]}`, "", ` data-way="${way}" data-switch="${escapeHtml(id)}"`)).join("");
  }
  return `<select class="hub-switch-pick" data-way="${way}" aria-label="Switch ${way}"><option value="">Switch ${way}…</option>`
    + `${ids.map((id) => `<option value="${escapeHtml(id)}" data-switch="${escapeHtml(id)}">${escapeHtml(names[id])}</option>`).join("")}</select>`;
}

function _hubSwitchWith(way, id) {
  return _hubGo("switch", way === "from" ? { from: id, to: _hubDeck } : { from: _hubDeck, to: id });
}

function _hubDeckCards(d, names) {
  const decks = Object.fromEntries(_hubData.decks.map((o) => [o.deck_id, o]));
  const rows = _hubSortedList(_hubFiltered(_hubData.cards, { deck: d.deck_id }));
  return _hubByType(rows, d.deck_id).map(([label, list]) => `<section class="hub-group"><h3>${label} · ${list.length}</h3>`
    + `<ul class="cards">${list.map((c) => _hubCardRow({ ...c, type_line: "" }, names, decks, d.deck_id)).join("")}</ul></section>`).join("");
}

// Of a deck's cards: how many no ready deck has, and the ready deck that has most of them, if one does.
function _hubFree(rows) {
  const held = new Map();
  for (const { ready_decks: [id] } of rows) if (id) held.set(id, (held.get(id) || 0) + 1);
  const [holder] = [...held].find(([, n]) => n > rows.length / 2) || [];
  return { free: rows.filter((c) => _hubInPool(c) && !c.ready_decks.length).length, of: rows.length, holder };
}

function _hubDeckHtml(d) {
  const names = _hubNames();
  const readyIds = _hubData.ready.map((r) => r.deck_id);
  const buttons = [];
  // The first one is the main one.
  const add = (action, label, kind = "") => buttons.push(_hubButton(action, label, buttons.length ? kind : "btn--primary"));
  if (d.update) add("readd", `Update · ${plural(d.update.cards, "change")}`);
  if (d.to_do || !["marked", "retired"].includes(d.state)) add("todo", `To do ${d.to_do || ""}`.trim());
  // Until Done a planned change leaves the deck as it is, so it can still be built or taken apart.
  const inPool = (o) => o.state === "marked" || o.state === "updating";
  if (inPool(d) && d.ready) {
    const others = _hubData.decks.filter((o) => inPool(o) && !o.ready).map((o) => o.deck_id);
    const more = _hubReady(d).can_add;
    if (more) add("build", `Complete · ${plural(more, "card")}`);
    add("apart", "Take apart");
    buttons.push(_hubSwitchPick("to", others, names));
  } else if (inPool(d)) {
    const { free, of, holder } = _hubFree(_hubFiltered(_hubData.cards, { deck: d.deck_id }));
    if (holder) {
      buttons.push(_hubButton("switch", `Switch from ${names[holder]}`, buttons.length ? "" : "btn--primary",
        ` data-way="from" data-switch="${escapeHtml(holder)}"`));
    }
    add("build", free < of ? `Build · ${free} of ${of}` : "Build");
    buttons.push(_hubSwitchPick("from", readyIds.filter((id) => id !== holder), names));
  }
  if (d.state === "marked" && !d.ready) add("retire", "Retire", "btn--ghost");
  else if (d.state === "retired") add("readd", "Add again");
  else if (d.state !== "marked") add("remove", { not_marked: "Remove", updating: "Discard change", retiring: "Keep in pool" }[d.state], "btn--ghost");
  const unresolved = _hubData.unresolved.filter((u) => u.deck_id === d.deck_id);
  const commanders = d.commanders.map((c) => c.name).filter(Boolean).join(" · ");
  return `<div class="detail-header"><h2>${escapeHtml(d.name)}</h2></div>`
    + `<p class="typeline">${escapeHtml([commanders, _hubDeckSize(d), d.deleted ? "Deck deleted" : ""].filter(Boolean).join(" · "))}</p>`
    + (d.deleted ? (d.to_do ? `<div class="hub-actions">${buttons[0]}</div>` : "")
      : `<div class="hub-actions">${buttons.join("")}<a class="btn btn--ghost" href="?tab=decks&amp;deck=${encodeURIComponent(d.deck_id)}">Open deck</a></div>`)
    + `<div class="hub-card hub-deck-card"><div><div class="hub-face">${_hubDrawing([..._hubOthers(d), d], "")}</div>`
    + `<p class="hub-face-name">${d.spot} ${d.stroke} ${escapeHtml(d.colour.name)}`
    + `${["retired", "retiring"].includes(d.state) ? "" : _hubButton("mark", "Change mark", "", ` data-deck="${escapeHtml(d.deck_id)}"`)}</p></div><div>`
    + (d.state === "retired" ? "" : _hubCounts(d.deck_id))
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, names))
    + `</div></div>${d.state === "retired" ? "" : _hubDeckCards(d, names)}`;
}

function _hubRenderPools() {
  const empty = !_hubData.decks.length && !_hubData.draft;
  if (_hubDeck !== "pool" && !_hubData.decks.some((d) => d.deck_id === _hubDeck)) _hubDeck = null;
  if (!_hubDeck && !_isPhone() && !empty) _hubDeck = "pool";
  _hubRenderList();
  const deck = _hubData.decks.find((d) => d.deck_id === _hubDeck);
  const open = new Set([...hubDetailEl.querySelectorAll("details[open]")].map((d) => d.dataset.fold));
  hubDetailEl.innerHTML = empty || !_hubDeck ? `<p class="empty"></p>` : deck ? _hubDeckHtml(deck) : _hubPoolHtml();
  if (deck) _hubFillSwitchCounts(deck.deck_id);
  for (const d of hubDetailEl.querySelectorAll("details")) if (open.has(d.dataset.fold)) d.open = true;
  const colours = $("#hubPoolColours");
  if (colours) {
    _hubColourEditor(colours, "pool", _hubData.pool.colours, (saved) => { _hubData.pool.colours = saved; });
  }
}

// ---- cards menu ----

const _HUB_SYNTAX = /[:<>=]/;

// On its own deck's page a card does not repeat that deck's name.
function _hubPlaceText(view, names, own = null) {
  if (view.place === "missing") return "Missing";
  const text = _hubMove(view.from || view, view, view, names);
  return { [`Ready · ${names[own]}`]: "", [`Solo · ${names[own]}`]: "Solo" }[text] ?? text;
}

function _hubMeta(parts) {
  return `<div class="meta">${parts.filter(Boolean).map((p) => `<span>${escapeHtml(p)}</span>`).join("")}</div>`;
}

// A list row counts the marks no current deck has; the card's page shows them.
function _hubTags(marks, decks, extra = "") {
  const known = marks.map((i) => decks[i]).filter(Boolean);
  const old = known.filter((d) => d.state === "retired").length;
  return known.filter((d) => d.state !== "retired").map((d) => _hubChip(d, false, true, extra)).join("")
    + (old ? `<span class="role-tag hub-tag hub-old">+${old} old</span>` : "");
}

// A deck whose mark is not on the card yet has its tag without the fill.
function _hubCardChips(c, decks) {
  const bare = (c.decks || []).filter((i) => decks[i] && !c.marks.includes(i));
  return _hubTags(c.marks, decks) + bare.map((i) => _hubChip(decks[i], false, false)).join("");
}

function _hubSame(a, b) {
  return !!a && !!b && a.id === b.id && a.copy === b.copy;
}

function _hubCardRow(c, names, decks, own = null) {
  return `<li class="${_hubSame(_hubPick, { id: c.oracle_id, copy: c.copy }) ? "selected" : ""}" data-card="${escapeHtml(c.oracle_id)}" data-copy="${c.copy}" tabindex="0">`
    + `<div class="name">${escapeHtml(c.name)}<span class="role-tags">${_hubCardChips(c, decks)}</span></div>`
    + _hubMeta([
      _hubPlaceText(c, names, own),
      _hubCopies(c),
      c.commander_of.length ? "Commander" : "",
      c.draw.length ? `${c.draw.length} to draw` : "",
      c.type_line,
    ])
    + `${_listSortInfo(c, hubSortEl, hubSortDirEl)}</li>`;
}

function _hubActiveFilter() {
  // Until the server has matched it, search syntax hides nothing.
  const syntax = _HUB_SYNTAX.test(hubQEl.value);
  return { q: syntax ? "" : hubQEl.value, match: syntax ? _hubMatch : null, ..._hubFilter };
}

function _hubSortedList(items) {
  return _hubSorted(items, hubSortEl.value, _hubData.cards, hubSortDirEl.value);
}

function _hubOptions(sel, options, value) {
  sel.innerHTML = options.map(([v, label]) =>
    `<option value="${escapeHtml(v)}"${v === value ? " selected" : ""}>${escapeHtml(label)}</option>`).join("");
}

function _hubRenderCards() {
  const names = _hubNames();
  const current = _hubData.decks.filter((d) => d.state !== "retired" || (d.to_do && !d.mark_of));
  if (!current.some((d) => d.deck_id === _hubFilter.deck)) _hubFilter.deck = "";
  const sections = _hubSections(_hubFilter.deck);
  if (!sections.some(([v]) => v === _hubFilter.section)) _hubFilter.section = "";
  const used = new Set(_hubFiltered(_hubData.cards).map(_hubSection));
  _hubOptions($("#hubDeckSel"), [["", "All decks"], ...current.map((d) => [d.deck_id, names[d.deck_id]])], _hubFilter.deck);
  _hubOptions($("#hubSectionSel"), [["", "All sections"], ...sections
    .filter(([v]) => ["here", "away", "shared", "solo", _hubFilter.section].includes(v) || used.has(v))], _hubFilter.section);
  const btn = $("#hubTodoBtn");
  btn.hidden = !_hubData.draft && !_hubData.pending;
  btn.textContent = _hubTodoLabel();
  btn.setAttribute("aria-pressed", String(_hubTodoOn));
  $("#hubTodoActions").hidden = !_hubTodoOn;
  $("#hubToolsBtn").classList.toggle("selected", !!(_hubFilter.deck || _hubFilter.section));
  if (_hubTodoOn) {
    $("#hubPager").hidden = true;
    hubCardsListEl.innerHTML = _hubTodoHtml();
    _hubList = [...hubCardsListEl.querySelectorAll("[data-i]")]
      .map((el) => _hubDraft.actions[el.dataset.i]).map((a) => ({ id: a.oracle_id, copy: a.copy }));
    _hubPaintTicks();
    return;
  }
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const rows = _hubSortedList(_hubFiltered(_hubData.cards, _hubActiveFilter()));
  $("#hubSummary").textContent = `${plural(rows.length, "card")} · ${formatInt(new Set(rows.map((r) => r.oracle_id)).size)} unique`;
  _hubList = rows.map((c) => ({ id: c.oracle_id, copy: c.copy }));
  const shownFor = JSON.stringify([hubQEl.value, _hubFilter, hubSortEl.value, hubSortDirEl.value]);
  const opened = !_hubPageFor && _hubAt(_hubPick) >= 0;
  if (opened) _hubPage = Math.floor(_hubAt(_hubPick) / HUB_PAGE_SIZE) + 1;
  else if (shownFor !== _hubPageFor) _hubPage = 1;
  _hubPageFor = shownFor;
  const pages = Math.max(1, Math.ceil(rows.length / HUB_PAGE_SIZE));
  _hubPage = Math.min(_hubPage, pages);
  $("#hubPager").hidden = pages === 1;
  $("#hubPageInfo").textContent = pagerRange(_hubPage, HUB_PAGE_SIZE, rows.length);
  $("#hubPrev").disabled = _hubPage === 1;
  $("#hubNext").disabled = _hubPage === pages;
  const page = rows.slice((_hubPage - 1) * HUB_PAGE_SIZE, _hubPage * HUB_PAGE_SIZE);
  hubCardsListEl.innerHTML = rows.length
    ? `<ul class="cards">${page.map((c) => _hubCardRow(c, names, decks)).join("")}</ul>`
    : _hubData.decks.length ? emptyStateHtml("No matches", "No pool card matches that filter.")
      : `<div class="state-empty"><h3>No decks yet</h3><button type="button" class="btn btn--primary" data-hub="add">Add decks</button></div>`;
  if (opened) hubCardsListEl.querySelector("li.selected")?.scrollIntoView({ block: "center" });
}

// Names filter what is loaded; search syntax needs the server.
async function _hubFindSyntax() {
  const seq = ++_hubMatchSeq;
  try {
    const found = await api(`/hub?q=${encodeURIComponent(hubQEl.value.trim())}`);
    if (seq !== _hubMatchSeq) return;
    _hubMatch = new Set(Object.keys(found.cards));
    _hubSay("");
    _hubRenderCards();
  } catch (err) {
    if (seq === _hubMatchSeq) _hubSay(`Error: ${err.message || "network"}`, true);
  }
}

function _hubFind(delay) {
  clearTimeout(_hubMatchTimer);
  _syncUrl();
  if (_HUB_SYNTAX.test(hubQEl.value)) { _hubMatchTimer = setTimeout(_hubFindSyntax, delay); return; }
  _hubMatchSeq++;
  _hubMatch = null;
  if (_hubData) _hubRenderCards();
}

// ---- to-do list ----

function _hubDraftDecks(deck) {
  const names = _hubNames();
  const added = _hubDraft.added.filter((d) => !deck || d.deck_id === deck).map((d) => {
    const mark = `<button type="button" class="btn hub-mark-btn" data-hub="mark" data-deck="${escapeHtml(d.deck_id)}" aria-label="Change mark of ${escapeHtml(d.name)}: ${d.spot} ${d.stroke} ${escapeHtml(d.colour.name)}">${_hubChip(d, true)}</button>`;
    return `<li>${mark}<span>${escapeHtml(d.name)}</span><button type="button" class="icon-btn" data-hub="remove" data-deck="${escapeHtml(d.deck_id)}" aria-label="Remove ${escapeHtml(d.name)}">✕</button></li>`;
  });
  const retired = _hubDraft.retired.filter((id) => !deck || id === deck).map((id) => `<li><span class="deck-branch-chip-sm">Retiring</span>`
    + `<span>${escapeHtml(names[id] || "")}</span>${_hubButton("remove", "Keep", "btn--sm", ` data-deck="${escapeHtml(id)}"`)}</li>`);
  const rows = [...added, ...retired].join("");
  return rows ? `<ul class="hub-draft">${rows}</ul>` : "";
}

// Every mark the card should end up with, the ones to draw first and stressed.
function _hubTodoChips(a, decks) {
  if (a.to.place === "collection") return "";
  const draw = new Set(a.marks.map((m) => m.deck_id));
  return a.marks.map((m) => _hubChip(m, true, true, " hub-to-draw")).join("")
    + _hubTags(a.result.filter((id) => !draw.has(id)), decks, " hub-drawn");
}

function _hubActionRow(a, i, cards, decks) {
  const card = cards[a.oracle_id] || {};
  const notes = [
    _hubVersion(card, a.printing),
    _hubCopies(a),
    a.new_sleeve ? "New sleeve" : "",
    card.type_line,
  ].filter(Boolean).map((n) => `<span>${escapeHtml(n)}</span>`).join("");
  return `<li class="hub-tick"><label class="hub-hit"><input type="checkbox" data-i="${i}" aria-label="${escapeHtml(a.name)}"></label>`
    + `<div class="name">${_hubName(a)}<span class="role-tags">${_hubTodoChips(a, decks)}</span></div>`
    + `<div class="meta">${notes}</div></li>`;
}

function _hubMissingShown(m, { q = "", match = null, deck = "", section = "" }) {
  if (match ? !match.has(m.oracle_id) : !m.name.toLowerCase().includes(q.trim().toLowerCase())) return false;
  return (!deck || m.deck_ids.includes(deck)) && (!section || section === "missing");
}

function _hubTodoHtml() {
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const filter = _hubActiveFilter();
  const { actions } = _hubDraft;
  const missing = _hubDraft.missing.filter((m) => _hubMissingShown(m, filter));
  const unresolved = _hubDraft.unresolved.filter((u) => _hubMissingShown({ ...u, deck_ids: [u.deck_id] }, filter));
  const shown = actions.map((a, i) => ({ ...a, i })).filter((a) => _hubActionShown(a, filter));
  const whole = !filter.q.trim() && !filter.section;
  const groups = _hubGroups(shown, names);
  const list = (whole ? _hubDraftDecks(filter.deck) : "")
    + _hubFold("Missing", missing.length, _hubMissing(missing, names))
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, names))
    + groups.map((g) => `<section class="hub-group"><h3><label><input type="checkbox" data-group="${escapeHtml(g.id)}">`
      + `<span>${escapeHtml(g.title)}</span><span class="help hub-count"></span></label></h3>`
      + `<ul class="cards">${_hubSorted(g.indices.map((i) => shown[i]), hubSortEl.value, _hubData.cards, hubSortDirEl.value)
        .map((a) => _hubActionRow(a, a.i, _hubData.cards, decks)).join("")}</ul></section>`).join("");
  if (list) return list;
  if (whole) return emptyStateHtml("Nothing to do", filter.deck ? `${names[filter.deck]} is finished.` : "Press Done to save.");
  return emptyStateHtml("No matches", "Nothing to do matches that filter.");
}

function _hubPaintTicks() {
  if (!_hubTodoOn || !_hubDraft) return;
  const actions = _hubDraft.actions;
  for (const section of hubCardsListEl.querySelectorAll(".hub-group")) {
    const boxes = section.querySelectorAll("input[data-i]");
    let on = 0;
    for (const box of boxes) {
      box.checked = actions[box.dataset.i].ticked;
      on += box.checked;
    }
    const head = section.querySelector("input[data-group]");
    head.checked = on === boxes.length;
    head.indeterminate = on > 0 && on < boxes.length;
    section.querySelector(".hub-count").textContent = `${on} / ${boxes.length}`;
  }
  const left = [...hubCardsListEl.querySelectorAll("input[data-i]:not(:checked)")].map((box) => actions[box.dataset.i]);
  const draw = left.reduce((n, a) => n + a.marks.length, 0);
  const move = left.filter((a) => a.from.place !== a.to.place || a.from.deck_id !== a.to.deck_id).length;
  // The To do button has the total, so the cards are counted again only under a filter.
  $("#hubSummary").textContent = [left.length < _hubLeft() && plural(left.length, "card"), draw && plural(draw, "mark"), move && plural(move, "move")]
    .filter(Boolean).join(" · ");
  $("#hubTodoBtn").textContent = _hubTodoLabel();
  _hubPaintTickButton();
  const ticked = actions.filter((a) => a.ticked).length;
  const done = $('#hubTodoActions [data-hub="done"]');
  done.textContent = ticked ? `Done · ${ticked}` : "Done";
  done.disabled = actions.length > 0 && !ticked;
  $('#hubTodoActions [data-hub="discard"]').hidden = !_hubDraft.added.length && !_hubDraft.retired.length;
}

function _hubTick(indices, value) {
  const changes = {};
  for (const i of indices) {
    const a = _hubDraft.actions[i];
    if (a.ticked === value) continue;
    a.ticked = value;
    changes[a.key] = value;
  }
  _hubPaintTicks();
  if (Object.keys(changes).length) _hubTicks.set(changes);
}

// What Done was pressed on. The server refuses anything else.
function _hubShown(draft) {
  return {
    base_version: draft.base_version,
    list_id: draft.list_id,
    ticks: draft.actions.filter((a) => a.ticked).map((a) => a.key),
  };
}

async function _hubDone(btn) {
  btn.disabled = true;
  const shown = _hubShown(_hubDraft);
  await _hubTicks.start();
  if (_hubTicks.stuck()) {
    _hubPaintTicks();
    _hubSay(`Nothing was saved: ${plural(_hubTicks.stuck(), "tick")} not sent yet.`, true);
    return;
  }
  try {
    const { draft } = await _deckApiSend("/hub/draft/done", "POST", shown);
    if (draft) await _hubLoad();
    else await _hubGo("main", { deck: "pool" });
  } catch (err) {
    _hubPaintTicks();
    if (err.status !== 409) { _hubSay(err.message || "failed", true); return; }
    // A stale draft only gets a current base_version by being saved again.
    if (await _hubFetchDraft().then((d) => d && d.stale)) await _hubChangeDraft({}).catch(() => {});
    await _hubLoad();
    _hubSay("Nothing was saved: this list changed on another device. Check it and press Done again.", true);
  }
}

async function _hubUndo(btn) {
  btn.disabled = true;
  try {
    await _deckApiSend("/hub/undo", "POST", { base_version: _hubData.pool.version });
    _hubShowCards({}, true);
  } catch (err) {
    btn.disabled = false;
    _hubSay(err.message || "failed", true);
  }
}

async function _hubDiscard() {
  await _hubTicks.idle();
  if (_hubDraft.actions.some((a) => a.ticked) && !window.confirm("Discard the ticked list?")) return;
  try {
    await _deckApiSend("/hub/draft", "DELETE");
    _hubTicks.clear();
    _hubTodoOn = false;
    await _hubGo("main");
  } catch (err) {
    _hubSay(err.message || "failed", true);
  }
}

// ---- switch view ----

// What to do with the card, for its detail.
function _hubMoveText(item, names) {
  const place = _hubPlace(item, names);
  if (item.kind === "out") return `Take out → ${place}`;
  if (item.kind === "add") return `Add from ${place}`;
  if (item.kind === "held") return `In ${item.ready_decks.map((i) => names[i]).join(", ")}`;
  return item.to_do ? "To do" : "Missing";
}

function _hubSwapRow(item, names, decks, stacked = false) {
  const card = _hubData.cards[item.oracle_id] || {};
  const sign = { out: "−", add: "+" }[item.kind];
  const where = stacked ? "" : sign ? _hubPlace(item, names) : _hubMoveText(item, names);
  return `<li class="hub-swap-${item.kind}" data-card="${escapeHtml(item.oracle_id)}" data-copy="${item.copy}" data-cross="${escapeHtml(`${item.kind}:${item.oracle_id}:${item.copy}`)}" tabindex="0">`
    + `<div class="name">${sign ? `<span class="inv-qty-badge">${sign}</span>` : ""}${_hubName(item)}`
    + `<span class="role-tags">${_hubCardChips({ marks: [], ...item }, decks)}</span></div>`
    + `${_hubMeta([where, _hubVersion(card, item.printing), _hubCopies(item), card.type_line])}</li>`;
}

// A Solo stack moves as one, so it is one row that opens.
function _hubSwapList(rows, names, decks) {
  const groups = [];
  for (const r of rows) {
    const stack = r.place === "solo" && (r.kind === "out" || r.kind === "add") ? `${r.kind} ${r.deck_id}` : "";
    const last = groups[groups.length - 1];
    if (last && last.stack === stack) last.rows.push(r);
    else groups.push({ stack, rows: [r] });
  }
  return groups.map(({ stack, rows: list }) => {
    const stacked = !!stack && list.length > 1;
    const body = `<ul class="cards">${list.map((r) => _hubSwapRow(r, names, decks, stacked)).join("")}</ul>`;
    const { kind } = list[0];
    return stacked
      ? `<details class="hub-fold hub-stack hub-swap-${kind}"><summary><span class="inv-qty-badge">${kind === "out" ? "−" : "+"}</span>`
        + `${escapeHtml(_hubPlace(list[0], names))} <span class="chip-count">${plural(list.length, "card")}</span>`
        + `${_hubButton("cross-stack", "Cross out", "btn--ghost btn--sm")}</summary>${body}</details>`
      : body;
  }).join("");
}

// Only for the eye: nothing is saved, and Done does not look at it.
function _hubCross(rows) {
  const keys = [...rows].map((li) => li.dataset.cross);
  const all = keys.every((k) => _hubCrossed.has(k));
  for (const k of keys) if (all) _hubCrossed.delete(k); else _hubCrossed.add(k);
  _hubPaintCrossed();
}

function _hubPaintCrossed() {
  const paint = (el, on) => {
    el.classList.toggle("hub-crossed", on);
    el.setAttribute("aria-description", on ? "Crossed out" : "");
  };
  for (const li of hubSwapListEl.querySelectorAll("[data-cross]")) paint(li, _hubCrossed.has(li.dataset.cross));
  for (const stack of hubSwapListEl.querySelectorAll(".hub-stack")) {
    paint(stack.querySelector("summary"), !stack.querySelector("[data-cross]:not(.hub-crossed)"));
  }
}

function _hubRenderSwitch() {
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const { from, to } = _hubArgs;
  const plan = _hubSwitchPlan(_hubSwap.items, _hubSwap.missing);
  const heading = from && to ? `Switching from ${names[from]} to ${names[to]}`
    : to ? `${_hubReady({ deck_id: to }) ? "Completing" : "Building"} ${names[to]}` : `Taking apart ${names[from]}`;
  const totals = [plan.out && `${plan.out} out`, plan.add && `${plan.add} in`, plan.stay && `${plan.stay} stay`,
    plan.held && `${plan.held} in other ready decks`];
  hubSwapBarEl.innerHTML = `<button type="button" class="icon-btn" data-hub="back" aria-label="Back">←</button>`
    + `<h2>${escapeHtml(heading)}</h2><span class="inv-summary">${totals.filter(Boolean).join(" · ")}</span>`
    + `<select id="hubSwapSort" aria-label="Sort">${hubSortEl.innerHTML}</select>`
    + `<button type="button" class="btn btn--primary" data-hub="swapped">Done</button>`;
  $("#hubSwapSort").value = hubSortEl.value;
  _hubList = plan.rows.map((r) => ({ id: r.oracle_id, copy: r.copy, move: { kind: r.kind, text: _hubMoveText(r, names) } }));
  hubSwapListEl.innerHTML = plan.rows.length
    ? _hubSwapList(plan.rows, names, decks)
    : emptyStateHtml("Nothing to move", "Both decks hold the same cards.");
  _hubPaintCrossed();
}

async function _hubSwitchCount(from, to) {
  const key = `${from}>${to}`;
  if (!_hubSwitchCounts.has(key)) {
    _hubSwitchCounts.set(key, api(`/hub/switch?${new URLSearchParams({ from, to })}`).then((swap) => {
      const plan = _hubSwitchPlan(swap.items, swap.missing);
      return plan.changes;
    }));
  }
  return _hubSwitchCounts.get(key);
}

// Counts arrive after the deck is shown; a failed one just leaves the name.
function _hubFillSwitchCounts(deckId) {
  for (const el of hubDetailEl.querySelectorAll("[data-switch]")) {
    const other = el.dataset.switch;
    const way = el.closest("[data-way]").dataset.way;
    _hubSwitchCount(...(way === "from" ? [other, deckId] : [deckId, other]))
      .then((n) => { el.textContent += ` · ${plural(n, "change")}`; }).catch(() => {});
  }
}

async function _hubSwitched(btn) {
  btn.disabled = true;
  try {
    await _deckApiSend("/hub/switch", "POST", { ..._hubArgs, list_id: _hubSwap.list_id });
    _urlPlace = null; // Back does not return to a finished list
    await _hubGo("main", { deck: _hubArgs.to || _hubArgs.from });
  } catch (err) {
    btn.disabled = false;
    if (err.status === 409) await _hubLoad();
    _hubSay(err.message || "failed", true);
  }
}

function _hubRender() {
  if (_currentTab === "hubcards") _hubRenderCards();
  else {
    const swap = _hubView === "switch";
    $("#hubPools").hidden = swap;
    $("#hubSwitch").hidden = hubSwapBarEl.hidden = !swap;
    if (swap) _hubRenderSwitch();
    else _hubRenderPools();
  }
  _hubRepaintPick();
  _syncUrl();
}

// ---- add decks ----

async function _hubOpenAdd() {
  const form = $("#hubAddForm");
  const listEl = $("#hubAddList");
  const filter = $("#hubAddFilter");
  filter.value = "";
  listEl.innerHTML = `<p class="loading">Loading…</p>`;
  form.querySelector("button[type=submit]").disabled = true;
  form.querySelector("button[type=submit]").textContent = "Add";
  hubAddDialogEl.showModal();
  try {
    const known = Object.fromEntries(((_hubData && _hubData.decks) || []).map((d) => [d.deck_id, d]));
    const decks = (await api("/hub/candidates")).data;
    listEl.innerHTML = decks.map((d) => `<label class="hub-row" data-name="${escapeHtml(`${d.name} ${d.commander || ""}`.toLowerCase())}">`
      + `<input type="checkbox" value="${escapeHtml(d.deck_id)}"><span class="hub-row-name">${escapeHtml(d.name)}`
      + `${_hubMeta([d.commander, d.in_pool ? `${d.in_pool} of ${d.cards} in the pool` : ""])}</span>`
      + `${known[d.deck_id] ? _hubChip(known[d.deck_id]) : ""}</label>`).join("")
      || `<div class="state-empty"><h3>No decks to add</h3><button type="button" class="btn btn--primary" data-hub-new="build">Build</button>`
        + ` <button type="button" class="btn" data-hub-new="decks">Import</button></div>`;
    filter.hidden = form.querySelector(".dialog-actions").hidden = !decks.length;
  } catch (err) {
    listEl.innerHTML = `<p class="state-error" role="alert">Error: ${escapeHtml(err.message || "network")}</p>`;
  }
}

$("#hubAddFilter").addEventListener("input", (e) => {
  const q = e.target.value.trim().toLowerCase();
  for (const row of $("#hubAddList").querySelectorAll("label")) row.hidden = !row.dataset.name.includes(q);
});
$("#hubAddList").addEventListener("click", (e) => {
  const to = e.target.closest("[data-hub-new]");
  if (!to) return;
  hubAddDialogEl.close();
  _setTab(to.dataset.hubNew);
  if (to.dataset.hubNew === "decks") $("#deckImportDialog").showModal();
});
$("#hubAddList").addEventListener("change", () => {
  const n = $("#hubAddList").querySelectorAll("input:checked").length;
  const btn = $("#hubAddForm button[type=submit]");
  btn.disabled = !n;
  btn.textContent = n ? `Add ${n}` : "Add";
});
$("#hubAddForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const add = [...$("#hubAddList").querySelectorAll("input:checked")].map((i) => i.value);
  if (!add.length) return;
  hubAddDialogEl.close();
  await _hubEdit({ add });
});

// ---- mark dialog ----

// The marks of the other decks, faded. Retired ones last: a new deck may already have the mark of one.
function _hubOthers(deck) {
  const own = (d) => d.mark_of === deck.deck_id && deck.saved_mark && _hubSameMark(d, deck.saved_mark);
  return _hubData.decks.filter((d) => d.deck_id !== deck.deck_id && !own(d)).map((d) => ({ ...d, other: true }))
    .sort((a, b) => (a.state === "retired") - (b.state === "retired"));
}

function _hubSameMark(a, b) {
  return a.spot === b.spot && a.stroke === b.stroke && a.colour.name === b.colour.name && a.colour.hex === b.colour.hex;
}

// Resolves to whether a mark was saved.
function _hubOpenMark(deckId) {
  const deck = _hubData.decks.find((d) => d.deck_id === deckId);
  const others = _hubOthers(deck);
  const actions = _hubDraft ? _hubDraft.actions : [];
  const saved = deck.saved_mark;
  // What was chosen for the cards with the old mark, when a change is already planned.
  const chosen = saved && !_hubSameMark(deck, saved) && deck.new_sleeves ? "sleeve" : "keep";
  const ticked = actions.filter((a) => a.ticked && (a.dropped.includes(deckId) || a.marks.some((m) => m.deck_id === deckId))).length;
  const colours = [..._hubData.pool.colours];
  if (!colours.some((c) => c.name === deck.colour.name && c.hex === deck.colour.hex)) colours.push(deck.colour);
  const form = $("#hubMarkForm");
  $("#hubMarkH").textContent = deck.name;
  form.innerHTML = `<div id="hubMarkPreview" class="hub-face" aria-live="polite"></div>`
    + `<div class="hub-spot"><label for="hubSpot">Spot</label><button type="button" class="btn" data-step="-1" aria-label="Previous spot">−</button>`
    + `<input id="hubSpot" type="number" min="1" max="56" required value="${deck.spot}"><button type="button" class="btn" data-step="1" aria-label="Next spot">+</button></div>`
    + `<fieldset class="hub-choices"><legend>Stroke</legend>${HUB_STROKES.map((s) => `<label><input type="radio" name="stroke" value="${s}"${s === deck.stroke ? " checked" : ""}><span>${s}</span></label>`).join("")}</fieldset>`
    + `<fieldset class="hub-choices"><legend>Pen</legend>${colours.map((c, i) => `<label><input type="radio" name="colour" value="${i}"${c.name === deck.colour.name && c.hex === deck.colour.hex ? " checked" : ""}>`
      + `<span><i class="hub-swatch" style="background:${_hubHex(c.hex)}"></i>${escapeHtml(c.name)}</span></label>`).join("")}</fieldset>`
    + `<fieldset id="hubOldInk" class="hub-choices" hidden><legend>Marked cards</legend>`
    + [["keep", "Draw beside"], ["sleeve", "New sleeve"]].map(([v, label]) =>
      `<label><input type="radio" name="old_ink" value="${v}"${v === chosen ? " checked" : ""}><span>${label}</span></label>`).join("")
    + `</fieldset><p id="hubReuse" role="status" hidden></p>`
    + `<p class="state-error" role="alert" hidden></p><div class="dialog-actions"><button type="submit">Save</button></div>`;
  const at = (spot, stroke) => others.find((d) => d.spot === spot && d.stroke === stroke);
  const read = () => {
    const spot = Math.min(56, Math.max(1, Number($("#hubSpot").value) || deck.spot));
    const stroke = form.querySelector("[name=stroke]:checked").value;
    const old = at(spot, stroke);
    const mark = {
      deck_id: deckId, spot, stroke, reuse: !!old,
      colour: old ? old.colour : colours[form.querySelector("[name=colour]:checked").value],
    };
    if (saved && deck.inked && !_hubSameMark(mark, saved)) {
      // The same stroke in another colour cannot sit beside the old one.
      const over = spot === saved.spot && stroke === saved.stroke;
      mark.old_ink = over ? "sleeve" : form.querySelector("[name=old_ink]:checked").value;
    }
    return mark;
  };
  const unchanged = (mark) => _hubSameMark(mark, deck) && (!mark.old_ink || mark.old_ink === chosen);
  const save = form.querySelector("[type=submit]");
  const paint = () => {
    const strokes = [...form.querySelectorAll("[name=stroke]")];
    const { spot } = read();
    for (const s of strokes) {
      const user = at(spot, s.value);
      s.disabled = !!user && (user.state !== "retired" || user.to_do > 0);
    }
    const free = strokes.find((s) => !at(spot, s.value)) || strokes.find((s) => !s.disabled);
    if (strokes.find((s) => s.checked).disabled && free) free.checked = true;
    const mark = read();
    const old = at(mark.spot, mark.stroke);
    const sleeves = (old && !(mark.spot === deck.spot && mark.stroke === deck.stroke)
      ? _hubSleeves(_hubData.cards, actions, old.deck_id, deckId) : 0) + (mark.old_ink === "sleeve" ? deck.inked : 0);
    $("#hubOldInk").hidden = !mark.old_ink || (mark.spot === saved.spot && mark.stroke === saved.stroke);
    form.querySelector("[name=colour]").closest("fieldset").hidden = !!old;
    $("#hubReuse").hidden = !old;
    $("#hubReuse").textContent = old ? (old.mark_of ? `Old mark of ${old.name}` : `Used by ${old.name}, retired`) : "";
    const same = _hubData.decks.filter((d) => _hubSameMark(d, mark)).map((d) => d.deck_id);
    const cost = saved && _hubSameMark(mark, saved) ? ""
      : sleeves ? plural(sleeves, "new sleeve") : plural(_hubToDraw(_hubData.cards, actions, same, deckId), "mark");
    save.disabled = !free;
    save.textContent = [old ? "Reuse" : mark.old_ink ? "Change" : "Save", cost,
      ticked && !unchanged(mark) && `clears ${plural(ticked, "tick")}`].filter(Boolean).join(" · ");
    $("#hubMarkPreview").innerHTML = _hubDrawing([...others.filter((d) => d !== old), mark], "");
  };
  form.oninput = paint;
  form.onclick = (e) => {
    const step = e.target.closest("[data-step]");
    if (!step) return;
    $("#hubSpot").value = ((read().spot - 1 + Number(step.dataset.step) + 56) % 56) + 1;
    paint();
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const mark = read();
    const same = unchanged(mark);
    try {
      if (!same) await _hubChangeDraft({ mark });
      hubMarkDialogEl.close("saved");
      if (!same) await _hubLoad();
      (_currentTab === "hub" ? hubDetailEl : hubCardsListEl).querySelector(`[data-hub="mark"][data-deck="${CSS.escape(deckId)}"]`)?.focus();
    } catch (err) {
      const error = form.querySelector(".state-error");
      error.textContent = err.message || "failed";
      error.hidden = false;
    }
  };
  paint();
  hubMarkDialogEl.returnValue = "";
  hubMarkDialogEl.showModal();
  return new Promise((resolve) => {
    hubMarkDialogEl.addEventListener("close", () => resolve(hubMarkDialogEl.returnValue === "saved"), { once: true });
  });
}

// ---- card detail ----

function _hubLookup(name) {
  if (!_hubLookups.has(name)) {
    const url = `/cards/named?exact=${encodeURIComponent(name)}&fields=id,image_uris.normal,card_faces.0.image_uris.normal`;
    _hubLookups.set(name, api(url).catch((err) => { _hubLookups.delete(name); throw err; }));
  }
  return _hubLookups.get(name);
}

function _hubPickPane() {
  return _currentTab === "hubcards" ? $("#hubCardDetail") : $("#hubSwapDetail");
}

function _hubCardNote(pane, text) {
  const note = pane.querySelector(".state-error");
  note.textContent = text;
  note.hidden = !text;
}

// The outline is drawn first and stays unless an image really loads.
function _hubPaintFace(pane, name, marks, printing) {
  const face = pane.querySelector(".hub-face");
  const paint = (href) => { face.innerHTML = _hubDrawing(marks, href); };
  paint("");
  _hubCardNote(pane, "");
  if (_hubFace === "image") {
    const current = () => face.isConnected && _hubFace === "image";
    const fail = () => { if (current()) _hubCardNote(pane, "Image not available"); };
    (printing ? Promise.resolve(printing) : _hubLookup(name)).then((card) => {
      const url = card.image_uris?.normal || card.card_faces?.[0]?.image_uris?.normal;
      if (!url) { fail(); return; }
      const img = new Image();
      img.onload = () => { if (current()) paint(url); };
      img.onerror = fail;
      img.src = url;
    }).catch(fail);
  }
}

function _hubAt(pick) {
  return _hubList.findIndex((e) => _hubSame(e, pick));
}

function _hubStepsHtml(at) {
  if (at < 0) return "";
  const button = (step, label, icon) => `<button type="button" data-hub="step" data-step="${step}" aria-label="${label}"`
    + `${_hubList[at + step] ? "" : " disabled"}>${icon}</button>`;
  return `<span class="hub-steps">${button(-1, "Previous card", "←")}`
    + `<span>${at + 1} / ${_hubList.length}</span>${button(1, "Next card", "→")}</span>`;
}

function _hubStep(step, focus = true) {
  const at = _hubAt(_hubPick) + step;
  const next = _hubList[at];
  if (!next) return;
  if (_currentTab === "hubcards" && !_hubTodoOn) {
    const page = Math.floor(at / HUB_PAGE_SIZE) + 1;
    if (page !== _hubPage) { _hubPage = page; _hubRenderCards(); }
  }
  _hubSelect(next.id, next.copy);
  const pane = _hubPickPane();
  if (focus) (pane.querySelector(`[data-step="${step}"]:not(:disabled)`) || pane.querySelector("[data-step]:not(:disabled)"))?.focus();
  const row = document.querySelector("#hubCardsList li.selected, #hubSwapList li.selected");
  const fold = row && row.closest("details");
  if (fold) fold.open = true;
  if (row) row.scrollIntoView({ block: "nearest" });
}

// Left and right arrows step too, unless a field, the splitter or a dialog uses them.
function _hubArrow(e) {
  const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (!step || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (e.target.closest('input:not([type="checkbox"], [name=hubFace]), select, textarea, [role="separator"]')) return;
  if (document.querySelector("dialog[open]")) return;
  if (!_hubPickPane().querySelector(`[data-step="${step}"]:not(:disabled)`)?.offsetParent) return;
  e.preventDefault();
  const onFace = e.target.name === "hubFace";
  _hubStep(step, false);
  if (onFace) _hubPickPane().querySelector("[name=hubFace]:checked").focus();
}

// The versions owned; the pressed one is in this sleeve.
function _hubVersionsHtml(card, view) {
  if (!card.printings.length || !view.id) return "";
  return `<div class="printings-strip" role="group" aria-label="Version">`
    + `${card.printings.map((p) => _printingThumb(p, p.id === view.printing)).join("")}</div>`
    + _hubOwnedLines(card.printings.find((p) => p.id === view.printing)).map((l) => `<p class="help">${escapeHtml(l)}</p>`).join("");
}

async function _hubPickVersion(btn) {
  const { id, copy } = _hubPick;
  const card = _hubData.cards[id];
  const view = card.copies.find((c) => c.copy === copy);
  const printing = card.printings[[...btn.parentElement.children].indexOf(btn)].id;
  if (printing === view.printing) return;
  try {
    await _deckApiSend(`/hub/cards/${id}`, "PATCH", { id: view.id, printing });
    await _hubLoad();
    _hubPickPane().querySelector('.printing[aria-pressed="true"]')?.focus({ preventScroll: true });
  } catch (err) {
    _hubCardNote(_hubPickPane(), err.message || "failed");
  }
}

// The to-do of the card shown, while its page belongs to the to-do list.
function _hubPickAction() {
  return (_currentTab === "hubcards" && _hubTodoOn && _hubPick && _hubDraft
    && _hubDraft.actions.find((a) => _hubSame({ id: a.oracle_id, copy: a.copy }, _hubPick))) || null;
}

// What to do with the card, above its drawing.
function _hubTodoHead(a, names) {
  return `<div class="hub-todo-head"><p class="hub-move">${escapeHtml(_hubMove(a.from, a.to, a, names))}</p>`
    + (a.marks.length ? `<p>Draw <span class="role-tags">${a.marks.map((m) => _hubChip(m, true, true, " hub-to-draw")).join("")}</span></p>` : "")
    + `${_hubButton("tick", "")}</div>`;
}

function _hubPaintTickButton() {
  const btn = $('#hubCardDetail [data-hub="tick"]');
  const a = btn && _hubPickAction();
  if (!a) return;
  btn.textContent = a.ticked ? "✓ Ticked" : "Tick";
  btn.setAttribute("aria-pressed", String(a.ticked));
  btn.classList.toggle("btn--primary", !a.ticked);
}

// Ticks the card shown and goes on to the next one without a tick, from the top again at the end.
function _hubTickPick() {
  const a = _hubPickAction();
  if (!a) return;
  _hubTick([_hubDraft.actions.indexOf(a)], !a.ticked);
  const at = _hubAt(_hubPick);
  const left = [..._hubList.keys()].filter((i) => _hubDraft.actions.some((x) => !x.ticked && _hubSame({ id: x.oracle_id, copy: x.copy }, _hubList[i])));
  const next = left.find((i) => i > at) ?? left[0];
  if (!a.ticked || next === undefined) return;
  _hubStep(next - at, false);
  $('#hubCardDetail [data-hub="tick"]')?.focus();
}

function _hubPaintPick() {
  const pane = _hubPickPane();
  const strip = pane.querySelector(".printings-strip");
  const scrolled = strip && pane.dataset.picked === _hubPick.id ? strip.scrollLeft : null;
  pane.dataset.picked = _hubPick.id;
  const at = _hubAt(_hubPick);
  const move = at >= 0 && _hubList[at].move;
  const card = _hubData.cards[_hubPick.id];
  const view = { ...(card.copies.find((c) => c.copy === _hubPick.copy) || card.copies[0]), of: card.copies.length };
  const sleeve = _hubDraft && _hubDraft.actions.some((a) => a.new_sleeve && a.oracle_id === _hubPick.id && a.copy === view.copy);
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const marks = view.marks.filter((i) => decks[i]).map((i) => ({ ...decks[i], draw: view.draw.includes(i), other: decks[i].state === "retired" }));
  const todo = _hubPickAction();
  const lines = [
    [todo ? "" : _hubPlaceText(view, names), _hubCopies(view)].filter(Boolean).join(" · "),
    view.place === "missing" ? `For ${view.decks.map((i) => names[i]).join(", ")}` : "",
    view.commander_of.length ? `Commander of ${view.commander_of.map((i) => names[i]).join(", ")}` : "",
  ].filter(Boolean);
  pane.innerHTML = `<div class="detail-header"><h2>${escapeHtml(card.name)}</h2>`
    + `<div class="detail-actions">${_hubStepsHtml(at)}<button type="button" data-hub="details">Card details</button></div></div>`
    + `<p class="typeline">${sleeve ? `<strong>New sleeve</strong> · ` : ""}${escapeHtml(card.type_line || "")}</p>`
    + (todo ? _hubTodoHead(todo, names) : "")
    + (move ? `<p class="hub-move hub-swap-${move.kind}">${escapeHtml(move.text)}</p>` : "")
    + `<div class="hub-card"><div${marks.length ? "" : " hidden"}><div class="hub-face"></div><p class="state-error" role="status" hidden></p>`
    + `<fieldset class="hub-choices"><legend class="visually-hidden">Show</legend>`
    + ["outline", "image"].map((v) => `<label><input type="radio" name="hubFace" value="${v}"${v === _hubFace ? " checked" : ""}><span>${v === "image" ? "Image" : "Outline"}</span></label>`).join("")
    + `</fieldset></div><div>${_hubVersionsHtml(card, view)}${lines.map((l) => `<p>${escapeHtml(l)}</p>`).join("")}`
    + `${_hubMarkList(marks)}</div></div>`;
  _hubPaintTickButton();
  _hubPaintFace(pane, card.name, marks, card.printings.find((p) => p.id === view.printing));
  const now = pane.querySelector(".printings-strip");
  if (now) now.scrollLeft = scrolled ?? Math.max(0, now.querySelector('[aria-pressed="true"]')?.offsetLeft - now.offsetLeft || 0);
}

function _hubSelect(id, copy) {
  if (!_hubData.cards[id]) return;
  _hubPick = { id, copy: copy || _hubData.cards[id].copies[0].copy };
  history.replaceState({ ...history.state, pick: _hubPick }, "");
  for (const li of document.querySelectorAll("#hubCardsList li[data-card], #hubSwapList li[data-card]")) {
    li.classList.toggle("selected", _hubSame(_hubPick, { id: li.dataset.card, copy: Number(li.dataset.copy) }));
  }
  _hubPaintPick();
  _hubPickPane().scrollTop = 0;
}

function _hubClearPick() {
  _hubPick = null;
  for (const id of ["#hubCardDetail", "#hubSwapDetail"]) $(id).innerHTML = DETAIL_PLACEHOLDER;
}

// After a reload the picked card may be gone.
function _hubRepaintPick() {
  if (_hubPick && _hubData.cards[_hubPick.id]) _hubPaintPick();
  else _hubClearPick();
}

function _hubDetails() {
  const pane = _hubPickPane();
  _hubLookup(_hubData.cards[_hubPick.id].name).then((c) => openCardDialog(c.id))
    .catch(() => _hubCardNote(pane, "Card details not available"));
}

// ---- pen colours (Settings default and the pool's own) ----

function _hubColourEditor(el, scope, colours, onSaved = () => {}) {
  const list = colours.map((c) => ({ ...c }));
  let saving = Promise.resolve();
  const fail = (msg) => {
    const error = el.querySelector(".state-error");
    error.textContent = msg;
    error.hidden = !msg;
  };
  const save = () => {
    const names = list.map((c) => c.name.trim().toLowerCase());
    if (names.some((n) => !n) || new Set(names).size !== names.length) { fail("Give each colour its own name."); return; }
    fail("");
    const body = { scope, colours: list.map((c) => ({ ...c })) };
    saving = saving.then(() => _deckApiSend("/hub/colours", "PUT", body))
      .then((r) => onSaved(r.colours))
      .catch((err) => fail(`Not saved: ${err.message || "network"}`));
  };
  const render = () => {
    el.innerHTML = `<ul class="hub-colours">${list.map((c, i) => `<li data-i="${i}">`
      + `<input type="color" value="${_hubHex(c.hex)}" data-f="hex" aria-label="Colour ${i + 1}">`
      + `<input type="text" value="${escapeHtml(c.name)}" data-f="name" maxlength="40" aria-label="Name of colour ${i + 1}">`
      + `<button type="button" class="icon-btn" data-drop aria-label="Remove ${escapeHtml(c.name)}"${list.length < 2 ? " disabled" : ""}>✕</button></li>`).join("")}</ul>`
      + `<button type="button" class="btn" data-more${list.length >= 12 ? " disabled" : ""}>Add colour</button>`
      + `<p class="state-error" role="alert" hidden></p>`;
  };
  el.onchange = (e) => {
    const row = e.target.closest("li[data-i]");
    if (!row) return;
    list[row.dataset.i][e.target.dataset.f] = e.target.value.trim();
    save();
  };
  el.onclick = (e) => {
    const drop = e.target.closest("[data-drop]");
    if (drop) list.splice(Number(drop.closest("li").dataset.i), 1);
    else if (e.target.closest("[data-more]")) {
      let n = list.length + 1;
      while (list.some((c) => c.name.toLowerCase() === `colour ${n}`)) n++;
      list.push({ name: `colour ${n}`, hex: "#1e88e5" });
    } else return;
    render();
    save();
  };
  render();
}

async function _hubLoadDefaultColours() {
  const el = $("#hubDefaultColours");
  try {
    _hubColourEditor(el, "default", (await api("/hub")).default_colours);
  } catch (err) {
    el.innerHTML = `<p class="state-error" role="alert">Error: ${escapeHtml(err.message || "network")}</p>`;
  }
}

// ---- Deck builder ----

// The builder works without the Hub, so a failure only leaves the labels out.
async function _hubLoadPool() {
  try { _hubPool = await api("/hub"); } catch (_e) { return; }
  _hubPoolNames = _hubShortNames(_hubPool.decks);
  for (const el of document.querySelectorAll("[data-hub-where]")) el.outerHTML = _hubWhereTag(el.dataset.hubWhere);
  _hubPaintCount();
  const opt = $("#bsHubOpt");
  if (opt && opt.hidden && _hubHasDecks()) {
    opt.hidden = false;
    if ($("#bsHub").checked) _runBuildSearch();
  }
  if (_build.step === _REVIEW_STEP) _renderReviewSummary();
}

function _hubHasDecks() {
  return !!_hubPool && _hubPool.decks.some((d) => d.state !== "retired");
}

function _hubPaintCount() {
  const el = $("#buildHubCount");
  if (el) el.textContent = _hubBuildCount();
}

// Where the Hub has a card, for its detail in the other sections.
async function _hubPlaceInto({ oracle_id: id, name }, el) {
  const pool = await api(`/hub?q=${encodeURIComponent(name)}`).catch(() => null);
  const where = pool && pool.cards[id] && _hubWhere(pool.cards[id], _hubShortNames(pool.decks));
  if (!where || !el.isConnected) return;
  const line = document.createElement("div");
  line.innerHTML = `In the Hub: <a href="?tab=hubcards&amp;q=${encodeURIComponent(name)}">${escapeHtml(where)}</a>`;
  el.append(line);
}

// After an import: the pool's cards that are no longer owned.
async function _hubMissingHtml() {
  const pool = await api("/hub").catch(() => null);
  const n = pool ? pool.missing.length : 0;
  return n ? ` <a href="?tab=hubcards&amp;section=missing">${plural(n, "Hub card")} missing</a>.` : "";
}

// After a new deck is saved, once there is a pool to add it to.
function _hubAddButton(deckId) {
  return _hubHasDecks()
    ? `<button type="button" class="btn btn--sm" data-hub-update="${escapeHtml(deckId)}">Add to pool</button>` : "";
}

// After a save: the way to bring the pool up to the version just saved.
async function _hubUpdateButton(deckId) {
  const member = await _hubMembership(deckId).catch(() => null);
  return member && member.update
    ? `<button type="button" class="btn btn--sm" data-hub-update="${escapeHtml(deckId)}">${_hubUpdateLabel(member)}</button>` : "";
}

function _hubUpdateLabel(d) {
  return `Update the Hub · ${plural(d.update.cards, "change")}`;
}

// The empty tag stays, so the pool can fill it in when it loads.
function _hubWhereTag(oracleId) {
  if (!oracleId) return "";
  const card = _hubPool && _hubPool.cards[oracleId];
  const text = card ? _hubWhere(card, _hubPoolNames, _build.sourceId) : "";
  return `<span class="hub-where" data-hub-where="${escapeHtml(oracleId)}">${escapeHtml(text)}</span>`;
}

function _hubBuildCount() {
  if (!_hubHasDecks() || !_build.commander) return "";
  const list = [..._buildCmdNames().map((n) => [n, 1]), ...Object.entries(_build.deck)];
  const n = _hubHas(_hubPool.cards, list.map(([name, qty]) => [(_cardMetaCache[name.toLowerCase()] || {}).oracle_id, qty]));
  return ` · ${n} in the Hub`;
}

// ---- Library deck header ----

async function _hubMembership(deckId) {
  const data = await api("/hub");
  return data.decks.find((d) => d.deck_id === deckId && d.state !== "retired");
}

async function _hubDeckButton(deckId) {
  const member = await _hubMembership(deckId).catch(() => null);
  const btn = $("#deckHubBtn");
  if (!btn || _deckSelectedId !== deckId) return;
  btn.textContent = member && member.update ? _hubUpdateLabel(member) : member ? "In pool" : "Add to pool";
  btn.dataset.member = member && !member.update ? "1" : "";
  btn.hidden = false;
}

async function _hubFromLibrary(btn) {
  const deckId = _deckSelectedId;
  if (btn.dataset.member) {
    await _hubGo("main", { deck: deckId });
    return;
  }
  btn.disabled = true;
  try {
    await _hubAdd([deckId]);
  } catch (err) {
    btn.disabled = false;
    _deckStatus(deckLibStatusEl, err.message || "failed", true);
  }
}

// What to add to the delete question: a deck with a mark loses it. A ready one is taken apart first.
async function _hubDeleteNote(deckId) {
  const member = await _hubMembership(deckId).catch(() => null);
  if (member && member.ready) throw new Error(`Take ${member.name} apart in the Hub first`);
  return member && member.state !== "not_marked" ? " It is in the Hub pool: its mark will be retired." : "";
}

// ---- events ----

async function _hubClick(e) {
  const section = e.target.closest("[data-hub-section]");
  if (section) { _hubShowCards({ deck: section.dataset.for, section: section.dataset.hubSection }); return; }
  const crossed = e.target.closest("[data-cross]");
  if (crossed && !e.target.closest(".hub-name")) { _hubCross([crossed]); return; }
  const card = e.target.closest("[data-card]");
  if (card) {
    const copy = Number(card.dataset.copy) || undefined;
    if (hubDetailEl.contains(card)) _hubShowCards({ deck: _hubDeck }, false, { id: card.dataset.card, copy });
    else _hubSelect(card.dataset.card, copy);
    return;
  }
  const version = e.target.closest(".printing");
  if (version) { await _hubPickVersion(version); return; }
  const row = e.target.closest("[data-hub-deck]");
  if (row && !hubListEl.contains(row)) { await _hubGo("main", { deck: row.dataset.hubDeck }); return; }
  if (row) {
    _hubDeck = row.dataset.hubDeck;
    _hubRender();
    // The list was rebuilt, so put focus back where the keyboard user was.
    hubListEl.querySelector(`[data-hub-deck="${CSS.escape(_hubDeck)}"]`)?.focus();
    return;
  }
  const btn = e.target.closest("[data-hub]");
  if (!btn) return;
  const id = btn.dataset.deck || _hubDeck;
  const action = btn.dataset.hub;
  if (action === "add") await _hubOpenAdd();
  else if (action === "todo") {
    const filter = _hubDeck && _hubDeck !== "pool" ? { deck: _hubDeck } : {};
    if (_hubData.draft) _hubShowCards(filter, true);
    else await _hubEdit({}, filter);
  }
  else if (action === "toggle-todo") {
    if (!_hubTodoOn && !_hubDraft) { await _hubEdit({}); return; }
    _hubTodoOn = !_hubTodoOn;
    _hubRender();
  } else if (action === "back") {
    _urlPlace = null;
    await _hubGo("main", { deck: _hubArgs.to || _hubArgs.from });
  } else if (action === "step") _hubStep(Number(btn.dataset.step));
  else if (action === "tick") _hubTickPick();
  else if (action === "cross-stack") _hubCross(btn.closest(".hub-stack").querySelectorAll("[data-cross]"));
  else if (action === "build") await _hubGo("switch", { to: id });
  else if (action === "apart") await _hubGo("switch", { from: id });
  else if (action === "switch") await _hubSwitchWith(btn.dataset.way, btn.dataset.switch);
  else if (action === "undo") await _hubUndo(btn);
  else if (action === "tools") {
    btn.setAttribute("aria-expanded", String($("#hubCardsForm").classList.toggle("tools-open")));
  } else if (action === "retire") await _hubEdit({ retire: [id] });
  else if (action === "readd") await _hubEdit({ add: [id] });
  else if (action === "remove") await _hubEdit({ remove: [id] }, null);
  else if (action === "mark") _hubOpenMark(id);
  else if (action === "done") await _hubDone(btn);
  else if (action === "discard") await _hubDiscard();
  else if (action === "swapped") await _hubSwitched(btn);
  else if (action === "details") _hubDetails();
}

function _hubChange(e) {
  const box = e.target;
  if (box.id === "hubDeckSel" || box.id === "hubSectionSel") {
    _hubFilter[box.id === "hubDeckSel" ? "deck" : "section"] = box.value;
    _hubRenderCards();
    _syncUrl();
  } else if (box.matches(".hub-switch-pick")) {
    if (box.value) _hubSwitchWith(box.dataset.way, box.value);
  } else if (box.id === "hubSwapSort") {
    hubSortEl.value = box.value;
    hubSortEl.dispatchEvent(new Event("change", { bubbles: true }));
    $("#hubSwapSort").focus();
  } else if (box.name === "hubFace") {
    _hubFace = box.value;
    try { localStorage.setItem(HUB_FACE_KEY, _hubFace); } catch (_e) { /* private mode */ }
    _hubPaintPick();
    _hubPickPane().querySelector("[name=hubFace]:checked").focus();
  } else if (box.matches("#hubCardsList input[data-i]")) _hubTick([box.dataset.i], box.checked);
  else if (box.matches("#hubCardsList input[data-group]")) {
    const id = box.dataset.group;
    if (!_hubGroupTicked.has(id)) _hubGroupTicked.set(id, new Set());
    const rows = [...box.closest(".hub-group").querySelectorAll("input[data-i]")].map((i) => _hubDraft.actions[i.dataset.i]);
    const keys = new Set(_hubGroupKeys(_hubGroupTicked.get(id), rows, box.checked));
    _hubTick([..._hubDraft.actions.keys()].filter((i) => keys.has(_hubDraft.actions[i].key)), box.checked);
  }
}

for (const pane of [hubPaneEl, hubCardsPaneEl]) {
  pane.addEventListener("click", _hubClick);
  pane.addEventListener("change", _hubChange);
  // Back on a phone shows the list again, so nothing stays selected.
  pane.addEventListener("detailclose", () => {
    if (_currentTab === "hub" && _hubView === "main") _hubDeck = null;
    else _hubPick = null;
    _syncUrl();
  });
  pane.addEventListener("keydown", (e) => {
    if ((e.key !== "Enter" && e.key !== " ") || !e.target.matches("li[tabindex]")) return;
    e.preventDefault();
    e.target.click();
  });
}
document.addEventListener("keydown", _hubArrow);
hubQEl.addEventListener("input", () => _hubFind(250));
for (const [id, step] of [["#hubPrev", -1], ["#hubNext", 1]]) {
  $(id).addEventListener("click", () => { _hubPage += step; _hubRenderCards(); hubCardsListEl.scrollTop = 0; });
}
$("#hubCardsForm").addEventListener("submit", (e) => { e.preventDefault(); _hubFind(0); });
_wireListSort("hub", hubSortEl, hubSortDirEl, () => { if (_hubData) _hubRender(); });
$("#tabHub").addEventListener("click", () => { _hubView = "main"; _setTab("hub"); });
$("#tabHubCards").addEventListener("click", () => _setTab("hubcards"));
