// -------- Hub: decks that share cards (docs/design/hub.md) --------

const hubStatusEl = $("#hubStatus");
const hubMainEl = $("#hubMain");
const hubListEl = $("#hubList");
const hubDetailEl = $("#hubDetail");
const hubTodoEl = $("#hubTodo");
const hubSwitchEl = $("#hubSwitch");
const hubAddDialogEl = $("#hubAddDialog");
const hubMarkDialogEl = $("#hubMarkDialog");
const hubCardDialogEl = $("#hubCardDialog");
const hubToolsEl = $("#hubTools");
const hubSearchEl = $("#hubSearch");
const hubHitsEl = $("#hubHits");
const HUB_STROKES = ["|", "—", "(", ")"];
const HUB_SORTS = { name: "Name", colour: "Colour", type: "Type", cmc: "Mana value", marks: "Marks" };
const HUB_SORT_KEY = "bx.hubSort.v1";
const HUB_FACE_KEY = "bx.hubFace.v1";

let _hubData = null;
let _hubDraft = null;
let _hubSwap = null;
let _hubView = "main";
let _hubDeck = null; // selected deck id, or "pool"
let _hubArgs = { from: null, to: null };
let _hubSwapTicks = new Set();
let _hubSwapFor = ""; // the switch those ticks belong to
let _hubSeq = 0;
let _hubChain = Promise.resolve();
let _hubSortBy = "name";
let _hubFace = "outline";
let _hubCard = null; // what the preview shows
const _hubLookups = new Map();
try {
  const sort = localStorage.getItem(HUB_SORT_KEY);
  if (Object.hasOwn(HUB_SORTS, sort)) _hubSortBy = sort;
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

function _hubStrokePath(stroke) {
  return { "|": "M0 -16V16", "—": "M-16 0H16", "(": "M7 -16Q-13 0 7 16", ")": "M-7 -16Q13 0 -7 16" }[stroke] || "";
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

// Exaggerated stroke at its true spot; the halo keeps pale pens readable.
function _hubMark(deck) {
  const [x, y] = _hubSpotXY(deck.spot);
  const d = _hubStrokePath(deck.stroke);
  return `<span class="hub-mark"><svg viewBox="-24 -24 113 138" aria-hidden="true" focusable="false">`
    + `<rect width="65" height="90" rx="6"/><g transform="translate(${x.toFixed(1)} ${y.toFixed(1)})" style="--ink:${_hubHex(deck.colour.hex)}">`
    + `<path class="hub-halo" d="${d}"/><path class="hub-ink" d="${d}"/></g></svg>`
    + `<span class="hub-mark-id">${deck.spot} ${deck.stroke}</span>`
    + `<span class="visually-hidden">${escapeHtml(deck.colour.name)}</span></span>`;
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

// The Switch list at the table: two directions, two boxes, basics as one +/- number.
function _hubSwitchPlan(items) {
  const plan = { outShared: [], outSolo: [], addShared: [], addSolo: [], basics: [], ready: [], keep: [] };
  const basics = new Map();
  for (const item of items) {
    if (item.action === "keep") plan.keep.push(item);
    else if (item.action === "in_ready_deck") plan.ready.push(item);
    else if (item.basic) {
      const sum = basics.get(item.name) || { ...item, copies: 0 };
      sum.copies += item.action === "add" ? item.copies : -item.copies;
      basics.set(item.name, sum);
    } else {
      const way = item.action === "add" ? "add" : "out";
      plan[way + (item.place === "solo" ? "Solo" : "Shared")].push(item);
    }
  }
  plan.basics = [...basics.values()].filter((b) => b.copies);
  return plan;
}

// The order the physical box may be in; ties by name, most marks first.
function _hubSorted(items, sort = _hubSortBy, cards = (_hubData && _hubData.cards) || {}) {
  const value = (item) => {
    const card = cards[item.oracle_id] || {};
    if (sort === "colour") return card.colour ?? 99;
    if (sort === "type") return _DECK_TYPE_ORDER.indexOf(_typeBucket(card.type_line));
    if (sort === "cmc") return card.cmc ?? 99;
    if (sort === "marks") return -(item.result || card.marks || []).length;
    return 0;
  };
  return [...items].sort((a, b) => value(a) - value(b) || a.name.localeCompare(b.name));
}

function _hubHits(cards, query) {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  return Object.entries(cards).filter(([, c]) => c.name.toLowerCase().includes(q))
    .map(([oracle_id, c]) => ({ ...c, oracle_id }));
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
    + (href ? `<image href="${escapeHtml(href)}" width="65" height="90" preserveAspectRatio="none"/>` : _hubNumbers(marks.map((m) => m.spot)))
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

function _hubSay(msg, isError) { _deckStatus(hubStatusEl, msg, isError); }

function _hubFetchDraft() {
  return api("/hub/draft").catch((err) => {
    if (err.status === 404) return null;
    throw err;
  });
}

function _hubUrlSuffix() {
  const p = new URLSearchParams();
  if (_hubView === "main" && _hubDeck) p.set("deck", _hubDeck);
  if (_hubView !== "main") p.set("view", _hubView);
  if (_hubView === "switch") {
    if (_hubArgs.from) p.set("from", _hubArgs.from);
    if (_hubArgs.to) p.set("to", _hubArgs.to);
  }
  return p.toString() ? `&${p}` : "";
}

function _hubStateFromUrl(params) {
  const view = params.get("view");
  _hubView = view === "todo" || view === "switch" ? view : "main";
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
    _hubDraft = draft;
    _hubSwap = swap;
    if (_hubView === "todo" && !draft) _hubView = "main";
    if (draft) _hubTicks.load(draft.actions.map((a) => [a.key, a.ticked]));
    _hubRender();
  } catch (err) {
    if (seq !== _hubSeq) return;
    _hubSay(`Error: ${err.message || "network"}`, true);
  }
}

async function _hubGo(view, { deck = null, from = null, to = null } = {}) {
  if (view === "switch" && _hubSwapFor !== `${from}>${to}`) {
    _hubSwapTicks = new Set();
    _hubSwapFor = `${from}>${to}`;
  }
  const moved = view !== _hubView;
  _hubView = view;
  _hubDeck = deck;
  _hubArgs = { from, to };
  _hubSay("");
  _syncUrl();
  await _hubLoad();
  if (moved) $(`#${{ main: "hubList", todo: "hubTodo", switch: "hubSwitch" }[_hubView]} h2`)?.focus();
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

async function _hubEdit(change, view = "todo") {
  try {
    await _hubChangeDraft(change);
    await _hubGo(view, view === "main" ? { deck: _hubDeck } : {});
  } catch (err) {
    _hubSay(err.message || "failed", true);
  }
}

// ---- main view ----

function _hubNames() {
  return Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d.name]));
}

function _hubDeckRow(d) {
  const chip = { not_marked: "Not marked", retiring: "Retiring" }[d.state];
  return `<li><button type="button" class="deck-row hub-deck${d.deck_id === _hubDeck ? " selected" : ""}" data-hub-deck="${escapeHtml(d.deck_id)}">`
    + `${_hubMark(d)}<span class="deck-name">${escapeHtml(d.name)}</span>`
    + `${d.ready ? `<span class="deck-current">Ready</span>` : ""}`
    + `${chip ? `<span class="deck-branch-chip-sm">${chip}</span>` : ""}</button></li>`;
}

function _hubRenderList() {
  const current = _hubData.decks.filter((d) => d.state !== "retired");
  const retired = _hubData.decks.filter((d) => d.state === "retired");
  const draft = _hubData.draft;
  const top = `<h2 class="visually-hidden" tabindex="-1">Hub</h2>`;
  if (!_hubData.decks.length && !draft) {
    hubListEl.innerHTML = `${top}<div class="state-empty"><h3>No decks yet</h3>`
      + `<button type="button" class="btn btn--primary" data-hub="add">Add decks</button></div>`;
    return;
  }
  const todo = draft
    ? `<button type="button" class="btn btn--primary" data-hub="todo">To do · ${draft.ticked} / ${draft.actions}</button>`
    : _hubData.pending
      ? `<button type="button" class="btn btn--primary" data-hub="start">To do · ${_hubData.pending}</button>`
      : "";
  hubListEl.innerHTML = `${top}<div class="hub-actions">${todo}`
    + `<button type="button" class="btn${todo ? "" : " btn--primary"}" data-hub="add">Add decks</button></div>`
    + `<ul class="deck-list"><li><button type="button" class="deck-row hub-deck${_hubDeck === "pool" ? " selected" : ""}" data-hub-deck="pool">`
    + `<span class="deck-name">${escapeHtml(_hubPoolName())}</span><span class="help">${_hubData.counts.total}</span></button></li>`
    + `${current.map(_hubDeckRow).join("")}</ul>`
    + (retired.length ? `<h3>Retired</h3><ul class="deck-list">${retired.map(_hubDeckRow).join("")}</ul>` : "");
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
  return `<ul class="hub-cards">${_hubSorted(cards).map((c) => `<li><span>${_hubName(c)}`
    + `${c.copies > 1 ? ` ×${c.copies}` : ""}</span>${extra(c)}</li>`).join("")}</ul>`;
}

function _hubReadyIn(ids, names) {
  return ids && ids.length ? `<span class="help">Ready: ${escapeHtml(ids.map((i) => names[i]).join(", "))}</span>` : "";
}

function _hubSharedList(cards, names, self = null) {
  const byId = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  return _hubCardList(cards.map((c) => ({ ...c, copies: c.copies.length, inked: c.copies })), (c) => {
    const ids = [...new Set(c.inked.flatMap((i) => i.marks))];
    const label = c.commander_of.includes(self) ? "Commander"
      : c.commander_of.length ? `Commander: ${c.commander_of.map((i) => names[i]).join(", ")}` : "";
    const leads = label ? `<span class="help">${escapeHtml(label)}</span>` : "";
    return `${leads}${_hubReadyIn(c.ready_decks.filter((i) => i !== self), names)}<span class="hub-marks">${ids.filter((i) => byId[i]).map((i) => _hubMark(byId[i])).join("")}</span>`;
  });
}

function _hubMissing(missing, names) {
  return _hubCardList(missing.map((m) => ({ ...m, decks: m.deck_ids })),
    (c) => `<span class="help">${escapeHtml(c.decks.map((i) => names[i]).join(", "))}</span>`);
}

function _hubUnresolved(list, names) {
  return _hubCardList(list, (c) => `<span class="help">${escapeHtml(names[c.deck_id] || "")}</span>`);
}

function _hubPoolName() {
  return (_hubData.pool && _hubData.pool.name) || "Pool";
}

function _hubPoolHtml() {
  const { sections, counts, missing, unresolved, unused, pool } = _hubData;
  const names = _hubNames();
  const ready = (c) => _hubReadyIn(c.ready_decks, names);
  const solo = sections.solo.map((s) => _hubFold(`Solo · ${names[s.deck_id]}`,
    s.cards.reduce((n, c) => n + c.copies, 0), _hubCardList(s.cards, ready))).join("");
  const decks = _hubData.decks.filter((d) => d.state !== "retired");
  return `<div class="deck-head"><h2>${escapeHtml(_hubPoolName())}</h2></div>`
    + `<p class="deck-sub">${plural(counts.total, "card")} · ${plural(counts.marks, "mark")}</p>`
    + `<ul class="deck-list">${decks.map(_hubDeckRow).join("")}</ul>`
    + _hubFold("Missing", missing.reduce((n, m) => n + m.copies, 0), _hubMissing(missing, names))
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, names))
    + _hubFold("Shared", counts.shared + counts.commanders, _hubSharedList(sections.shared, names))
    + solo
    + _hubFold("Basic lands", counts.basics, _hubCardList(sections.basics, ready))
    + _hubFold("Unused, with ink", unused.reduce((n, c) => n + c.copies, 0), _hubCardList(unused))
    + (pool ? _hubFold("Pen colours", pool.colours.length, `<div id="hubPoolColours"></div>`) : "");
}

