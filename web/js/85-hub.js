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
const HUB_SECTIONS = { shared: "Shared", solo: "Solo", basics: "Basic lands", missing: "Missing", unused: "Unused, with ink" };
const HUB_FACE_KEY = "bx.hubFace.v1";

let _hubData = null;
let _hubDraft = null;
let _hubSwap = null;
let _hubView = "main"; // Pools menu: "main" or "switch"
let _hubDeck = null; // selected deck id, or "pool"
let _hubArgs = { from: null, to: null };
let _hubFilter = { deck: "", section: "" };
let _hubTodoOn = false;
let _hubMatch = null; // oracle ids the server matched, when the text is search syntax
let _hubPick = null; // { id, action, at } shown in the card detail
let _hubList = []; // { id, action, move } of the cards listed, in order, for previous and next
const HUB_PAGE_SIZE = 50;
let _hubPage = 1;
let _hubPageFor = ""; // the filter and sort that page belongs to
let _hubSwitchCounts = new Map(); // "from>to" -> cards that move
let _hubSeq = 0;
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
function _hubChip(deck, named = false, inked = true) {
  return `<span class="role-tag hub-tag${inked ? "" : " no-ink"}" style="--ink:${_hubHex(deck.colour.hex)}">${deck.spot} ${deck.stroke}`
    + `<span${named ? "" : ` class="visually-hidden"`}> ${escapeHtml(deck.colour.name)}</span></span>`;
}

function _hubPlace(where, names) {
  if (where.place === "solo") return `Solo · ${names[where.deck_id] || "deck"}`;
  return where.place === "shared" ? "Shared" : "Collection";
}

function _hubGroups(actions, names) {
  const groups = new Map();
  actions.forEach((a, i) => {
    const from = _hubPlace(a.from, names);
    const to = _hubPlace(a.to, names);
    const title = from === to ? from : `${from} → ${to}`;
    const id = JSON.stringify([a.from, a.to]);
    if (!groups.has(id)) groups.set(id, { title, actions: [], indices: [] });
    groups.get(id).actions.push(a);
    groups.get(id).indices.push(i);
  });
  return [...groups.values()];
}

function _hubCopies({ copies, of }) {
  if (copies < of) return `${copies} of ${of} copies`;
  return copies > 1 ? `${copies} copies` : "";
}

// One PATCH at a time, so quick ticks arrive in order; a failure reverts to the saved value.
function _hubTickQueue(send, revert) {
  const saved = new Map();
  let next = new Map();
  let running = null;
  async function drain() {
    while (next.size) {
      const batch = next;
      next = new Map();
      try {
        await send(Object.fromEntries(batch));
        for (const [k, v] of batch) saved.set(k, v);
      } catch (err) {
        const back = [...batch.keys()].filter((k) => !next.has(k));
        if (back.length) revert(back.map((k) => [k, saved.get(k) || false]), err);
      }
    }
  }
  return {
    load(entries) { for (const [k, v] of entries) saved.set(k, v); },
    set(ticks) {
      for (const [k, v] of Object.entries(ticks)) next.set(k, v);
      running = running || drain().finally(() => { running = null; });
      return running;
    },
    idle: () => running || Promise.resolve(),
    unsent: () => Object.fromEntries(next),
  };
}

// The Switch list: what comes out, then what goes in, then what cannot be moved.
// Shared before Solo, which moves as one stack; a basic counts once, as the difference.
function _hubSwitchPlan(items, missing, sorted = _hubSortedList) {
  const basics = new Map();
  const moves = [];
  let stay = 0;
  for (const item of items) {
    if (item.action === "keep") stay += item.copies;
    else if (!item.basic || item.action === "in_ready_deck") moves.push(item);
    else {
      const net = basics.get(item.name) || { ...item, copies: 0 };
      net.copies += item.action === "add" ? item.copies : -item.copies;
      basics.set(item.name, net);
      if (item.action === "take_out") stay += Math.min(item.copies, items
        .filter((i) => i.name === item.name && i.action === "add").reduce((n, i) => n + i.copies, 0));
    }
  }
  for (const b of basics.values()) {
    if (b.copies) moves.push({ ...b, action: b.copies > 0 ? "add" : "take_out", copies: Math.abs(b.copies) });
  }
  const pick = (kind, action, place) => sorted(moves.filter((m) => m.action === action && (!place || m.place === place)))
    .map((m) => ({ ...m, kind }));
  const rows = [...pick("out", "take_out", "shared"), ...pick("out", "take_out", "solo"),
    ...pick("add", "add", "shared"), ...pick("add", "add", "solo"), ...pick("held", "in_ready_deck"),
    ...sorted(missing).map((m) => ({ ...m, kind: "missing" }))];
  const total = (kind) => rows.filter((r) => r.kind === kind).reduce((n, r) => n + r.copies, 0);
  const [out, add, held] = [total("out"), total("add"), total("held")];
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
    if (sort === "marks") return (item.result || card.marks || []).length;
    return 0;
  };
  const way = dir === "desc" ? -1 : 1;
  return [...items].sort((a, b) => way * (value(a) - value(b))
    || (sort === "name" ? way : 1) * a.name.localeCompare(b.name));
}

