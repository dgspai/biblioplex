// D15.5 — deck compare tab. POSTs both sides (picked or pasted) to /decks/compare and
// renders the diff (added / removed / qty deltas + slot deltas).
function _renderCompareCardList(title, list) {
  if (!list || list.length === 0) return "";
  const row = (c) => `<li data-id="${escapeHtml(c.id)}">${c.qty}× ${escapeHtml(c.name)}${c.is_land ? "" : roleTags(c.predicted_labels)}</li>`;
  // Each card once, under its first role.
  const groups = new Map([...PRED_LABELS, "land", "other"].map((r) => [r, []]));
  for (const c of list) {
    const role = c.is_land ? "land" : PRED_LABELS.find((l) => (c.predicted_labels || []).includes(l)) || "other";
    groups.get(role).push(c);
  }
  const html = [...groups].filter(([, cards]) => cards.length).map(([role, cards]) =>
    `<h4>${role.replace(/_/g, " ")} · ${cards.length}</h4><ul>${cards.map(row).join("")}</ul>`).join("");
  return `<section class="compare-section"><h3>${escapeHtml(title)} (${list.length})</h3>${html}</section>`;
}

function _renderCompareShared(list) {
  if (!list || !list.length) return "";
  return `<details class="compare-section"><summary>In both (${list.length})</summary><ul>${list.map((c) =>
    `<li data-id="${escapeHtml(c.id)}">${escapeHtml(c.name)}</li>`).join("")}</ul></details>`;
}

function _renderCompareChangedQty(list) {
  if (!list || list.length === 0) return "";
  const rows = list.map((c) => {
    const cls = c.delta > 0 ? "delta-pos" : c.delta < 0 ? "delta-neg" : "";
    const sign = c.delta > 0 ? `+${c.delta}` : String(c.delta);
    return `<li data-id="${escapeHtml(c.id)}">${escapeHtml(c.name)}: ${c.qty_a} → ${c.qty_b} <span class="${cls}">(${sign})</span></li>`;
  }).join("");
  return `<section class="compare-section"><h3>Qty changed (${list.length})</h3><ul>${rows}</ul></section>`;
}

function _renderCompareDeltas(title, deltas) {
  const entries = Object.entries(deltas).filter(([, v]) => v !== 0);
  if (entries.length === 0) return `<section class="compare-section"><h3>${escapeHtml(title)}</h3><p class="muted">No change.</p></section>`;
  const items = entries.map(([k, v]) => {
    const sign = v > 0 ? `+${v}` : String(v);
    const cls = v > 0 ? "delta-pos" : "delta-neg";
    return `<li>${escapeHtml(k.replace(/_/g, " "))}: <span class="${cls}">${sign}</span></li>`;
  }).join("");
  return `<section class="compare-section"><h3>${escapeHtml(title)}</h3><ul class="compare-deltas">${items}</ul></section>`;
}

// A picked deck goes by its name, a pasted list by its side.
function _compareNames() {
  return [...document.querySelectorAll("[data-compare-pick]")].map((sel) => sel.selectedOptions[0].textContent);
}

function renderCompare(payload, [a, b] = _compareNames()) {
  if (!payload || !payload.diff) {
    compareResultEl.innerHTML = `<p class="empty">Unexpected response.</p>`;
    return;
  }
  const d = payload.diff;
  compareResultEl.innerHTML = ""
    + `<h2>${escapeHtml(b)} against ${escapeHtml(a)}</h2><div class="compare-cols">`
    + _renderCompareDeltas("Roles", Object.fromEntries([...PRED_LABELS, "land"].map((r) => [r, d.counts_delta[r] || 0])))
    + _renderCompareDeltas("Curve", d.curve_delta)
    + _renderCompareDeltas("Pips", d.pips_delta)
    + `</div><div class="compare-cols compare-cards">`
    + _renderCompareCardList(`Only in ${a}`, d.removed)
    + _renderCompareCardList(`Only in ${b}`, d.added)
    + `</div>`
    + _renderCompareChangedQty(d.changed_qty)
    + _renderCompareShared(d.shared);
}

// Each side's picker lists the library; the first option names the side, so a pasted list keeps it.
async function _fillCompareDecks() {
  const res = await api("/decks?limit=200").catch(() => ({ data: [] }));
  const opts = (res.data || []).map((d) => `<option value="${escapeHtml(d.id)}">${escapeHtml(d.name || "(untitled)")}</option>`).join("");
  for (const sel of document.querySelectorAll("[data-compare-pick]")) {
    const side = sel.options[0].textContent;
    const keep = sel.value;
    sel.innerHTML = `<option value="">${escapeHtml(side)}</option>${opts}`;
    sel.value = keep;
  }
}
document.addEventListener("change", async (e) => {
  const sel = e.target.closest("[data-compare-pick]");
  if (!sel || !sel.value) return;
  const deck = await api(`/decks/${encodeURIComponent(sel.value)}`).catch(() => null);
  if (deck) $("#" + sel.dataset.comparePick).value = deck.decklist || "";
});

if (compareForm) {
  compareForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const a = (compareAEl.value || "").trim();
    const b = (compareBEl.value || "").trim();
    if (!a || !b) {
      compareResultEl.innerHTML = `<p class="empty">Paste both decklists first.</p>`;
      return;
    }
    compareResultEl.innerHTML = `<p class="loading">Comparing…</p>`;
    try {
      const resp = await fetch("/api/decks/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ a, b }),
      });
      const body = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        compareResultEl.innerHTML = `<p class="state-error" role="alert">Error: ${escapeHtml(body.details || resp.statusText)}</p>`;
        return;
      }
      renderCompare(body);
    } catch (err) {
      compareResultEl.innerHTML = `<p class="state-error" role="alert">Error: ${escapeHtml(err.message || "network")}</p>`;
    }
  });
}

// Surface tag-ingest state on first paint. If tags=0 mid-refresh, the
// banner pollers self-cancel when oracle_tags_count crosses zero.
pollOracleTagsStatus();