function _hubButton(action, label, kind = "", extra = "") {
  return `<button type="button" class="btn ${kind}" data-hub="${action}"${extra}>${escapeHtml(label)}</button>`;
}

function _hubDeckHtml(d) {
  const names = _hubNames();
  const readyIds = _hubData.ready.map((r) => r.deck_id);
  const buttons = [];
  if (d.state === "marked" && d.ready) buttons.push(_hubButton("apart", "Take apart", "btn--primary"));
  else if (d.state === "marked") {
    buttons.push(_hubButton("build", "Build", "btn--primary"));
    for (const id of readyIds) {
      const label = readyIds.length > 1 ? `Switch from ${names[id]}` : "Switch to";
      buttons.push(_hubButton("switch", label, "", ` data-from="${escapeHtml(id)}"`));
    }
    buttons.push(_hubButton("retire", "Retire", "btn--ghost"));
  } else if (d.state === "not_marked") {
    buttons.push(_hubButton("todo", "To do", "btn--primary"), _hubButton("remove", "Remove", "btn--ghost"));
  } else if (d.state === "retiring") {
    buttons.push(_hubButton("todo", "To do", "btn--primary"), _hubButton("remove", "Keep in pool", "btn--ghost"));
  } else if (!d.deleted) buttons.push(_hubButton("readd", "Add again", "btn--primary"));
  const solo = _hubData.sections.solo.find((s) => s.deck_id === d.deck_id);
  // Only the copies this deck uses, so the three lists add up to its card count.
  const shared = _hubData.sections.shared
    .map((c) => ({ ...c, copies: c.copies.filter((i) => i.marks.includes(d.deck_id)) }))
    .filter((c) => c.copies.length);
  const basics = d.basics || [];
  const missing = _hubData.missing.filter((m) => m.deck_ids.includes(d.deck_id));
  const unresolved = _hubData.unresolved.filter((u) => u.deck_id === d.deck_id);
  const commanders = d.commanders.map((c) => c.name).filter(Boolean).join(" · ");
  return `<div class="deck-head"><h2>${escapeHtml(d.name)}</h2></div>`
    + `<p class="deck-sub">${escapeHtml([commanders, d.cards ? plural(d.cards, "card") : ""].filter(Boolean).join(" · "))}</p>`
    + `<div class="hub-big">${_hubMark(d)}<span>${escapeHtml(d.colour.name)}</span></div>`
    + (d.deleted ? `<p class="deck-sub">Deck deleted</p>`
      : `<div class="hub-actions">${buttons.join("")}<a class="btn btn--ghost" href="?tab=decks&amp;deck=${encodeURIComponent(d.deck_id)}">Open deck</a></div>`)
    + _hubFold("Missing", missing.reduce((n, m) => n + m.copies, 0), _hubMissing(missing, names), true)
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, names))
    + _hubFold("Shared", shared.reduce((n, c) => n + c.copies.length, 0), _hubSharedList(shared, names, d.deck_id))
    + (solo ? _hubFold("Solo", solo.cards.reduce((n, c) => n + c.copies, 0), _hubCardList(solo.cards)) : "")
    + _hubFold("Basic lands", basics.reduce((n, c) => n + c.copies, 0), _hubCardList(basics));
}