// Where each card is and for which decks: card id -> [{ section, decks: { id: copies }, copies }].
function _hubEntries(data) {
  const out = new Map();
  const add = (id, section, decks, copies, planned = false) =>
    out.set(id, [...(out.get(id) || []), { section, decks, copies, planned }]);
  for (const c of data.sections.shared) {
    for (const copy of c.copies) add(c.oracle_id, "shared", Object.fromEntries(copy.marks.map((d) => [d, 1])), 1);
  }
  for (const s of data.sections.solo) for (const c of s.cards) add(c.oracle_id, "solo", { [s.deck_id]: c.copies }, c.copies);
  const stacks = new Map(data.sections.basics.map((b) => [b.oracle_id, { decks: {}, copies: b.copies }]));
  for (const d of data.decks) {
    for (const b of d.basics || []) {
      if (!stacks.has(b.oracle_id)) stacks.set(b.oracle_id, { decks: {}, copies: b.copies });
      stacks.get(b.oracle_id).decks[d.deck_id] = b.copies;
    }
  }
  for (const [id, b] of stacks) add(id, "basics", b.decks, b.copies);
  for (const m of data.missing) add(m.oracle_id, "missing", Object.fromEntries(m.deck_ids.map((d) => [d, m.copies])), m.copies);
  for (const u of data.unused) add(u.oracle_id, "unused", {}, u.copies);
  // What the draft changes is found under where the card will be too.
  for (const [id, c] of Object.entries(data.cards)) {
    const known = out.get(id) || [];
    if (known.some((e) => e.section === "basics") || (known.length && !c.from && !c.draw.length)) continue;
    if (c.place === "shared") add(id, "shared", Object.fromEntries(c.marks.map((d) => [d, 1])), 1, true);
    else if (c.place === "solo") add(id, "solo", { [c.deck_id]: 1 }, 1, true);
  }
  return out;
}

function _hubFiltered(cards, entries, { q = "", match = null, deck = "", section = "" }) {
  const text = q.trim().toLowerCase();
  const rows = [];
  for (const [id, card] of Object.entries(cards)) {
    if (match ? !match.has(id) : !card.name.toLowerCase().includes(text)) continue;
    const hits = (entries.get(id) || []).filter((e) => (!deck || e.decks[deck]) && (!section || e.section === section));
    const saved = hits.filter((e) => !e.planned);
    if (!hits.length && (deck || section)) continue;
    const n = (saved.length ? saved : hits).reduce((sum, e) => sum + (deck ? e.decks[deck] : e.copies), 0);
    rows.push({ ...card, oracle_id: id, n });
  }
  return rows;
}

// A move concerns a section or a Solo deck at either end.
function _hubActionShown(a, entries, { q = "", match = null, deck = "", section = "" }) {
  if (match ? !match.has(a.oracle_id) : !a.name.toLowerCase().includes(q.trim().toLowerCase())) return false;
  const basics = (entries.get(a.oracle_id) || []).find((e) => e.section === "basics");
  if (deck && !(basics && basics.decks[deck]) && ![a.from.deck_id, a.to.deck_id, ...a.result].includes(deck)
    && !a.marks.some((m) => m.deck_id === deck)) return false;
  return !section || (basics ? section === "basics" : [a.from.place, a.to.place].includes(section));
}

// A to-do row shows the marks of its own copies, which may not be copy 1.
function _hubCardView(card, action) {
  if (!action) return card;
  const { from, to } = action;
  return {
    ...card, place: to.place, deck_id: to.deck_id, marks: action.result,
    draw: action.marks.map((m) => m.deck_id),
    from: from.place === to.place && from.deck_id === to.deck_id ? null : from,
    copies: action.copies, of: action.of,
  };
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
  const stroke = (cls) => (m) => `<path class="${cls}" transform="scale(1.1)" d="${_hubStencilPath(m.stroke)}"/>`;
  const fresh = marks.filter((m) => m.draw);
  return `<svg viewBox="-8 -7 81 104" aria-hidden="true" focusable="false">`
    + (href ? `<image href="${escapeHtml(href)}" width="65" height="90" preserveAspectRatio="none"/>` : "")
    + _hubNumbers(marks.map((m) => m.spot))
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
    + `${m.state === "retired" ? `<span class="deck-branch-chip-sm">Retired</span>` : ""}`
    + `${m.draw ? `<strong>To draw</strong>` : ""}`
    + `<button type="button" class="hub-name" data-hub-deck="${escapeHtml(m.deck_id)}">${escapeHtml(m.name)}</button></li>`;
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
  if (mark) Object.assign(added.get(mark.deck_id) || {}, mark);
  return { added: [...added.values()], retired: [...retired] };
}

// ---- data ----

// keepalive lets a tick survive a reload, but browsers refuse such a body over 64 KB.
function _hubPatch(ticks) {
  const keepalive = new Blob([JSON.stringify({ ticks })]).size < 60000;
  return _deckApiSend("/hub/draft/ticks", "PATCH", { ticks }, { keepalive });
}

const _hubTicks = _hubTickQueue(
  (ticks) => _hubPatch(ticks).then(() => _hubSay("")),
  (entries, err) => {
    const back = new Map(entries);
    for (const a of (_hubDraft && _hubDraft.actions) || []) {
      if (back.has(a.key)) a.ticked = back.get(a.key);
    }
    _hubPaintTicks();
    _hubSay(`Not saved: ${err.message || "network"}`, true);
  },
);
window.addEventListener("pagehide", () => {
  const ticks = _hubTicks.unsent();
  if (Object.keys(ticks).length) _hubPatch(ticks).catch(() => {});
});

function _hubSay(msg, isError) {
  for (const id of ["#hubStatus", "#hubCardsStatus"]) _deckStatus($(id), msg, isError);
}

function _hubFetchDraft() {
  return api("/hub/draft").catch((err) => {
    if (err.status === 404) return null;
    throw err;
  });
}

function _hubUrlSuffix() {
  const p = new URLSearchParams();
  const put = (values) => { for (const [k, v] of Object.entries(values)) if (v) p.set(k, v); };
  if (_currentTab === "hubcards") put({ q: hubQEl.value.trim(), ..._hubFilter, todo: _hubTodoOn ? "1" : "" });
  else if (_hubView === "switch") put({ view: "switch", ..._hubArgs });
  else put({ deck: _hubDeck });
  return p.toString() ? `&${p}` : "";
}

