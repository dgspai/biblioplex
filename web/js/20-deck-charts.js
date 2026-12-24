// D12.6 — Decklist analysis: POST /api/decks/analyze with the textarea body,
// render slot bar with deltas, an unresolved list when present, and a
// click-through card table that routes selectCard() back through the same
// detail pane the search tab uses.
const _DECK_LABEL_ORDER = [
  ...PRED_LABELS, "land",
];

function _deltaClass(delta) {
  if (delta > 0) return "over";
  if (delta < 0) return "under";
  return "zero";
}

const _BRACKET_SIGNALS = [["game_changers", "Game changers"], ["fast_mana", "Fast mana"], ["tutors", "Tutors"], ["extra_turns", "Extra turns"], ["mld", "Land destruction"]];

// The bracket estimate as a disclosure: the cards behind each signal and the combos it counted.
function bracketHtml(b, total, target) {
  const label = b ? bracketLabel(b.bracket, total) : "";
  if (!label) return "";
  const over = target && b.bracket > target;
  const cards = b.cards || {};
  const rows = _BRACKET_SIGNALS.filter(([k]) => (cards[k] || []).length)
    .map(([k, name]) => `<dt>${name}</dt><dd>${cards[k].map(escapeHtml).join(", ")}</dd>`);
  const combos = (b.combos || []).map((c) => `<li>${escapeHtml(c.cards.join(" + "))}`
    + `${c.unchecked ? ' <em class="help">not checked</em>' : ""}`
    + `${c.prereqs ? `<span class="help">${escapeHtml(c.prereqs)}</span>` : ""}</li>`).join("");
  const notes = (b.notes || []).map((n) => `<p>${escapeHtml(n)}</p>`).join("");
  return `<details class="deck-bracket"><summary${over ? ' class="over"' : ""}>${label}${over ? ` · target ${target}` : ""}</summary><div class="deck-bracket-why">${notes}`
    + `${rows.length ? `<dl>${rows.join("")}</dl>` : ""}`
    + `${combos ? `<h4>Combos</h4><ul>${combos}</ul>` : ""}</div></details>`;
}

// `interactive` (step-8 review): render each slot as a button carrying
// data-build-slot, so clicking it highlights that slot's cards in the
// decklist sidebar (_highlightDeckSlot) instead of being an inert readout.
function _renderDeckSlots(body, interactive) {
  const targets = body.targets || {};
  const counts = body.counts || {};
  const deltas = body.deltas || {};
  const flexed = body.flexed || {};  // role -> its usual target, where the theme raised it
  // An empty deck is "not started", not "every slot is short": no red deficits.
  const started = Object.values(counts).some((n) => n > 0);
  const cells = _DECK_LABEL_ORDER.map((lab) => {
    const count = counts[lab] ?? 0;
    // Land has no model target; analyze sends the curve's land_target instead.
    const target = targets[lab] ?? (lab === "land" ? body.land_target : undefined);
    const delta = deltas[lab] ?? (lab === "land" && target != null ? count - target : undefined);
    const cls = lab === "land" ? "" : `pred-${lab}`;
    const targetTxt = target != null ? `/ ${target}` : "";
    const deltaTxt = delta == null
      ? ""
      : delta === 0 && lab in flexed
        ? `<span class="deck-slot-delta zero">+${target - flexed[lab]} on theme</span>`
      : `<span class="deck-slot-delta ${started ? _deltaClass(delta) : "zero"}">${delta > 0 ? "+" : ""}${delta}</span>`;
    const inner = `<span class="deck-slot-label">${escapeHtml(lab.replace(/_/g, " "))}</span>
      <span class="deck-slot-count">${count} ${escapeHtml(targetTxt)}</span>
      ${deltaTxt}`;
    return interactive
      ? `<button type="button" class="deck-slot build-slot-btn ${cls}${_buildActiveSlot === lab ? " active" : ""}" data-build-slot="${escapeHtml(lab)}">${inner}</button>`
      : `<div class="deck-slot ${cls}">${inner}</div>`;
  }).join("");
  return `<div class="deck-slots" aria-label="Slot counts vs targets">${cells}</div>`;
}

// Mana curve: 8 buckets (0..7+) as a small bar chart. Bar heights scale
// against the deck's own max bucket so the shape reads even for small
// samples; the count sits above the bar.
const _CURVE_BUCKETS = ["0", "1", "2", "3", "4", "5", "6", "7+"];

// Guide §6 bell as a per-bucket target for the 8-column chart. The guide
// lumps MV6+ into one bucket of 5; shown here on the "6" column, with 0 at
// "7+" (few top-end drops). Passed in to draw a dashed recommendation line.
const _CURVE_TARGET_MAP = { "0": 0, "1": 9, "2": 18, "3": 15, "4": 10, "5": 5, "6": 5, "7+": 0 };

function _renderDeckCurve(curve, targets) {
  if (!curve) return "";
  // Scale to the larger of the deck's peak and the tallest target, so bars
  // and target lines share one axis and line up 1:1 at full-target buckets.
  const max = Math.max(
    1,
    ..._CURVE_BUCKETS.map((b) => Math.max(curve[b] || 0, targets ? (targets[b] || 0) : 0)),
  );
  const bars = _CURVE_BUCKETS.map((b) => {
    const n = curve[b] || 0;
    const h = Math.round((n / max) * 100);
    const t = targets ? (targets[b] || 0) : 0;
    const mvLabel = b === "6" ? "MV6+" : "MV" + b;
    const colTitle = `${mvLabel}: ${n} in deck${t > 0 ? `, recommended ${t}` : ""}`;
    // Bar and target both live inside .deck-curve-track (the middle band),
    // each a % of the track — so neither can escape the chart.
    const marker = t > 0
      ? `<div class="deck-curve-target" style="bottom: ${Math.round((t / max) * 100)}%" title="${escapeHtml(colTitle)}"></div>`
      : "";
    return `<div class="deck-curve-col" title="${escapeHtml(colTitle)}">
      <span class="deck-curve-count">${n}</span>
      <div class="deck-curve-track">${marker}<div class="deck-curve-bar" style="height: ${h}%"></div></div>
      <span class="deck-curve-label">${b}</span>
    </div>`;
  }).join("");
  return `<div class="deck-curve" aria-label="Mana curve" title="Bars = this deck's curve. Dashed lines = the guide's target card count per mana value (from the deck guide).">${bars}</div>`;
}