function _hubRenderMain() {
  _hubRenderList();
  const deck = _hubData.decks.find((d) => d.deck_id === _hubDeck);
  if (!deck && _hubDeck !== "pool") _hubDeck = null;
  hubMainEl.classList.toggle("detail-open", !!_hubDeck);
  const open = new Set([...hubDetailEl.querySelectorAll("details[open]")].map((d) => d.dataset.fold));
  const empty = !_hubData.decks.length && !_hubData.draft;
  hubMainEl.classList.toggle("hub-empty", empty);
  hubDetailEl.innerHTML = empty ? "" : deck ? _hubDeckHtml(deck) : _hubPoolHtml();
  for (const d of hubDetailEl.querySelectorAll("details")) if (open.has(d.dataset.fold)) d.open = true;
  const colours = $("#hubPoolColours");
  if (colours) {
    _hubColourEditor(colours, "pool", _hubData.pool.colours, (saved) => { _hubData.pool.colours = saved; });
  }
  hubToolsEl.hidden = empty;
  $("#hubMainSort").innerHTML = _hubSortSelect();
  _hubPaintHits();
}

function _hubSortSelect() {
  return `<select class="hub-sort" aria-label="Sort cards">${Object.entries(HUB_SORTS).map(([v, label]) =>
    `<option value="${v}"${v === _hubSortBy ? " selected" : ""}>${label}</option>`).join("")}</select>`;
}