function _hubStateFromUrl(params, tab) {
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

async function _hubLoad() {
  const seq = ++_hubSeq;
  try {
    await _hubTicks.idle();
    const data = await api("/hub");
    const draft = data.draft ? await _hubFetchDraft() : null;
    let swap = null;
    if (_hubView === "switch") {
      try {
        swap = await api(`/hub/switch?${_hubSwitchQuery()}`);
      } catch (err) {
        if (seq !== _hubSeq) return;
        _hubView = "main";
        _hubSay(err.message, true);
      }
    }
    if (seq !== _hubSeq) return;
    _hubData = data;
    _hubSwitchCounts = new Map();
    _hubDraft = draft;
    _hubSwap = swap;
    if (!draft) _hubTodoOn = false;
    if (draft) _hubTicks.load(draft.actions.map((a) => [a.key, a.ticked]));
    _hubRender();
    if (_HUB_SYNTAX.test(hubQEl.value)) _hubFindSyntax();
  } catch (err) {
    if (seq !== _hubSeq) return;
    _hubSay(`Error: ${err.message || "network"}`, true);
  }
}

async function _hubGo(view, { deck = null, from = null, to = null } = {}) {
  _hubView = view;
  _hubDeck = deck;
  _hubArgs = { from, to };
  _hubPick = null;
  _hubSay("");
  _setTab("hub");
  if (view === "switch") $("#hubSwapDetail").innerHTML = DETAIL_PLACEHOLDER;
}

function _hubShowCards(filter = {}, todo = false) {
  _hubFilter = { deck: "", section: "", ...filter };
  _hubTodoOn = todo;
  _hubMatch = null;
  hubQEl.value = "";
  _hubClearPick();
  _hubSay("");
  _setTab("hubcards");
}

// Serialised, so two quick changes don't overwrite each other.
function _hubChangeDraft(change) {
  const run = async () => {
    await _hubTicks.idle();
    // The draft 404s when there is none, so ask the overview first.
    const current = (await api("/hub")).draft ? await _hubFetchDraft() : null;
    const body = _hubDraftBody(current, change);
    const draft = await _deckApiSend("/hub/draft", "PUT", body);
    if (!draft.added.length && !draft.retired.length && !draft.actions.length) {
      await _deckApiSend("/hub/draft", "DELETE");
    }
  };
  const result = _hubChain.then(run);
  _hubChain = result.catch(() => {});
  return result;
}

async function _hubEdit(change, todo = true) {
  try {
    await _hubChangeDraft(change);
    if (todo) _hubShowCards({}, true);
    else await _hubLoad();
  } catch (err) {
    _hubSay(err.message || "failed", true);
  }
}

// ---- main view ----

function _hubNames() {
  return Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d.name]));
}

function _hubDeckRow(d) {
  const state = { not_marked: "Not marked", retiring: "Retiring", retired: "Retired" }[d.state];
  const meta = [d.commanders.map((c) => c.name).filter(Boolean).join(" · "), d.cards ? plural(d.cards, "card") : "", state];
  return `<li class="${d.deck_id === _hubDeck ? "selected" : ""}" data-hub-deck="${escapeHtml(d.deck_id)}" tabindex="0">`
    + `<div class="name">${escapeHtml(d.name)}<span class="role-tags">${_hubChip(d)}</span>`
    + `${d.ready ? ` <span class="deck-current">Ready</span>` : ""}</div>`
    + `<div class="meta">${meta.filter(Boolean).map((m) => `<span>${escapeHtml(m)}</span>`).join("")}</div></li>`;
}

function _hubRenderList() {
  const current = _hubData.decks.filter((d) => d.state !== "retired");
  const retired = _hubData.decks.filter((d) => d.state === "retired");
  if (!_hubData.decks.length && !_hubData.draft) {
    hubListEl.innerHTML = `<div class="state-empty"><h3>No decks yet</h3>`
      + `<button type="button" class="btn btn--primary" data-hub="add">Add decks</button></div>`;
    return;
  }
  hubListEl.innerHTML = `<ul class="cards"><li class="${_hubDeck === "pool" ? "selected" : ""}" data-hub-deck="pool" tabindex="0">`
    + `<div class="name">${escapeHtml(_hubPoolName())}</div>`
    + `<div class="meta"><span>${plural(current.length, "deck")}</span><span>${plural(_hubData.counts.total, "card")}</span></div></li>`
    + `${current.map(_hubDeckRow).join("")}${retired.map(_hubDeckRow).join("")}</ul>`;
}

function _hubFold(title, count, body, open = false) {
  if (!count) return "";
  return `<details class="hub-fold" data-fold="${escapeHtml(title)}"${open ? " open" : ""}>`
    + `<summary>${escapeHtml(title)} <span class="chip-count">${count}</span></summary>${body}</details>`;
}

function _hubName(c, extra = "") {
  return c.oracle_id
    ? `<button type="button" class="hub-name" data-card="${escapeHtml(c.oracle_id)}"${extra}>${escapeHtml(c.name)}</button>`
    : escapeHtml(c.name);
}

function _hubCardList(cards, extra = () => "") {
  return `<ul class="hub-cards">${_hubSortedList(cards).map((c) => `<li><span>${_hubName(c)}`
    + `${c.copies > 1 ? ` ×${c.copies}` : ""}</span>${extra(c)}</li>`).join("")}</ul>`;
}

function _hubMissing(missing, names) {
  return _hubCardList(missing, (c) => `<span class="help">${escapeHtml(c.deck_ids.map((i) => names[i]).join(", "))}</span>`);
}

function _hubUnresolved(list, names) {
  return _hubCardList(list, (c) => `<span class="help">${escapeHtml(names[c.deck_id] || "")}</span>`);
}