// ---- search ----

function _hubPlaceText(view, names) {
  if (view.place === "missing") return "Missing";
  return view.from ? `${_hubPlace(view.from, names)} → ${_hubPlace(view, names)}` : _hubPlace(view, names);
}

function _hubHit(card, names, decks) {
  const notes = [_hubPlaceText(card, names), card.draw.length ? `${card.draw.length} to draw` : ""]
    .filter(Boolean).join(" · ");
  return `<li><button type="button" class="hub-hit-row" data-card="${escapeHtml(card.oracle_id)}">`
    + `<span class="hub-row-name">${escapeHtml(card.name)}${card.copies > 1 ? ` ×${card.copies}` : ""}`
    + `<span class="help">${escapeHtml(notes)}</span></span>`
    + `<span class="hub-marks">${card.marks.filter((i) => decks[i]).map((i) => _hubMark(decks[i])).join("")}</span></button></li>`;
}

// Filters what is loaded, so typing sends no request.
function _hubPaintHits() {
  const searching = _hubView === "main" && !!hubSearchEl.value.trim() && !hubToolsEl.hidden;
  hubHitsEl.hidden = !searching;
  hubMainEl.hidden = _hubView !== "main" || searching;
  if (!searching) { hubHitsEl.innerHTML = ""; return; }
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const hits = _hubSorted(_hubHits(_hubData.cards, hubSearchEl.value));
  hubHitsEl.innerHTML = hits.length
    ? `<ul class="hub-cards">${hits.map((c) => _hubHit(c, names, decks)).join("")}</ul>`
    : `<p class="empty">No card matches.</p>`;
}

// ---- to-do view ----

// The whole row ticks through the label laid under it; only the name button sits above.
function _hubRow(box, name, end = "") {
  return `<div class="hub-row"><label class="hub-hit"><input type="checkbox" ${box}></label>`
    + `<span class="hub-row-name">${name}</span>${end}</div>`;
}

function _hubBar(title, buttons) {
  return `<div class="hub-bar"><button type="button" class="icon-btn" data-hub="back" aria-label="Back">←</button>`
    + `<h2 tabindex="-1">${escapeHtml(title)}</h2><span class="hub-progress" role="status"></span>${buttons}`
    + `<div class="inv-bar" aria-hidden="true"><div class="inv-bar-fill"></div></div></div>`;
}

function _hubProgress(root, done, total) {
  root.querySelector(".hub-progress").textContent = `${done} / ${total}`;
  root.querySelector(".inv-bar-fill").style.width = `${total ? (done / total) * 100 : 100}%`;
}

function _hubDraftDecks() {
  const names = _hubNames();
  const added = _hubDraft.added.map((d) => {
    const mark = d.fixed
      ? `<span class="hub-mark-fixed">${_hubMark(d)}</span>`
      : `<button type="button" class="btn hub-mark-btn" data-hub="mark" data-deck="${escapeHtml(d.deck_id)}" aria-label="Change mark of ${escapeHtml(d.name)}: ${d.spot} ${d.stroke} ${escapeHtml(d.colour.name)}">${_hubMark(d)}</button>`;
    return `<li>${mark}<span>${escapeHtml(d.name)}</span><button type="button" class="icon-btn" data-hub="remove" data-deck="${escapeHtml(d.deck_id)}" aria-label="Remove ${escapeHtml(d.name)}">✕</button></li>`;
  });
  const retired = _hubDraft.retired.map((id) => `<li><span class="deck-branch-chip-sm">Retiring</span>`
    + `<span>${escapeHtml(names[id] || "")}</span>${_hubButton("remove", "Keep", "btn--sm", ` data-deck="${escapeHtml(id)}"`)}</li>`);
  const rows = [...added, ...retired].join("");
  return rows ? `<ul class="hub-draft">${rows}</ul>` : "";
}

function _hubActionRow(a, i, names) {
  const notes = [
    _hubCopies(a),
    a.new_sleeve ? "New sleeve" : "",
    a.ready_decks.length ? `Ready: ${a.ready_decks.map((id) => names[id]).join(", ")}` : "",
  ].filter(Boolean).join(" · ");
  return _hubRow(`data-i="${i}" aria-label="${escapeHtml(a.name)}"`,
    `${_hubName(a, ` data-action="${i}"`)}${notes ? `<span class="help">${escapeHtml(notes)}</span>` : ""}`,
    `<span class="hub-marks">${a.marks.map(_hubMark).join("")}</span>`);
}

function _hubRenderTodo() {
  const names = _hubNames();
  const { summary, actions, missing, unresolved } = _hubDraft;
  const groups = _hubGroups(actions, names);
  hubTodoEl.innerHTML = _hubBar("To do",
    `<button type="button" class="btn btn--ghost" data-hub="discard">Discard</button>`
    + `<button type="button" class="btn btn--primary" data-hub="done">Done</button>`)
    + `<div class="hub-job"><p>${plural(summary.marks_to_draw, "mark")} to draw · ${plural(summary.cards_to_move, "card")} to move · ${summary.missing} missing</p>${_hubSortSelect()}</div>`
    + _hubDraftDecks()
    + _hubFold("Missing", summary.missing, _hubMissing(missing, names), true)
    + _hubFold("Unresolved", unresolved.length, _hubUnresolved(unresolved, names), true)
    + groups.map((g, n) => `<section class="hub-group"><h3><label class="hub-row"><input type="checkbox" data-group="${n}">`
      + `<span class="hub-row-name">${escapeHtml(g.title)}</span><span class="help hub-count"></span></label></h3>`
      + `<div class="hub-rows">${_hubSorted(g.indices.map((i) => ({ ...actions[i], i })))
        .map((a) => _hubActionRow(a, a.i, names)).join("")}</div></section>`).join("");
  _hubPaintTicks();
}