function _hubPoolName() {
  return (_hubData.pool && _hubData.pool.name) || "Pool";
}

// Each count opens the Cards menu with that filter, so both always agree.
function _hubCounts(deck = "") {
  const rows = Object.entries(HUB_SECTIONS).map(([section, label]) => {
    const n = _hubFiltered(_hubData.cards, _hubEntries(_hubData), { deck, section }).reduce((sum, r) => sum + r.n, 0);
    return n ? `<li data-hub-section="${section}" data-for="${escapeHtml(deck)}" tabindex="0"><span class="name">${label}</span><span class="help">${n}</span></li>` : "";
  });
  return `<ul class="cards hub-counts">${rows.join("")}</ul>`;
}

function _hubTodoButton() {
  const draft = _hubData.draft;
  if (draft) return _hubButton("todo", `To do ${draft.ticked} / ${draft.actions}`, "btn--primary");
  return _hubData.pending ? _hubButton("start", `To do ${_hubData.pending}`, "btn--primary") : "";
}

function _hubPoolHtml() {
  const { counts, unresolved, pool } = _hubData;
  const todo = _hubTodoButton();
  return `<div class="detail-header"><h2>${escapeHtml(_hubPoolName())}</h2></div>`
    + `<p class="typeline">${plural(counts.total, "card")} · ${plural(counts.marks, "mark")}</p>`
    + `<div class="hub-actions">${todo}${_hubButton("add", "Add decks", todo ? "" : "btn--primary")}</div>`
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

function _hubDeckHtml(d) {
  const names = _hubNames();
  const readyIds = _hubData.ready.map((r) => r.deck_id);
  const buttons = [];
  if (d.state === "marked" && d.ready) {
    const others = _hubData.decks.filter((o) => o.state === "marked" && !o.ready).map((o) => o.deck_id);
    buttons.push(_hubButton("apart", "Take apart", "btn--primary"), _hubSwitchPick("to", others, names));
  } else if (d.state === "marked") {
    buttons.push(_hubButton("build", "Build", "btn--primary"));
    buttons.push(_hubSwitchPick("from", readyIds, names));
    buttons.push(_hubButton("retire", "Retire", "btn--ghost"));
  } else if (d.state === "not_marked") {
    buttons.push(_hubButton("todo", "To do", "btn--primary"), _hubButton("remove", "Remove", "btn--ghost"));
  } else if (d.state === "retiring") {
    buttons.push(_hubButton("todo", "To do", "btn--primary"), _hubButton("remove", "Keep in pool", "btn--ghost"));
  } else if (!d.deleted) buttons.push(_hubButton("readd", "Add again", "btn--primary"));
  const unresolved = _hubData.unresolved.filter((u) => u.deck_id === d.deck_id);
  const commanders = d.commanders.map((c) => c.name).filter(Boolean).join(" · ");
  return `<div class="detail-header"><h2>${escapeHtml(d.name)}</h2></div>`
    + `<p class="typeline">${escapeHtml([commanders, d.cards ? plural(d.cards, "card") : "", d.deleted ? "Deck deleted" : ""].filter(Boolean).join(" · "))}</p>`
    + (d.deleted ? ""
      : `<div class="hub-actions">${buttons.join("")}<a class="btn btn--ghost" href="?tab=decks&amp;deck=${encodeURIComponent(d.deck_id)}">Open deck</a></div>`)
    + `<div class="hub-card hub-deck-card"><div><div class="hub-face">${_hubDrawing([d], "")}</div>`
    + `<p class="hub-face-name">${d.spot} ${d.stroke} ${escapeHtml(d.colour.name)}</p></div><div>`
    + (d.state === "retired" ? "" : _hubCounts(d.deck_id))
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, names))
    + `</div></div>`;
}