function _hubPaintTicks() {
  if (_hubView !== "todo" || !_hubDraft) return;
  const actions = _hubDraft.actions;
  for (const section of hubTodoEl.querySelectorAll(".hub-group")) {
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
  if (hubTodoEl.querySelector(".hub-progress")) {
    _hubProgress(hubTodoEl, actions.filter((a) => a.ticked).length, actions.length);
  }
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
    await _hubGo("main");
  } catch (err) {
    _hubSay(err.message || "failed", true);
  }
}

// ---- switch view ----

function _hubSwapRow(item, sign = "") {
  const count = sign ? `${item.copies > 0 ? "+" : "−"}${Math.abs(item.copies)} ` : "";
  const after = !sign && item.copies > 1 ? ` ×${item.copies}` : "";
  return _hubRow(`data-key="${escapeHtml(sign + item.key)}" aria-label="${escapeHtml(item.name)}"`,
    `${count}${_hubName(item)}${after}`);
}

function _hubSwapRows(title, items, sign) {
  if (!items.length) return "";
  return `<section class="hub-group"><h3>${escapeHtml(title)}</h3><div class="hub-grid">`
    + `${_hubSorted(items).map((i) => _hubSwapRow(i, sign)).join("")}</div></section>`;
}

// Solo cards move as one stack behind a divider, so they take one tick.
function _hubStack(key, title, items) {
  if (!items.length) return "";
  const count = items.reduce((n, i) => n + i.copies, 0);
  return `<div class="hub-stack"><label class="hub-row"><input type="checkbox" data-key="${key}" aria-label="${escapeHtml(title)}"></label>`
    + _hubFold(title, count, _hubCardList(items)) + `</div>`;
}

// Cards another ready deck holds stay there, so they get no tick.
function _hubHeld(items, names) {
  const decks = new Map();
  for (const item of items) {
    const title = `In ${item.ready_decks.map((i) => names[i]).join(", ")}`;
    decks.set(title, [...(decks.get(title) || []), item]);
  }
  return [...decks].map(([title, cards]) =>
    _hubFold(title, cards.reduce((n, c) => n + c.copies, 0), _hubCardList(cards))).join("");
}

function _hubRenderSwitch() {
  const names = _hubNames();
  const { from, to } = _hubArgs;
  const plan = _hubSwitchPlan(_hubSwap.items);
  const title = from && to ? `Switch to ${names[to]}` : to ? `Build ${names[to]}` : `Take apart ${names[from]}`;
  hubSwitchEl.innerHTML = _hubBar(title, `<button type="button" class="btn btn--primary" data-hub="swapped">Done</button>`)
    + `<div class="hub-sort-float">${_hubSortSelect()}</div>`
    + _hubSwapRows("Take out → Shared", plan.outShared)
    + _hubStack("outSolo", `Take out → Solo · ${names[from]}`, plan.outSolo)
    + _hubSwapRows("Add from Shared", plan.addShared)
    + _hubStack("addSolo", `Add from Solo · ${names[to]}`, plan.addSolo)
    + _hubSwapRows("Basic lands", plan.basics, "basic:")
    + _hubHeld(plan.ready, names)
    + _hubFold("Missing", _hubSwap.missing.reduce((n, m) => n + m.copies, 0), _hubMissing(_hubSwap.missing, names), true)
    + _hubFold("Keep", plan.keep.reduce((n, i) => n + i.copies, 0), _hubCardList(plan.keep));
  for (const box of hubSwitchEl.querySelectorAll("input[data-key]")) box.checked = _hubSwapTicks.has(box.dataset.key);
  _hubPaintSwap();
}

function _hubPaintSwap() {
  const boxes = hubSwitchEl.querySelectorAll("input[data-key]");
  _hubProgress(hubSwitchEl, [...boxes].filter((b) => b.checked).length, boxes.length);
}

async function _hubSwitched(btn) {
  btn.disabled = true;
  try {
    await _deckApiSend("/hub/switch", "POST", _hubArgs);
    _hubSwapFor = "";
    await _hubGo("main", { deck: _hubArgs.to || _hubArgs.from });
  } catch (err) {
    btn.disabled = false;
    _hubSay(err.message || "failed", true);
  }
}

function _hubRender() {
  if (_hubView !== "main") {
    hubToolsEl.hidden = true;
    hubHitsEl.hidden = true;
  }
  hubMainEl.hidden = _hubView !== "main";
  hubTodoEl.hidden = _hubView !== "todo";
  hubSwitchEl.hidden = _hubView !== "switch";
  if (_hubView === "todo") _hubRenderTodo();
  else if (_hubView === "switch") _hubRenderSwitch();
  else _hubRenderMain();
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
      + `${known[d.id] ? _hubMark(known[d.id]) : ""}</label>`).join("") || `<p class="empty">No decks to add.</p>`;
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
  form.innerHTML = `<div id="hubMarkPreview" class="hub-big" aria-live="polite"></div>`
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
  const paint = () => { $("#hubMarkPreview").innerHTML = _hubMark(read()); };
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
      hubTodoEl.querySelector(`[data-hub="mark"][data-deck="${CSS.escape(deckId)}"]`)?.focus();
    } catch (err) {
      const error = form.querySelector(".state-error");
      error.textContent = err.message || "failed";
      error.hidden = false;
    }
  };
  paint();
  hubMarkDialogEl.showModal();
}

// ---- card preview ----

function _hubLookup(name) {
  if (!_hubLookups.has(name)) {
    const url = `/cards/named?exact=${encodeURIComponent(name)}&fields=id,image_uris.normal,card_faces.0.image_uris.normal`;
    _hubLookups.set(name, api(url).catch((err) => { _hubLookups.delete(name); throw err; }));
  }
  return _hubLookups.get(name);
}

function _hubCardNote(text) {
  const note = $("#hubCardNote");
  note.textContent = text;
  note.hidden = !text;
}

// The outline is drawn first and stays unless an image really loads.
function _hubPaintCard() {
  const shown = _hubCard;
  const paint = (href) => { $("#hubCardFace").innerHTML = _hubDrawing(shown.marks, href); };
  paint("");
  _hubCardNote("");
  if (_hubFace === "image") {
    const current = () => shown === _hubCard && _hubFace === "image";
    const fail = () => { if (current()) _hubCardNote("Image not available"); };
    _hubLookup(shown.name).then((card) => {
      const url = card.image_uris?.normal || card.card_faces?.[0]?.image_uris?.normal;
      if (!url) { fail(); return; }
      const img = new Image();
      img.onload = () => { if (current()) paint(url); };
      img.onerror = fail;
      img.src = url;
    }).catch(fail);
  }
}

function _hubOpenCard(oracleId, actionIndex) {
  const card = _hubData.cards[oracleId];
  const action = actionIndex === undefined ? null : _hubDraft.actions[actionIndex];
  if (!card) return;
  const view = _hubCardView(card, action);
  const names = _hubNames();
  const decks = Object.fromEntries(_hubData.decks.map((d) => [d.deck_id, d]));
  const marks = view.marks.filter((i) => decks[i]).map((i) => ({ ...decks[i], draw: view.draw.includes(i) }));
  _hubCard = { name: card.name, marks };
  const copies = action ? _hubCopies(view) : view.copies > 1 ? `${view.copies} copies` : "";
  const lines = [
    [_hubPlaceText(view, names), copies].filter(Boolean).join(" · "),
    view.commander_of.length ? `Commander of ${view.commander_of.map((i) => names[i]).join(", ")}` : "",
    view.ready_decks.length ? `Ready: ${view.ready_decks.map((i) => names[i]).join(", ")}` : "",
  ].filter(Boolean);
  $("#hubCardH").textContent = card.name;
  $("#hubCardBody").innerHTML = `<fieldset class="hub-choices"><legend class="visually-hidden">Show</legend>`
    + ["outline", "image"].map((v) => `<label><input type="radio" name="hubFace" value="${v}"${v === _hubFace ? " checked" : ""}><span>${v === "image" ? "Image" : "Outline"}</span></label>`).join("")
    + `</fieldset><div id="hubCardFace"></div><p id="hubCardNote" class="state-error" role="status"></p>`
    + lines.map((l) => `<p class="deck-sub">${escapeHtml(l)}</p>`).join("")
    + _hubMarkList(marks)
    + (marks.length ? "" : `<p class="deck-sub">No marks</p>`)
    + `<div class="dialog-actions"><button type="button" class="btn" data-hub="details">Card details</button></div>`;
  _hubPaintCard();
  hubCardDialogEl.showModal();
}