function _hubRenderPools() {
  const empty = !_hubData.decks.length && !_hubData.draft;
  const phone = matchMedia("(max-width: 768px)").matches;
  if (_hubDeck !== "pool" && !_hubData.decks.some((d) => d.deck_id === _hubDeck)) _hubDeck = null;
  if (!_hubDeck && !phone && !empty) _hubDeck = "pool";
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

function _hubPlaceText(view, names) {
  if (view.place === "missing") return "Missing";
  return view.from ? `${_hubPlace(view.from, names)} → ${_hubPlace(view, names)}` : _hubPlace(view, names);
}

function _hubMeta(parts) {
  return `<div class="meta">${parts.filter(Boolean).map((p) => `<span>${escapeHtml(p)}</span>`).join("")}</div>`;
}

// A Solo card whose mark is not drawn yet shows its deck's tag without the fill.
function _hubCardChips(c, decks) {
  return c.marks.filter((i) => decks[i]).map((i) => _hubChip(decks[i])).join("")
    + (c.place === "solo" && decks[c.deck_id] && !c.marks.includes(c.deck_id) ? _hubChip(decks[c.deck_id], false, false) : "");
}

function _hubCardRow(c, names, decks, basic) {
  return `<li class="${_hubPick && _hubPick.id === c.oracle_id ? "selected" : ""}" data-card="${escapeHtml(c.oracle_id)}" tabindex="0">`
    + `<div class="name"><span class="inv-qty-badge">${c.n}×</span>${escapeHtml(c.name)}<span class="role-tags">${_hubCardChips(c, decks)}</span></div>`
    + _hubMeta([
      basic ? "Basic lands" : _hubPlaceText(c, names),
      c.commander_of.length ? "Commander" : "",
      c.draw.length ? `${c.draw.length} to draw` : "",
      c.ready_decks.length ? "Ready" : "",
      c.type_line,
    ])
    + `${_listSortInfo(c, hubSortEl, hubSortDirEl)}</li>`;
}

function _hubActiveFilter() {
  return { q: hubQEl.value, match: _HUB_SYNTAX.test(hubQEl.value) ? _hubMatch : null, ..._hubFilter };
}

function _hubSortedList(items) {
  return _hubSorted(items, hubSortEl.value, _hubData.cards, hubSortDirEl.value);
}

function _hubOptions(sel, options, value) {
  sel.innerHTML = options.map(([v, label]) =>
    `<option value="${escapeHtml(v)}"${v === value ? " selected" : ""}>${escapeHtml(label)}</option>`).join("");
}

function _hubRenderCards() {
  const entries = _hubEntries(_hubData);
  const current = _hubData.decks.filter((d) => d.state !== "retired");
  if (!current.some((d) => d.deck_id === _hubFilter.deck)) _hubFilter.deck = "";
  if (!(_hubFilter.section in HUB_SECTIONS)) _hubFilter.section = "";
  const used = new Set([...entries.values()].flat().map((e) => e.section));
  _hubOptions($("#hubDeckSel"), [["", "All decks"], ...current.map((d) => [d.deck_id, d.name])], _hubFilter.deck);
  _hubOptions($("#hubSectionSel"), [["", "All sections"], ...Object.entries(HUB_SECTIONS)
    .filter(([v]) => ["shared", "solo", "basics", _hubFilter.section].includes(v) || used.has(v))], _hubFilter.section);
  const btn = $("#hubTodoBtn");
  btn.hidden = !_hubData.draft && !_hubData.pending;
  btn.textContent = `To do ${_hubData.draft ? _hubData.draft.actions : _hubData.pending}`;
  btn.setAttribute("aria-pressed", String(_hubTodoOn));
  $("#hubTodoActions").hidden = !_hubTodoOn;
  if (_hubTodoOn) {
    $("#hubPager").hidden = true;
    hubCardsListEl.innerHTML = _hubTodoHtml(entries);
    _hubList = [...hubCardsListEl.querySelectorAll("[data-action]")]
      .map((el) => ({ id: el.dataset.card, action: el.dataset.action }));
    _hubPaintTicks();
    return;
  }
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const rows = _hubSortedList(_hubFiltered(_hubData.cards, entries, _hubActiveFilter()));
  const basic = (id) => (entries.get(id) || []).some((e) => e.section === "basics");
  $("#hubSummary").textContent = `${plural(rows.reduce((n, r) => n + r.n, 0), "card")} · ${formatInt(rows.length)} unique`;
  _hubList = rows.map((c) => ({ id: c.oracle_id }));
  const shownFor = JSON.stringify([_hubActiveFilter().q, _hubFilter, hubSortEl.value, hubSortDirEl.value]);
  if (shownFor !== _hubPageFor) _hubPage = 1;
  _hubPageFor = shownFor;
  const pages = Math.max(1, Math.ceil(rows.length / HUB_PAGE_SIZE));
  _hubPage = Math.min(_hubPage, pages);
  $("#hubPager").hidden = pages === 1;
  $("#hubPageInfo").textContent = pagerRange(_hubPage, HUB_PAGE_SIZE, rows.length);
  $("#hubPrev").disabled = _hubPage === 1;
  $("#hubNext").disabled = _hubPage === pages;
  const page = rows.slice((_hubPage - 1) * HUB_PAGE_SIZE, _hubPage * HUB_PAGE_SIZE);
  hubCardsListEl.innerHTML = rows.length
    ? `<ul class="cards">${page.map((c) => _hubCardRow(c, names, decks, basic(c.oracle_id))).join("")}</ul>`
    : _hubData.decks.length ? emptyStateHtml("No matches", "No pool card matches that filter.")
      : `<div class="state-empty"><h3>No decks yet</h3><button type="button" class="btn btn--primary" data-hub="add">Add decks</button></div>`;
}

// Names filter what is loaded; search syntax needs the server.
async function _hubFindSyntax() {
  const seq = ++_hubMatchSeq;
  try {
    const found = await api(`/hub?q=${encodeURIComponent(hubQEl.value.trim())}`);
    if (seq !== _hubMatchSeq) return;
    _hubMatch = new Set(Object.keys(found.cards));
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

function _hubDraftDecks() {
  const names = _hubNames();
  const added = _hubDraft.added.map((d) => {
    const mark = d.fixed
      ? `<span class="hub-mark-fixed">${_hubChip(d, true)}</span>`
      : `<button type="button" class="btn hub-mark-btn" data-hub="mark" data-deck="${escapeHtml(d.deck_id)}" aria-label="Change mark of ${escapeHtml(d.name)}: ${d.spot} ${d.stroke} ${escapeHtml(d.colour.name)}">${_hubChip(d, true)}</button>`;
    return `<li>${mark}<span>${escapeHtml(d.name)}</span><button type="button" class="icon-btn" data-hub="remove" data-deck="${escapeHtml(d.deck_id)}" aria-label="Remove ${escapeHtml(d.name)}">✕</button></li>`;
  });
  const retired = _hubDraft.retired.map((id) => `<li><span class="deck-branch-chip-sm">Retiring</span>`
    + `<span>${escapeHtml(names[id] || "")}</span>${_hubButton("remove", "Keep", "btn--sm", ` data-deck="${escapeHtml(id)}"`)}</li>`);
  const rows = [...added, ...retired].join("");
  return rows ? `<ul class="hub-draft">${rows}</ul>` : "";
}

function _hubActionRow(a, i, cards) {
  const card = cards[a.oracle_id] || {};
  const notes = [
    _hubCopies(a),
    a.new_sleeve ? "New sleeve" : "",
    a.ready_decks.length ? "Ready" : "",
    card.type_line,
  ].filter(Boolean).map((n) => `<span>${escapeHtml(n)}</span>`).join("");
  return `<li class="hub-tick"><label class="hub-hit"><input type="checkbox" data-i="${i}" aria-label="${escapeHtml(a.name)}"></label>`
    + `<div class="name">${_hubName(a, ` data-action="${i}"`)}<span class="role-tags">${a.marks.map((m) => _hubChip(m, true)).join("")}</span></div>`
    + `<div class="meta">${notes}</div></li>`;
}

function _hubMissingShown(m, { q = "", match = null, deck = "", section = "" }) {
  if (match ? !match.has(m.oracle_id) : !m.name.toLowerCase().includes(q.trim().toLowerCase())) return false;
  return (!deck || m.deck_ids.includes(deck)) && (!section || section === "missing");
}

function _hubTodoHtml(entries) {
  const names = _hubNames();
  const filter = _hubActiveFilter();
  const { actions } = _hubDraft;
  const missing = _hubDraft.missing.filter((m) => _hubMissingShown(m, filter));
  const unresolved = _hubDraft.unresolved.filter((u) => _hubMissingShown({ ...u, deck_ids: [u.deck_id] }, filter));
  const shown = actions.map((a, i) => ({ ...a, i })).filter((a) => _hubActionShown(a, entries, filter));
  const whole = !filter.q.trim() && !filter.deck && !filter.section;
  const groups = _hubGroups(shown, names);
  return (whole ? _hubDraftDecks() : "")
    + _hubFold("Missing", missing.reduce((n, m) => n + m.copies, 0), _hubMissing(missing, names), true)
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, names), true)
    + groups.map((g, n) => `<section class="hub-group"><h3><label><input type="checkbox" data-group="${n}">`
      + `<span>${escapeHtml(g.title)}</span><span class="help hub-count"></span></label></h3>`
      + `<ul class="cards">${_hubSorted(g.indices.map((i) => shown[i]), hubSortEl.value, _hubData.cards, hubSortDirEl.value)
        .map((a) => _hubActionRow(a, a.i, _hubData.cards)).join("")}</ul></section>`).join("")
    + (whole || groups.length || missing.length || unresolved.length ? "" : emptyStateHtml("No matches", "Nothing to do matches that filter."));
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
  const { marks_to_draw, cards_to_move } = _hubDraft.summary;
  $("#hubSummary").textContent = `${actions.filter((a) => a.ticked).length} / ${actions.length}`
    + ` · ${plural(marks_to_draw, "mark")} · ${plural(cards_to_move, "move")}`;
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

async function _hubDone(btn) {
  const left = _hubDraft.actions.filter((a) => !a.ticked).length;
  if (left && !window.confirm(`${left} not ticked. Save anyway?`)) return;
  btn.disabled = true;
  await _hubTicks.idle();
  try {
    await _deckApiSend("/hub/draft/done", "POST", { base_version: _hubDraft.base_version });
    _hubTodoOn = false;
    await _hubGo("main");
  } catch (err) {
    btn.disabled = false;
    if (err.status !== 409) { _hubSay(err.message || "failed", true); return; }
    // A stale draft only gets a current base_version by being saved again.
    if (await _hubFetchDraft().then((d) => d && d.stale)) await _hubChangeDraft({}).catch(() => {});
    await _hubLoad();
    _hubSay("The pool changed. The list was reloaded.", true);
  }
}

async function _hubDiscard() {
  await _hubTicks.idle();
  if (_hubDraft.actions.some((a) => a.ticked) && !window.confirm("Discard the ticked list?")) return;
  try {
    await _deckApiSend("/hub/draft", "DELETE");
    _hubTodoOn = false;
    await _hubGo("main");
  } catch (err) {
    _hubSay(err.message || "failed", true);
  }
}

// ---- switch view ----

// "−1× Take out → Shared", for the card detail.
function _hubMoveText(item, names) {
  const place = item.basic ? "Basic lands" : _hubPlace(item, names);
  if (item.kind === "out") return `−${item.copies}× Take out → ${place}`;
  if (item.kind === "add") return `+${item.copies}× Add from ${place}`;
  return item.kind === "held" ? `In ${item.ready_decks.map((i) => names[i]).join(", ")}` : "Missing";
}

function _hubSwapRow(item, names, decks) {
  const card = _hubData.cards[item.oracle_id] || { marks: [] };
  const sign = { out: "−", add: "+" }[item.kind] || "";
  const where = item.kind === "missing" ? "Missing"
    : item.kind === "held" ? `In ${item.ready_decks.map((i) => names[i]).join(", ")}`
      : item.basic ? "Basic lands" : _hubPlace(item, names);
  return `<li class="hub-swap-${item.kind}" data-card="${escapeHtml(item.oracle_id)}" tabindex="0">`
    + `<div class="name"><span class="inv-qty-badge">${sign}${item.copies}×</span>${escapeHtml(item.name)}`
    + `<span class="role-tags">${_hubCardChips({ ...card, place: item.place, deck_id: item.deck_id }, decks)}</span></div>`
    + `${_hubMeta([where, card.type_line])}</li>`;
}

function _hubRenderSwitch() {
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const { from, to } = _hubArgs;
  const plan = _hubSwitchPlan(_hubSwap.items, _hubSwap.missing);
  const heading = from && to ? `Switching from ${names[from]} to ${names[to]}`
    : to ? `Building ${names[to]}` : `Taking apart ${names[from]}`;
  const totals = [plan.out && `${plan.out} out`, plan.add && `${plan.add} in`, plan.stay && `${plan.stay} stay`,
    plan.held && `${plan.held} in other ready decks`];
  hubSwapBarEl.innerHTML = `<button type="button" class="icon-btn" data-hub="back" aria-label="Back">←</button>`
    + `<h2>${escapeHtml(heading)}</h2><span class="inv-summary">${totals.filter(Boolean).join(" · ")}</span>`
    + `<select id="hubSwapSort" aria-label="Sort">${hubSortEl.innerHTML}</select>`
    + `<button type="button" class="btn btn--primary" data-hub="swapped">Done</button>`;
  $("#hubSwapSort").value = hubSortEl.value;
  _hubList = plan.rows.map((r) => ({ id: r.oracle_id, move: { kind: r.kind, text: _hubMoveText(r, names) } }));
  hubSwapListEl.innerHTML = plan.rows.length
    ? `<ul class="cards">${plan.rows.map((r) => _hubSwapRow(r, names, decks)).join("")}</ul>`
    : emptyStateHtml("Nothing to move", "Both decks hold the same cards.");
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
    await _deckApiSend("/hub/switch", "POST", _hubArgs);
    await _hubGo("main", { deck: _hubArgs.to || _hubArgs.from });
  } catch (err) {
    btn.disabled = false;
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

async function _hubAllDecks() {
  const decks = [];
  for (let page = 1; ; page++) {
    const list = await api(`/decks?limit=200&sort=updated&page=${page}`);
    decks.push(...(list.data || []));
    if (!list.has_more) return decks;
  }
}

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
    const decks = (await _hubAllDecks()).filter((d) => !known[d.id] || known[d.id].state === "retired");
    listEl.innerHTML = decks.map((d) => `<label class="hub-row" data-name="${escapeHtml(d.name.toLowerCase())}">`
      + `<input type="checkbox" value="${escapeHtml(d.id)}"><span class="hub-row-name">${escapeHtml(d.name)}</span>`
      + `${known[d.id] ? _hubChip(known[d.id]) : ""}</label>`).join("") || `<p class="empty">No decks to add.</p>`;
  } catch (err) {
    listEl.innerHTML = `<p class="state-error" role="alert">Error: ${escapeHtml(err.message || "network")}</p>`;
  }
}

$("#hubAddFilter").addEventListener("input", (e) => {
  const q = e.target.value.trim().toLowerCase();
  for (const row of $("#hubAddList").querySelectorAll("label")) row.hidden = !row.dataset.name.includes(q);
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

function _hubOpenMark(deckId) {
  const deck = _hubDraft.added.find((d) => d.deck_id === deckId);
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
    + `<p class="state-error" role="alert" hidden></p><div class="dialog-actions"><button type="submit">Save</button></div>`;
  const read = () => ({
    deck_id: deckId,
    spot: Math.min(56, Math.max(1, Number($("#hubSpot").value) || deck.spot)),
    stroke: form.querySelector("[name=stroke]:checked").value,
    colour: colours[form.querySelector("[name=colour]:checked").value],
  });
  const paint = () => { $("#hubMarkPreview").innerHTML = _hubDrawing([read()], ""); };
  form.oninput = paint;
  form.onclick = (e) => {
    const step = e.target.closest("[data-step]");
    if (!step) return;
    $("#hubSpot").value = ((read().spot - 1 + Number(step.dataset.step) + 56) % 56) + 1;
    paint();
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      await _hubChangeDraft({ mark: read() });
      hubMarkDialogEl.close();
      await _hubLoad();
      hubCardsListEl.querySelector(`[data-hub="mark"][data-deck="${CSS.escape(deckId)}"]`)?.focus();
    } catch (err) {
      const error = form.querySelector(".state-error");
      error.textContent = err.message || "failed";
      error.hidden = false;
    }
  };
  paint();
  hubMarkDialogEl.showModal();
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
function _hubPaintFace(pane, name, marks) {
  const face = pane.querySelector(".hub-face");
  const paint = (href) => { face.innerHTML = _hubDrawing(marks, href); };
  paint("");
  _hubCardNote(pane, "");
  if (_hubFace === "image") {
    const current = () => face.isConnected && _hubFace === "image";
    const fail = () => { if (current()) _hubCardNote(pane, "Image not available"); };
    _hubLookup(name).then((card) => {
      const url = card.image_uris?.normal || card.card_faces?.[0]?.image_uris?.normal;
      if (!url) { fail(); return; }
      const img = new Image();
      img.onload = () => { if (current()) paint(url); };
      img.onerror = fail;
      img.src = url;
    }).catch(fail);
  }
}

// Where a pick is in the list. A card can be listed twice, so its last place wins if it still fits.
function _hubAt(pick) {
  const same = (e) => e && e.id === pick.id && e.action === pick.action;
  return same(_hubList[pick.at]) ? pick.at : _hubList.findIndex(same);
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
  _hubSelect(next.id, next.action, at);
  const pane = _hubPickPane();
  if (focus) (pane.querySelector(`[data-step="${step}"]:not(:disabled)`) || pane.querySelector("[data-step]:not(:disabled)"))?.focus();
  document.querySelector("#hubCardsList li.selected, #hubSwapList li.selected")?.scrollIntoView({ block: "nearest" });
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

function _hubPaintPick() {
  const pane = _hubPickPane();
  const at = _hubAt(_hubPick);
  const move = at >= 0 && _hubList[at].move;
  const card = _hubData.cards[_hubPick.id];
  const action = _hubPick.action === undefined ? null : _hubDraft && _hubDraft.actions[_hubPick.action];
  const view = _hubCardView(card, action);
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const marks = view.marks.filter((i) => decks[i]).map((i) => ({ ...decks[i], draw: view.draw.includes(i) }));
  const copies = action ? _hubCopies(view) : view.copies > 1 ? `${view.copies} copies` : "";
  const lines = [
    [_hubPlaceText(view, names), copies].filter(Boolean).join(" · "),
    view.commander_of.length ? `Commander of ${view.commander_of.map((i) => names[i]).join(", ")}` : "",
    view.ready_decks.length ? `Ready: ${view.ready_decks.map((i) => names[i]).join(", ")}` : "",
  ].filter(Boolean);
  pane.innerHTML = `<div class="detail-header"><h2>${escapeHtml(card.name)}</h2>`
    + `<div class="detail-actions">${_hubStepsHtml(at)}<button type="button" data-hub="details">Card details</button></div></div>`
    + `<p class="typeline">${escapeHtml(card.type_line || "")}</p>`
    + (move ? `<p class="hub-move hub-swap-${move.kind}">${escapeHtml(move.text)}</p>` : "")
    + `<div class="hub-card"><div><div class="hub-face"></div><p class="state-error" role="status" hidden></p>`
    + `<fieldset class="hub-choices"><legend class="visually-hidden">Show</legend>`
    + ["outline", "image"].map((v) => `<label><input type="radio" name="hubFace" value="${v}"${v === _hubFace ? " checked" : ""}><span>${v === "image" ? "Image" : "Outline"}</span></label>`).join("")
    + `</fieldset></div><div>${lines.map((l) => `<p>${escapeHtml(l)}</p>`).join("")}`
    + `${_hubMarkList(marks) || "<p>No marks</p>"}</div></div>`;
  _hubPaintFace(pane, card.name, marks);
}

function _hubSelect(id, action, at) {
  if (!_hubData.cards[id]) return;
  _hubPick = { id, action, at };
  for (const li of document.querySelectorAll("#hubCardsList li[data-card], #hubSwapList li[data-card]")) li.classList.toggle("selected", li.dataset.card === id);
  _hubPaintPick();
  _hubPickPane().scrollTop = 0;
}

function _hubClearPick() {
  _hubPick = null;
  for (const id of ["#hubCardDetail", "#hubSwapDetail"]) $(id).innerHTML = DETAIL_PLACEHOLDER;
}

// After a reload the picked card may be gone, and its to-do row renumbered.
function _hubRepaintPick() {
  if (_hubPick && _hubPick.action === undefined && _hubData.cards[_hubPick.id]) _hubPaintPick();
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

// ---- Library deck header ----

async function _hubMembership(deckId) {
  const data = await api("/hub");
  return data.decks.find((d) => d.deck_id === deckId && d.state !== "retired");
}

async function _hubDeckButton(deckId) {
  const member = await _hubMembership(deckId).catch(() => null);
  const btn = $("#deckHubBtn");
  if (!btn || _deckSelectedId !== deckId) return;
  btn.textContent = member ? "In pool" : "Add to pool";
  btn.dataset.member = member ? "1" : "";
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
    await _hubChangeDraft({ add: [deckId] });
    _hubShowCards({}, true);
  } catch (err) {
    btn.disabled = false;
    _deckStatus(deckLibStatusEl, err.message || "failed", true);
  }
}

// A deck with a mark loses nothing on delete, but the mark is retired.
async function _hubRetiresMark(deckId) {
  const member = await _hubMembership(deckId).catch(() => null);
  return !!member && member.state !== "not_marked";
}

// ---- events ----

async function _hubClick(e) {
  const section = e.target.closest("[data-hub-section]");
  if (section) { _hubShowCards({ deck: section.dataset.for, section: section.dataset.hubSection }); return; }
  const card = e.target.closest("[data-card]");
  if (card) {
    const at = card.parentElement.closest("#hubSwapList") ? [...card.parentElement.children].indexOf(card) : undefined;
    _hubSelect(card.dataset.card, card.dataset.action, at);
    return;
  }
  const row = e.target.closest("[data-hub-deck]");
  if (row && !hubListEl.contains(row)) { await _hubGo("main", { deck: row.dataset.hubDeck }); return; }
  if (row) {
    _hubDeck = row.dataset.hubDeck;
    _hubRender();
    // The list was rebuilt, so put focus back where the keyboard user was.
    hubListEl.querySelector(`[data-hub-deck="${CSS.escape(_hubDeck)}"]`)?.focus();
    return;
  }
  // Back on a phone: the layout shows the list again, so nothing stays selected.
  if (e.target.closest(".split-back")) {
    if (_currentTab === "hub" && _hubView === "main") _hubDeck = null;
    else _hubPick = null;
    _syncUrl();
    return;
  }
  const btn = e.target.closest("[data-hub]");
  if (!btn) return;
  const id = btn.dataset.deck || _hubDeck;
  const action = btn.dataset.hub;
  if (action === "add") await _hubOpenAdd();
  else if (action === "todo") _hubShowCards({}, true);
  else if (action === "toggle-todo") {
    if (!_hubTodoOn && !_hubDraft) { await _hubEdit({}); return; }
    _hubTodoOn = !_hubTodoOn;
    _hubRender();
  } else if (action === "back") await _hubGo("main", { deck: _hubArgs.to || _hubArgs.from });
  else if (action === "step") _hubStep(Number(btn.dataset.step));
  else if (action === "start") await _hubEdit({});
  else if (action === "build") await _hubGo("switch", { to: id });
  else if (action === "apart") await _hubGo("switch", { from: id });
  else if (action === "switch") await _hubSwitchWith(btn.dataset.way, btn.dataset.switch);
  else if (action === "retire") await _hubEdit({ retire: [id] });
  else if (action === "readd") await _hubEdit({ add: [id] });
  else if (action === "remove") await _hubEdit({ remove: [id] }, false);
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
    const indices = [...box.closest(".hub-group").querySelectorAll("input[data-i]")].map((i) => i.dataset.i);
    _hubTick(indices, box.checked);
  }
}

for (const pane of [hubPaneEl, hubCardsPaneEl]) {
  pane.addEventListener("click", _hubClick);
  pane.addEventListener("change", _hubChange);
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
$("#tabHub").addEventListener("click", () => _setTab("hub"));
$("#tabHubCards").addEventListener("click", () => _setTab("hubcards"));