function _hubDetails() {
  _hubLookup(_hubCard.name).then((c) => openCardDialog(c.id))
    .catch(() => _hubCardNote("Card details not available"));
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
    _hubView = "main";
    _hubDeck = deckId;
    _setTab("hub");
    return;
  }
  btn.disabled = true;
  try {
    await _hubChangeDraft({ add: [deckId] });
    _hubView = "todo";
    _setTab("hub");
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

hubPaneEl.addEventListener("click", async (e) => {
  const name = e.target.closest("[data-card]");
  if (name) { _hubOpenCard(name.dataset.card, name.dataset.action); return; }
  const row = e.target.closest("[data-hub-deck]");
  if (row && hubCardDialogEl.contains(row)) {
    hubCardDialogEl.close();
    hubSearchEl.value = "";
    if (_hubView === "main") {
      _hubDeck = row.dataset.hubDeck;
      _hubRenderMain();
      _syncUrl();
    } else await _hubGo("main", { deck: row.dataset.hubDeck });
    const title = hubDetailEl.querySelector("h2");
    if (title) { title.tabIndex = -1; title.focus(); }
    return;
  }
  if (row || e.target.closest("#hubMain > .split-back")) {
    const was = _hubDeck;
    _hubDeck = row ? row.dataset.hubDeck : null;
    _hubRenderMain();
    _syncUrl();
    // The list was rebuilt, so put focus back where the keyboard user was.
    const on = hubListEl.querySelector(`[data-hub-deck="${CSS.escape(_hubDeck || was || "pool")}"]`);
    const heading = hubDetailEl.querySelector("h2");
    if (row && matchMedia("(max-width: 768px)").matches && heading) {
      heading.tabIndex = -1;
      heading.focus();
    } else on?.focus();
    return;
  }
  const btn = e.target.closest("[data-hub]");
  if (!btn) return;
  const id = btn.dataset.deck || _hubDeck;
  const action = btn.dataset.hub;
  if (action === "add") await _hubOpenAdd();
  else if (action === "todo") await _hubGo("todo");
  else if (action === "back") await _hubGo("main", { deck: _hubArgs.to || _hubArgs.from });
  else if (action === "start") await _hubEdit({});
  else if (action === "build") await _hubGo("switch", { to: id });
  else if (action === "apart") await _hubGo("switch", { from: id });
  else if (action === "switch") await _hubGo("switch", { from: btn.dataset.from, to: id });
  else if (action === "retire") await _hubEdit({ retire: [id] });
  else if (action === "readd") await _hubEdit({ add: [id] });
  else if (action === "remove") await _hubEdit({ remove: [id] }, _hubView);
  else if (action === "mark") _hubOpenMark(id);
  else if (action === "done") await _hubDone(btn);
  else if (action === "discard") await _hubDiscard();
  else if (action === "swapped") await _hubSwitched(btn);
  else if (action === "details") _hubDetails();
});
hubPaneEl.addEventListener("change", (e) => {
  const box = e.target;
  if (box.matches(".hub-sort")) {
    _hubSortBy = box.value;
    try { localStorage.setItem(HUB_SORT_KEY, _hubSortBy); } catch (_e) { /* private mode */ }
    _hubRender();
    hubPaneEl.querySelector(`#${{ main: "hubTools", todo: "hubTodo", switch: "hubSwitch" }[_hubView]} .hub-sort`)?.focus();
  } else if (box.name === "hubFace") {
    _hubFace = box.value;
    try { localStorage.setItem(HUB_FACE_KEY, _hubFace); } catch (_e) { /* private mode */ }
    _hubPaintCard();
  } else if (box.matches("#hubTodo input[data-i]")) _hubTick([box.dataset.i], box.checked);
  else if (box.matches("#hubTodo input[data-group]")) {
    const indices = [...box.closest(".hub-group").querySelectorAll("input[data-i]")].map((i) => i.dataset.i);
    _hubTick(indices, box.checked);
  } else if (box.matches("#hubSwitch input[data-key]")) {
    if (box.checked) _hubSwapTicks.add(box.dataset.key);
    else _hubSwapTicks.delete(box.dataset.key);
    _hubPaintSwap();
  }
});
hubSearchEl.addEventListener("input", _hubPaintHits);
hubSearchEl.addEventListener("keydown", (e) => {
  const first = hubHitsEl.querySelector("[data-card]");
  if (!first || (e.key !== "Enter" && e.key !== "ArrowDown")) return;
  e.preventDefault();
  first.focus();
  if (e.key === "Enter") first.click();
});
$("#tabHub").addEventListener("click", () => _setTab("hub"));
