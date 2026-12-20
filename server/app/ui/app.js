/* OptiSpec UI (WP30). Vanilla JS, no build step, hand-written SVG charts.
   All rendered text is escaped — specs are untrusted LLM output. */
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  range: "24h", auto: false, mode: "balanced", authMode: "single",
  sortKey: "time", sortDir: -1, page: 0, specCache: {},
  passthroughOnly: false, lastReqs: null,
};

/* ---------- utilities ---------- */
function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
function num(n) { return Number(n || 0).toLocaleString(); }
function headers() {
  const h = {};
  const t = sessionStorage.getItem("qo_token");
  if (t) h.Authorization = "Bearer " + t;
  const byokKey = sessionStorage.getItem("qo_byok_key");
  if (byokKey) h["x-provider-api-key"] = byokKey;
  const byokModel = sessionStorage.getItem("qo_byok_model");
  if (byokModel) h["x-model"] = byokModel;
  return h;
}
async function api(path) {
  const r = await fetch(path, { headers: headers() });
  if (!r.ok) throw new Error(path + " -> " + r.status);
  return r.json();
}
function copyText(id) {
  const target = $(id);
  const raw = target && target.dataset && target.dataset.copyValue != null
    ? target.dataset.copyValue
    : (target ? target.textContent.trim() : "");
  const btn = document.querySelector('[data-copy="' + id + '"]');
  const origNodes = btn ? [...btn.childNodes].map((n) => n.cloneNode(true)) : null;
  navigator.clipboard.writeText(raw).then(() => {
    if (btn) {
      btn.textContent = "Copied";
      setTimeout(() => {
        if (origNodes) btn.replaceChildren(...origNodes);
        else btn.textContent = "Copy";
      }, 900);
    }
  });
}
function showError(msg) {
  const el = $("error-banner");
  el.textContent = msg; el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 6000);
}
function clearError() {
  const el = $("error-banner");
  if (el) {
    el.textContent = "";
    el.classList.add("hidden");
  }
}
function authHint(action) {
  if (state.authMode === "byok") {
    return action === "insights"
      ? "Add a BYOK key in the header to load daily insights."
      : "Add a BYOK key in the header (BYOK key button) and retry.";
  }
  return action === "insights"
    ? "Save a Bearer token in the header to load daily insights."
    : "Unauthorized (401): save a valid Bearer token in the header and retry.";
}
function fmtDelta(v) {
  if (v == null) return "";
  return (v >= 0 ? "+" : "") + v.toFixed(1) + "%";
}

/* ---------- SVG chart helpers (hand-written, no libraries) ---------- */
const NS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}
function svgFrame(w, h) {
  const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "img" });
  return svg;
}
function sparkline(values, w = 160, h = 40, color = "var(--accent)") {
  const svg = svgFrame(w, h);
  const max = Math.max(...values, 1), min = Math.min(...values, 0);
  const pts = values.map((v, i) => {
    const x = (i / Math.max(values.length - 1, 1)) * (w - 4) + 2;
    const y = h - 2 - ((v - min) / (max - min || 1)) * (h - 4);
    return [x, y];
  });
  if (pts.length > 1) {
    svg.appendChild(svgEl("polyline", {
      points: pts.map((p) => p.join(",")).join(" "), fill: "none",
      stroke: color, "stroke-width": 2, "stroke-linejoin": "round",
    }));
  }
  return svg;
}
function lineChart(series, w = 560, h = 180, colors = ["var(--accent)", "var(--accent2)"]) {
  const svg = svgFrame(w, h);
  const n = Math.max(...series.map((s) => s.values.length), 1);
  const max = Math.max(...series.flatMap((s) => s.values), 1);
  series.forEach((s, si) => {
    const pts = s.values.map((v, i) => {
      const x = (i / Math.max(n - 1, 1)) * (w - 50) + 40;
      const y = h - 24 - (v / max) * (h - 40);
      return `${x},${y}`;
    });
    if (s.area) {
      const base = `${40},${h - 24}`;
      svg.appendChild(svgEl("polygon", {
        points: `${base} ${pts.join(" ")} ${40 + (w - 50)},${h - 24}`,
        fill: colors[si], opacity: 0.12, stroke: "none",
      }));
    }
    svg.appendChild(svgEl("polyline", {
      points: pts.join(" "), fill: "none", stroke: colors[si],
      "stroke-width": 2, "stroke-linejoin": "round",
    }));
  });
  svg.appendChild(svgEl("line", { x1: 40, y1: h - 24, x2: w - 10, y2: h - 24, stroke: "var(--line)" }));
  series.forEach((s, si) => {
    svg.appendChild(svgEl("text", {
      x: w - 10, y: 14 + si * 14, "text-anchor": "end", fill: colors[si], "font-size": 11,
    })).textContent = s.label;
  });
  return svg;
}
function hBars(items, w = 560, h = 180, color = "var(--accent)") {
  const svg = svgFrame(w, h);
  const max = Math.max(...items.map((i) => i.value), 1);
  const bh = Math.min(24, (h - 10) / Math.max(items.length, 1) - 6);
  items.forEach((it, i) => {
    const y = 8 + i * (bh + 6);
    svg.appendChild(svgEl("rect", { x: 130, y, width: ((w - 260) * it.value) / max, height: bh,
      fill: color, rx: 3 }));
    const lbl = svgEl("text", { x: 124, y: y + bh / 2 + 4, "text-anchor": "end", fill: "var(--text)", "font-size": 11 });
    lbl.textContent = it.label; svg.appendChild(lbl);
    const val = svgEl("text", { x: 136 + ((w - 260) * it.value) / max, y: y + bh / 2 + 4, fill: "var(--muted)", "font-size": 11 });
    val.textContent = num(it.value); svg.appendChild(val);
  });
  return svg;
}
function donut(parts, w = 560, h = 180) {
  const svg = svgFrame(w, h);
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  const cx = 90, cy = h / 2, r = 60;
  let angle = -Math.PI / 2;
  const colors = ["var(--accent)", "var(--accent2)", "var(--warn)", "var(--danger)"];
  parts.forEach((p, i) => {
    const a2 = angle + (p.value / total) * Math.PI * 2;
    const large = a2 - angle > Math.PI ? 1 : 0;
    const x1 = cx + r * Math.cos(angle), y1 = cy + r * Math.sin(angle);
    const x2 = cx + r * Math.cos(a2), y2 = cy + r * Math.sin(a2);
    if (a2 - angle > 0.001) {
      svg.appendChild(svgEl("path", {
        d: `M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${large} 1 ${x2} ${y2} Z`,
        fill: colors[i % colors.length], opacity: 0.85,
      }));
    }
    const lx = 190, ly = 20 + i * 20;
    svg.appendChild(svgEl("rect", { x: lx, y: ly - 10, width: 10, height: 10, fill: colors[i % colors.length], rx: 2 }));
    const t = svgEl("text", { x: lx + 16, y: ly, fill: "var(--text)", "font-size": 12 });
    t.textContent = `${p.label}: ${num(p.value)}`; svg.appendChild(t);
    angle = a2;
  });
  const tTot = svgEl("text", { x: 190, y: 30 + parts.length * 20, fill: "var(--muted)", "font-size": 12, "font-weight": "600" });
  tTot.textContent = `Total: ${num(total)}`; svg.appendChild(tTot);
  return svg;
}

function renderHtmlLegend(el, items) {
  if (!el) return;
  el.replaceChildren(...items.map((it) =>
    domEl("span", { class: "legend-item" },
      domEl("span", { class: "legend-dot", style: `background:${it.color}` }),
      it.label,
    )
  ));
}

function fmtCompact(n) {
  const v = Number(n || 0);
  if (Math.abs(v) >= 1000000) return (v / 1000000).toFixed(1).replace(/\.0$/, "") + "M";
  if (Math.abs(v) >= 1000) return (v / 1000).toFixed(1).replace(/\.0$/, "") + "k";
  return String(Math.round(v));
}

function shortBucketLabel(iso, range) {
  if (!iso) return "";
  const d = new Date(iso);
  if (!Number.isNaN(d.getTime())) {
    if (range === "7d") {
      const md = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
      const hm = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
      return `${md} ${hm}`;
    }
    return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
  }
  if (range === "7d") return iso.slice(5, 10) + " " + iso.slice(11, 13) + "h UTC";
  return iso.slice(11, 16) + " UTC";
}

function renderSeriesPlot(container, series, labels, opts = {}) {
  const heightPx = opts.height || 185;
  const unit = opts.unit || "";
  const range = opts.range || state.range;
  const n = Math.max(...series.map((s) => s.values.length), 0);
  if (!n) {
    container.replaceChildren(domEl("div", { class: "muted", style: "padding:48px 0;text-align:center" }, "No data in range."));
    return;
  }
  const rawMax = Math.max(...series.flatMap((s) => s.values.map((v) => Math.max(0, Number(v || 0)))), 0);
  const max = opts.yMax != null ? Number(opts.yMax) : (rawMax > 0 ? Math.ceil(rawMax * 1.15) : 1);
  const mid = max / 2;

  const yAxis = domEl("div", { class: "plot-yaxis" },
    domEl("span", {}, fmtCompact(max) + unit),
    domEl("span", {}, fmtCompact(mid) + unit),
    domEl("span", {}, "0" + unit),
  );

  const canvas = domEl("div", { class: "plot-canvas", style: `height:${heightPx}px` });
  const tip = domEl("div", { class: "chart-tooltip hidden" });
  const showTip = (text, leftPct, topPct) => {
    tip.textContent = text;
    tip.style.left = Math.max(12, Math.min(88, leftPct)) + "%";
    tip.style.top = Math.max(20, topPct) + "%";
    tip.classList.remove("hidden");
  };
  const hideTip = () => tip.classList.add("hidden");

  const nonZeroIndices = [];
  for (let i = 0; i < n; i++) {
    if (series.some((s) => Math.max(0, Number(s.values[i] || 0)) > 0)) {
      nonZeroIndices.push(i);
    }
  }

  let axisLabels = labels;
  if (nonZeroIndices.length <= 2) {
    const barIndices = nonZeroIndices.length ? nonZeroIndices : [...Array(Math.min(n, 2)).keys()];
    axisLabels = barIndices.map((idx) => labels[idx]);
    const barWrap = domEl("div", { class: "sparse-bars" });
    barIndices.forEach((idx, pos) => {
      const grp = domEl("div", { class: "sparse-group" });
      const bLbl = shortBucketLabel(labels[idx], range);
      const summaryParts = series.map((s) => `${s.label}: ${num(Math.max(0, Number(s.values[idx] || 0)))}${unit}`);
      series.forEach((s) => {
        const val = Math.max(0, Number(s.values[idx] || 0));
        const hPct = Math.max(val > 0 ? 5 : 0, Math.min(88, (val / max) * 82));
        const bg = s.gradient || s.color;
        const bar = domEl("div", {
          class: "sparse-bar",
          style: `height:${hPct}%;background:${bg}`,
          tabindex: "0",
          "aria-label": `${bLbl} ${s.label}: ${num(val)}${unit}`,
        }, domEl("span", { class: "sparse-bar-val" }, fmtCompact(val) + unit));
        const leftPct = ((pos + 0.5) / barIndices.length) * 100;
        const msg = `${bLbl} · ${summaryParts.join(" · ")}`;
        bar.addEventListener("mouseenter", () => showTip(msg, leftPct, 100 - hPct));
        bar.addEventListener("mouseleave", hideTip);
        bar.addEventListener("focus", () => showTip(msg, leftPct, 100 - hPct));
        bar.addEventListener("blur", hideTip);
        grp.appendChild(bar);
      });
      barWrap.appendChild(grp);
    });
    canvas.appendChild(barWrap);
  } else {
    const svg = svgEl("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", role: "img" });
    const defs = svgEl("defs", {});
    series.forEach((s, si) => {
      if (s.area) {
        const gradId = `optispec-area-${opts.id || "s"}-${si}-${Math.random().toString(36).slice(2, 6)}`;
        const lg = svgEl("linearGradient", { id: gradId, x1: "0", y1: "0", x2: "0", y2: "1" });
        lg.appendChild(svgEl("stop", { offset: "0%", "stop-color": s.color, "stop-opacity": "0.24" }));
        lg.appendChild(svgEl("stop", { offset: "100%", "stop-color": s.color, "stop-opacity": "0.02" }));
        defs.appendChild(lg);
        s.__gradId = gradId;
      }
    });
    svg.appendChild(defs);
    series.forEach((s) => {
      const coords = s.values.map((v, i) => {
        const val = Math.max(0, Number(v || 0));
        const x = (i / Math.max(n - 1, 1)) * 100;
        const y = Math.min(99, Math.max(2, 100 - (val / max) * 100));
        return [x, y];
      });
      if (s.area && s.__gradId) {
        const ptsStr = coords.map((c) => `${c[0].toFixed(2)},${c[1].toFixed(2)}`).join(" ");
        svg.appendChild(svgEl("polygon", {
          points: `0,100 ${ptsStr} 100,100`,
          fill: `url(#${s.__gradId})`, stroke: "none",
        }));
      }
      svg.appendChild(svgEl("polyline", {
        points: coords.map((c) => `${c[0].toFixed(2)},${c[1].toFixed(2)}`).join(" "),
        fill: "none", stroke: s.color, "stroke-width": 2.2,
        "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", "stroke-linecap": "round",
      }));
    });
    canvas.appendChild(svg);
    const maxDots = 36;
    const step = Math.max(1, Math.ceil(n / maxDots));
    for (let i = 0; i < n; i += step) {
      const xPct = (i / Math.max(n - 1, 1)) * 100;
      const bLbl = shortBucketLabel(labels[i], range);
      series.forEach((s) => {
        const val = Math.max(0, Number(s.values[i] || 0));
        const yPct = Math.min(99, Math.max(2, 100 - (val / max) * 100));
        const dot = domEl("button", {
          type: "button",
          class: "plot-dot",
          style: `left:${xPct}%;top:${yPct}%;background:${s.color}`,
          "aria-label": `${bLbl} ${s.label}: ${num(val)}${unit}`,
        });
        const msg = `${bLbl} · ${s.label}: ${num(val)}${unit}`;
        dot.addEventListener("mouseenter", () => showTip(msg, xPct, yPct));
        dot.addEventListener("mouseleave", hideTip);
        dot.addEventListener("focus", () => showTip(msg, xPct, yPct));
        dot.addEventListener("blur", hideTip);
        canvas.appendChild(dot);
      });
    }
  }
  canvas.appendChild(tip);

  const axisCount = axisLabels.length;
  const tickIndices = axisCount <= 3 ? [...Array(axisCount).keys()] : [0, Math.floor((axisCount - 1) / 2), axisCount - 1];
  const xAxis = domEl("div", { class: "plot-xaxis" },
    ...tickIndices.map((idx) => domEl("span", {}, shortBucketLabel(axisLabels[idx], range))),
  );
  container.replaceChildren(domEl("div", { class: "plot-shell" }, yAxis, domEl("div", { class: "plot-area" }, canvas, xAxis)));
}

const PASS_DESCRIPTIONS = {
  P1: "Cache-aware prefix assembly",
  P2: "Spec-as-context substitution",
  P3: "BM25-lite context file hints",
  P4: "Tool / log output compaction",
  P5: "Multi-turn history compaction",
  P6: "Search/replace edit enforcement",
  P7: "Output controls & style line",
  P8: "Cheap-first model routing",
  P9: "Exact-match response cache",
};

function renderPassesBars(container, passesList) {
  if (!passesList || !passesList.length) {
    container.replaceChildren(domEl("div", { class: "muted", style: "padding:32px 0;text-align:center" }, "No compaction passes recorded in range."));
    return;
  }
  const max = Math.max(...passesList.map((p) => Number(p.tokens_saved_est || 0)), 1);
  const grads = [
    "linear-gradient(90deg, var(--series-a) 0%, var(--series-a-end) 100%)",
    "linear-gradient(90deg, var(--series-b) 0%, var(--series-b-end) 100%)",
    "linear-gradient(90deg, var(--series-c) 0%, var(--series-c-end) 100%)",
  ];
  const wrap = domEl("div", { class: "hbar-list" });
  passesList.forEach((p, i) => {
    const val = Number(p.tokens_saved_est || 0);
    const pct = val > 0 ? Math.max(4, (val / max) * 100) : 0;
    const rawName = String(p.pass || "unknown");
    const desc = PASS_DESCRIPTIONS[rawName] || "Prompt compaction pass";
    const fill = domEl("div", {
      class: "hbar-fill",
      style: `width:${pct}%;background:${val > 0 ? grads[i % grads.length] : "transparent"}`,
    });
    wrap.appendChild(domEl("div", { class: "hbar-row", title: `${rawName}: ${desc} (${p.uses || 0} uses)` },
      domEl("span", { class: "hbar-badge" }, rawName),
      domEl("div", { class: "hbar-track" }, fill),
      domEl("span", { class: "hbar-val" }, num(val)),
    ));
  });
  container.replaceChildren(wrap);
}

function renderModeDonut(container, parts, totalReqs) {
  const colors = ["var(--series-a)", "var(--series-b)", "var(--series-c)", "var(--series-d)"];
  const sum = parts.reduce((a, p) => a + p.value, 0);
  const total = totalReqs != null ? totalReqs : sum;
  const svg = svgEl("svg", { viewBox: "0 0 120 120", role: "img", "aria-label": `Requests by mode total ${total}` });
  const cx = 60, cy = 60, r = 47;
  svg.appendChild(svgEl("circle", { cx, cy, r, fill: "none", stroke: "var(--line)", "stroke-width": 11 }));
  if (sum > 0) {
    const circ = 2 * Math.PI * r;
    const gap = parts.length > 1 ? 4 : 0;
    let offset = 0;
    parts.forEach((p, i) => {
      const segLen = Math.max(2, (p.value / sum) * circ - gap);
      svg.appendChild(svgEl("circle", {
        cx, cy, r, fill: "none",
        stroke: colors[i % colors.length], "stroke-width": 11,
        "stroke-linecap": "round",
        "stroke-dasharray": `${segLen} ${circ - segLen}`,
        "stroke-dashoffset": -offset,
        transform: `rotate(-90 ${cx} ${cy})`,
      }));
      offset += (p.value / sum) * circ;
    });
  }
  const ringBox = domEl("div", { class: "donut-ring-box" },
    svg,
    domEl("div", { class: "donut-center" },
      domEl("span", { class: "donut-center-val" }, num(total)),
      domEl("span", { class: "donut-center-lbl" }, total === 1 ? "request" : "requests"),
    ),
  );
  const legend = domEl("div", { class: "donut-legend" });
  if (!parts.length) {
    legend.appendChild(domEl("div", { class: "muted" }, "No requests in range."));
  } else {
    parts.forEach((p, i) => {
      const pct = sum > 0 ? Math.round((p.value / sum) * 100) : 0;
      legend.appendChild(domEl("div", { class: "donut-legend-row" },
        domEl("span", { class: "legend-dot", style: `background:${colors[i % colors.length]}` }),
        domEl("span", {}, p.label),
        domEl("span", { class: "donut-legend-val" }, `${num(p.value)} (${pct}%)`),
      ));
    });
  }
  container.replaceChildren(domEl("div", { class: "donut-wrap" }, ringBox, legend));
}

function renderFunnel(s) {
  const el = $("funnel-body");
  if (!el) return;
  const base = Number(s.prompt_tokens_baseline_est || 0);
  const passSaved = Number(s.pass_tokens_saved_est || 0);
  const actual = Number(s.prompt_tokens_actual || 0);
  const cacheHits = Number(s.cache_hits || 0);
  const cacheBase = Number(s.cache_hit_baseline_est || 0);
  const cacheSaved = Number(s.cache_hit_tokens_saved_est || 0);
  const residual = s.residual_tokens_delta_est != null
    ? Number(s.residual_tokens_delta_est)
    : Number(s.tokens_saved_est || 0) - cacheSaved - passSaved;
  const afterPasses = Math.max(0, base - passSaved);
  const scaleMax = Math.max(base, actual, afterPasses, cacheBase, 1);

  const mkRow = (label, value, cls, tip) =>
    domEl("div", { class: "funnel-row", title: tip || "" },
      domEl("span", { class: "funnel-lbl" }, label),
      domEl("div", { class: "funnel-track" },
        domEl("div", { class: `funnel-fill ${cls}`, style: `width:${value > 0 ? Math.max(3, (value / scaleMax) * 100) : 0}%` }),
      ),
      domEl("span", { class: "funnel-val" }, num(value)),
    );

  const split = domEl("div", { class: "funnel-split" },
    domEl("span", { class: "split-pill cache", title: "P9 exact-match response cache hits are tracked separately from prompt compaction passes." },
      `P9 cache: ${num(cacheHits)} hit${cacheHits === 1 ? "" : "s"} (${num(cacheSaved)} est saved)`),
    domEl("span", { class: "split-pill passes", title: "Estimated prompt token reductions from active compaction passes." },
      `Passes: ${num(passSaved)} est saved`),
    domEl("span", { class: "split-pill residual", title: "Difference between chars/4 JSON baseline estimate and provider tokenizer count (P9 + Passes + Residual = Total saved)." },
      `Tokenizer/residual: ${num(residual)} est`),
  );
  el.replaceChildren(
    mkRow("Baseline est.", base, "base", "baseline is an estimate from chars/4 of the original prompt"),
    mkRow("After passes", afterPasses, "passes", "Baseline estimate minus compaction pass reductions"),
    mkRow("Actual prompt", actual, "actual", "Actual prompt tokens reported by the provider"),
    mkRow("Cached reads", cacheBase, "cache", "Baseline-estimated prompt tokens served by P9 exact cache"),
    split,
  );
}

function renderSavedHero(s) {
  const lblEl = $("saved-hero-label");
  const bodyEl = $("saved-hero-body");
  if (!lblEl || !bodyEl) return;
  const sv = Number(s.tokens_saved_est || 0);
  const neg = sv < 0;
  const label = neg ? "Net increase (estimated)" : "Prompt tokens saved (estimated)";
  const pctNum = Math.abs(Number(s.tokens_saved_pct_est || 0));
  const pctStr = pctNum + "%";
  const val = neg ? num(-sv) + ` (+${pctStr} increase)` : num(sv) + ` (${pctStr})`;
  const lblTextEl = $("saved-hero-label-text");
  if (lblTextEl) {
    lblTextEl.textContent = label;
  } else {
    const textNode = [...lblEl.childNodes].reverse().find((n) => n.nodeType === 3 && n.textContent.trim());
    if (textNode) textNode.textContent = " " + label;
    else lblEl.appendChild(document.createTextNode(label));
  }
  lblEl.title = "baseline is an estimate from chars/4 of the original prompt";

  const microBar = domEl("div", { class: "saved-micro-track", title: `${pctStr} vs baseline estimate` },
    domEl("div", {
      class: `saved-micro-fill ${neg ? "neg" : ""}`,
      style: `width:${Math.min(100, Math.max(sv !== 0 ? 4 : 0, pctNum))}%`,
    }),
  );

  const metaParts = `${num(s.completion_tokens || 0)} completion · ${num(s.reasoning_tokens || 0)} reasoning`;
  const exclNode = s.excluded_count
    ? domEl("span", { class: "tag" }, `${num(s.excluded_count)} unmeasured older rows excluded`)
    : null;

  const isUnpriced = s.cost_saved_usd == null;
  const costRow = domEl("div", { class: "cost-row" },
    domEl("span", { class: "muted" }, isUnpriced ? "Cost saved (provider did not report a price)" : "Estimated cost saved"),
    domEl("span", { class: isUnpriced ? "cost-val soft" : "cost-val" },
      isUnpriced ? "unpriced" : "$" + Number(s.cost_saved_usd).toFixed(4)),
  );
  bodyEl.replaceChildren(
    domEl("div", { class: `saved-big ${neg ? "neg" : (sv > 0 ? "pos" : "")}`, title: "baseline is an estimate from chars/4 of the original prompt" }, val),
    microBar,
    domEl("div", { class: "saved-meta" }, metaParts, exclNode),
    costRow,
  );
}

function renderInsightsCard(ins) {
  const badge = $("insights-badge");
  const body = $("insights-body");
  if (!badge || !body) return;
  const sourceLabel = {
    demo_canned: "demo · canned",
    llm: ins.cached ? "LLM · cached" : "LLM",
    deterministic_fallback: ins.cached ? "deterministic · cached" : "deterministic",
  }[ins.source] || "summary";
  badge.textContent = sourceLabel;

  const list = Array.isArray(ins.highlights) && ins.highlights.length
    ? domEl("ul", { class: "insight-list" }, ins.highlights.map((h) => domEl("li", {}, h)))
    : null;
  body.classList.remove("muted");
  body.replaceChildren(
    domEl("div", { class: "insight-title" }, ins.title || "Daily insight"),
    domEl("p", { class: "insight-text" }, ins.insight || ""),
    list,
    domEl("div", { class: "insight-note" }, `${ins.date || ""} · ${ins.note || ""}`.trim()),
  );
}

async function refreshInsights(rng) {
  const badge = $("insights-badge");
  const body = $("insights-body");
  if (!badge || !body) return;
  try {
    const ins = await api(`/ui/api/insights?range=${rng}`);
    clearError();
    renderInsightsCard(ins);
  } catch (e) {
    badge.textContent = "unavailable";
    body.classList.add("muted");
    body.textContent = String(e.message || "").includes("401")
      ? authHint("insights")
      : "Insight unavailable right now.";
  }
}

async function askMetricsAction(question) {
  const q = String(question || "").trim();
  const box = $("ask-result");
  const btn = $("ask-submit");
  if (!q || !box) return;
  box.classList.remove("hidden");
  box.replaceChildren(domEl("div", { class: "muted" }, "Analyzing live metrics…"));
  if (btn) btn.disabled = true;
  try {
    const resp = await fetch("/ui/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers() },
      body: JSON.stringify({ question: q, range: state.range }),
    });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const msg = resp.status === 401
        ? authHint("ask")
        : resp.status === 429
          ? "Rate limit reached (429): please wait a minute."
          : (body.detail || `Ask failed (${resp.status})`);
      box.replaceChildren(domEl("div", { style: "color:var(--danger);font-weight:600" }, msg));
      return;
    }
    clearError();
    const badge = body.source === "llm" ? "LLM · grounded" : "Deterministic fallback";
    box.replaceChildren(
      domEl("div", { class: "ask-result-head" },
        domEl("strong", {}, q),
        domEl("span", { class: "tag" }, badge),
      ),
      domEl("p", {}, body.answer || ""),
      domEl("div", { class: "ask-note" }, body.note || ""),
    );
  } catch (e) {
    box.replaceChildren(domEl("div", { style: "color:var(--danger)" }, "Ask failed: " + (e.message || "network error")));
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function loadUiConfig() {
  const link = $("grafana-link");
  const tokenRow = $("token-row");
  try {
    const cfg = await api("/ui/api/config");
    state.authMode = (cfg && cfg.auth_mode) || "single";
    if (tokenRow) {
      tokenRow.classList.toggle("hidden", state.authMode === "byok");
    }
    if (link) {
      if (cfg && typeof cfg.grafana_url === "string" && /^https?:\/\//.test(cfg.grafana_url)) {
        link.setAttribute("href", cfg.grafana_url);
        link.classList.remove("hidden");
      } else {
        link.classList.add("hidden");
      }
    }
  } catch {
    if (link) link.classList.add("hidden");
  }
}

/* ---------- pages ---------- */
function showPage(name) {
  document.querySelectorAll(".page").forEach((p) => p.classList.add("hidden"));
  $("page-" + name).classList.remove("hidden");
  document.querySelectorAll(".nav-btn").forEach((b) =>
    b.classList.toggle("active", b.dataset.page === name));
  if (name === "overview") refreshOverview();
  if (name === "specs") {
    const hdr = $("specs-list-header");
    const list = $("specs-list");
    const viewer = $("spec-viewer");
    if (hdr) hdr.classList.remove("hidden");
    if (list) list.classList.remove("hidden");
    if (viewer) viewer.classList.add("hidden");
    refreshSpecs();
  }
  if (name === "connect") renderConnect();
  if (name === "newspec") {
    const qBox = $("questions-box");
    const readyBox = $("spec-ready-actions");
    const prog = $("spec-progress");
    const hasActiveQuestions = qBox && !qBox.classList.contains("hidden");
    const hasReadyAction = readyBox && !readyBox.classList.contains("hidden");
    if (!hasActiveQuestions && !hasReadyAction) {
      setNewSpecStep(1);
      if (prog && /quick questions|ready!/i.test(prog.textContent || "")) {
        prog.textContent = "Ready when you are.";
      }
    }
  }
}

async function refreshOverview() {
  const rng = state.range;
  try {
    const [summary, series, passes, reqs, bench] = await Promise.all([
      api(`/ui/api/summary?range=${rng}`),
      api(`/ui/api/series?range=${rng}`),
      api(`/ui/api/passes?range=${rng}`),
      api(`/ui/api/requests?range=${rng}&limit=50&offset=${state.page * 50}`),
      api("/ui/api/benchmarks"),
    ]);
    clearError();
    $("demo-banner").classList.toggle("hidden", !summary.demo);
    window.__ledgerSavedEst = summary.tokens_saved_est;
    state.lastReqs = reqs;
    const sub = $("overview-subtitle");
    if (sub) sub.textContent = `Estimated Ledger · last ${summary.range}`;
    renderFunnel(summary);
    renderSavedHero(summary);
    renderKpis(summary);
    renderCharts(series, passes, reqs, summary);
    renderRequests(reqs);
    renderBench(bench);
    refreshInsights(rng);
    const empty = summary.requests === 0;
    $("empty-state").classList.toggle("hidden", !empty);
    if (empty) renderConnect();
  } catch (e) { showError("Overview load failed: " + e.message); }
}

function kpiIconSvg(kind) {
  const paths = {
    cache: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>',
    req: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    pass: '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/>',
    guard: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    lat: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  };
  const svg = svgEl("svg", {
    class: "kpi-icon", width: 14, height: 14, viewBox: "0 0 24 24",
    fill: "none", stroke: "currentColor", "stroke-width": 1.6,
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true",
  });
  const tmp = new DOMParser().parseFromString(`<svg xmlns="${NS}">${paths[kind] || ""}</svg>`, "image/svg+xml");
  [...tmp.documentElement.childNodes].forEach((n) => svg.appendChild(document.importNode(n, true)));
  return svg;
}

function renderKpis(s) {
  const win = " (Ledger, last " + s.range + ")";
  const ptCount = Number(s.passthroughs || 0);
  const tiles = [
    domEl("div", { class: "kpi-tile", title: "Cache hit rate" + win },
      domEl("div", { class: "kpi-head" }, domEl("div", { class: "l" }, "Cache hit rate"), kpiIconSvg("cache")),
      domEl("div", { class: "v" }, `${s.cache_hit_rate}%`),
      domEl("div", { class: "d" }, `${num(s.cache_hits || 0)} / ${num(s.requests || 0)} hits`),
    ),
    domEl("div", { class: "kpi-tile", title: "Requests proxied" + win },
      domEl("div", { class: "kpi-head" }, domEl("div", { class: "l" }, "Requests proxied"), kpiIconSvg("req")),
      domEl("div", { class: "v" }, num(s.requests)),
      domEl("div", { class: "d" }, `${num(s.non_cache_requests ?? Math.max(0, (s.requests || 0) - (s.cache_hits || 0)))} uncached`),
    ),
  ];
  if (ptCount > 0) {
    const ptBtn = domEl("button", {
      type: "button",
      class: "kpi-tile amber",
      id: "passthrough-kpi-btn",
      title: "Click to filter Recent requests to passthrough rows",
    },
      domEl("div", { class: "kpi-head" }, domEl("div", { class: "l" }, "Passthroughs"), kpiIconSvg("pass")),
      domEl("div", { class: "v" }, num(ptCount)),
      domEl("div", { class: "d" }, "Click to filter rows"),
    );
    ptBtn.addEventListener("click", () => {
      state.passthroughOnly = true;
      if (state.lastReqs) renderRequests(state.lastReqs);
      const rc = $("requests-card");
      if (rc && typeof rc.scrollIntoView === "function") rc.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    tiles.push(ptBtn);
  } else {
    tiles.push(domEl("div", { class: "kpi-tile", title: "Passthroughs" + win },
      domEl("div", { class: "kpi-head" }, domEl("div", { class: "l" }, "Passthroughs"), kpiIconSvg("pass")),
      domEl("div", { class: "v" }, "0"),
      domEl("div", { class: "d" }, domEl("span", { class: "kpi-dot" }), "All optimized"),
    ));
  }
  tiles.push(
    domEl("div", { class: "kpi-tile", title: "reverted passes / invalid originals" + win },
      domEl("div", { class: "kpi-head" }, domEl("div", { class: "l" }, "Validity-guard"), kpiIconSvg("guard")),
      domEl("div", { class: "v" }, `${num(s.invalid_after_pass_events)} / ${num(s.invalid_original_events)}`),
      domEl("div", { class: "d" }, "reverted / invalid"),
    ),
    domEl("div", { class: "kpi-tile", title: "Added latency p95" + win },
      domEl("div", { class: "kpi-head" }, domEl("div", { class: "l" }, "Added latency p95"), kpiIconSvg("lat")),
      domEl("div", { class: "v" }, `${s.latency_p95_ms} ms`),
      domEl("div", { class: "d" }, "proxy overhead"),
    ),
  );
  $("kpis").replaceChildren(...tiles);
}

function renderCharts(series, passes, reqs, summary) {
  const pts = series.points || [];
  const labels = pts.map((p) => p.bucket || "");
  const base = pts.map((p) => p.prompt_tokens_baseline_est ?? p.tokens_baseline_est);
  const act = pts.map((p) => p.prompt_tokens_actual ?? p.tokens_actual);
  renderHtmlLegend($("legend-tokens"), [
    { label: "baseline-est (prompt)", color: "var(--series-a)" },
    { label: "actual (prompt)", color: "var(--series-b)" },
  ]);
  renderSeriesPlot($("chart-tokens"), [
    { label: "baseline-est (prompt)", values: base, color: "var(--series-a)", gradient: "linear-gradient(180deg, var(--series-a) 0%, var(--series-a-end) 100%)", area: true },
    { label: "actual (prompt)", values: act, color: "var(--series-b)", gradient: "linear-gradient(180deg, var(--series-b) 0%, var(--series-b-end) 100%)" },
  ], labels, { id: "tok", height: 185, range: summary && summary.range });
  const fbTokensText = pts.length
    ? "Baseline-est vs actual tokens: " + pts.map((p) => `${shortBucketLabel(p.bucket, summary?.range)} baseline=${p.prompt_tokens_baseline_est ?? p.tokens_baseline_est} actual=${p.prompt_tokens_actual ?? p.tokens_actual}`).join("; ")
    : "No data in range.";
  $("fb-tokens").textContent = fbTokensText;
  const tokChartEl = $("chart-tokens");
  if (tokChartEl) tokChartEl.setAttribute("aria-label", fbTokensText);

  renderPassesBars($("chart-passes"), passes.passes || []);
  $("fb-passes").textContent = (passes.passes || []).map((p) => `${p.pass}: ${num(p.tokens_saved_est)}`).join("; ") || "No data.";

  const cachePts = pts.map((p) => (p.requests ? Math.round((1000 * p.cache_hits) / p.requests) / 10 : 0));
  renderHtmlLegend($("legend-cache"), [{ label: "cache hit %", color: "var(--series-b)" }]);
  renderSeriesPlot($("chart-cache"), [
    { label: "cache hit %", values: cachePts, color: "var(--series-b)", gradient: "linear-gradient(180deg, var(--series-b) 0%, var(--series-b-end) 100%)", area: true },
  ], labels, { id: "cache", height: 145, unit: "%", yMax: 100, range: summary && summary.range });
  $("fb-cache").textContent = pts.length
    ? "avg " + (cachePts.reduce((a, b) => a + b, 0) / cachePts.length).toFixed(1) + "%"
    : "No data.";

  const byMode = (summary && summary.by_mode && Object.keys(summary.by_mode).length) ? summary.by_mode : {};
  if (Object.keys(byMode).length === 0) {
    (reqs.items || []).forEach((r) => { byMode[r.mode] = (byMode[r.mode] || 0) + 1; });
  }
  const totalModeReqs = (summary && summary.requests != null) ? summary.requests : Object.values(byMode).reduce((a, b) => a + b, 0);
  const modeTag = $("modes-total-tag");
  if (modeTag) modeTag.textContent = `Total: ${num(totalModeReqs)}`;
  renderModeDonut($("chart-modes"), Object.entries(byMode).map(([label, value]) => ({ label, value })), totalModeReqs);
  $("fb-modes").textContent = `Total: ${num(totalModeReqs)} (${Object.entries(byMode).map(([m, c]) => `${m}: ${c}`).join("; ") || "No data"})`;

  renderHtmlLegend($("legend-latency"), [
    { label: "p50", color: "var(--series-a)" },
    { label: "p95", color: "var(--series-c)" },
  ]);
  renderSeriesPlot($("chart-latency"), [
    { label: "p50", values: pts.map((p) => p.latency_p50_ms), color: "var(--series-a)", gradient: "linear-gradient(180deg, var(--series-a) 0%, var(--series-a-end) 100%)" },
    { label: "p95", values: pts.map((p) => p.latency_p95_ms), color: "var(--series-c)", gradient: "linear-gradient(180deg, var(--series-c) 0%, var(--series-c-end) 100%)" },
  ], labels, { id: "lat", height: 145, unit: "ms", range: summary && summary.range });
  $("fb-latency").textContent = pts.length
    ? "p95 max " + Math.max(...pts.map((p) => p.latency_p95_ms)) + " ms"
    : "No data.";
}

function fmtShortTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function renderRequests(reqs) {
  const cols = [
    { key: "time", label: "Time" },
    { key: "model", label: "Model" },
    { key: "mode", label: "Mode" },
    { key: "tokens_baseline_est", label: "Baseline est." },
    { key: "prompt_tokens_actual", label: "Actual prompt", title: "Provider-reported prompt tokens (total in+out shown muted). Saved % compares prompt tokens only." },
    { key: "saved_pct", label: "Saved", title: "Prompt tokens saved % vs baseline estimate (chars/4)." },
    { key: "passes_applied", label: "Passes" },
    { key: "cache_hit", label: "Cache" },
    { key: "passthrough", label: "Passthrough" },
  ];
  const bar = $("passthrough-filter-bar");
  if (bar) bar.classList.toggle("hidden", !state.passthroughOnly);
  let items = [...(reqs.items || [])];
  if (state.passthroughOnly) {
    items = items.filter((r) => Boolean(r.passthrough));
  }
  items.sort((a, b) => {
    const valOf = (row, k) => (k === "prompt_tokens_actual" ? (row.prompt_tokens_actual ?? row.tokens_actual) : row[k]);
    const va = valOf(a, state.sortKey), vb = valOf(b, state.sortKey);
    return (va > vb ? 1 : va < vb ? -1 : 0) * state.sortDir;
  });
  const page = items.slice(state.page * 50, state.page * 50 + 50);

  const theadRow = domEl("tr", {}, ...cols.map((c) => {
    const arrow = state.sortKey === c.key ? (state.sortDir > 0 ? " ▲" : " ▼") : "";
    const th = domEl("th", { "data-sort": c.key, title: c.title || "" }, c.label + arrow);
    th.addEventListener("click", () => {
      if (state.sortKey === c.key) state.sortDir *= -1;
      else { state.sortKey = c.key; state.sortDir = -1; }
      refreshOverview();
    });
    return th;
  }));

  const rows = page.map((r) => {
    const savedNum = Number(r.saved_pct || 0);
    const savedCls = savedNum > 0 ? "pos" : (savedNum < 0 ? "neg" : "");
    const passesArr = Array.isArray(r.passes_applied)
      ? r.passes_applied
      : String(r.passes_applied || "").split(",").map((x) => x.trim()).filter(Boolean);
    const hasPrompt = r.prompt_tokens_actual !== null && r.prompt_tokens_actual !== undefined;
    const totalTok = Number(r.tokens_actual || 0);
    const actualCell = hasPrompt
      ? domEl("td", {
          class: "tabular",
          title: `Prompt: ${num(r.prompt_tokens_actual)} · Total (in+out): ${num(totalTok)}. Saved % compares prompt tokens only.`,
        },
        num(r.prompt_tokens_actual),
        domEl("span", { class: "muted", style: "font-size:10.5px;margin-left:5px" }, `(${num(totalTok)} tot)`))
      : domEl("td", {
          class: "tabular",
          title: "Total tokens (in+out). Saved % compares prompt tokens only when available.",
        },
        num(totalTok),
        domEl("span", { class: "muted", style: "font-size:10.5px;margin-left:5px" }, "tot"));
    return domEl("tr", {},
      domEl("td", { title: String(r.time || "") }, fmtShortTime(r.time)),
      domEl("td", {}, domEl("code", {}, String(r.model || "—"))),
      domEl("td", {}, String(r.mode || "—")),
      domEl("td", { class: "tabular" }, num(r.tokens_baseline_est)),
      actualCell,
      domEl("td", {}, domEl("span", { class: `saved-cell ${savedCls}` },
        savedNum > 0
          ? domEl("span", { class: "saved-mini-bar" }, domEl("span", { style: `width:${Math.min(100, Math.abs(savedNum))}%` }))
          : null,
        `${savedNum}%`,
      )),
      domEl("td", {}, passesArr.length
        ? passesArr.map((p) => domEl("span", { class: "pass-chip", title: PASS_DESCRIPTIONS[p] || p }, p))
        : domEl("span", { class: "muted" }, "—")),
      domEl("td", {}, domEl("span", { class: `req-pill ${r.cache_hit ? "hit" : ""}` }, r.cache_hit ? "Hit" : "Miss")),
      domEl("td", {}, domEl("span", { class: `req-pill ${r.passthrough ? "pass" : "opt"}` }, r.passthrough ? "Pass" : "Opt")),
    );
  });

  if (!rows.length) {
    rows.push(domEl("tr", {}, domEl("td", { colspan: "9", class: "muted", style: "text-align:center;padding:18px" }, "No matching requests in range.")));
  }
  const table = domEl("table", {}, domEl("thead", {}, theadRow), domEl("tbody", {}, ...rows));
  const prevBtn = domEl("button", { type: "button", class: "ghost", id: "prev" }, "‹");
  const nextBtn = domEl("button", { type: "button", class: "ghost", id: "next" }, "›");
  prevBtn.onclick = () => { if (state.page > 0) { state.page--; refreshOverview(); } };
  nextBtn.onclick = () => { state.page++; refreshOverview(); };
  const pager = domEl("div", { class: "muted", style: "margin-top:10px;display:flex;align-items:center;gap:8px;font-size:12px" },
    `showing ${page.length} of ${reqs.total} · page ${state.page + 1}`,
    prevBtn, nextBtn,
  );
  $("requests-table").replaceChildren(table, pager);
}

function renderBench(b) {
  const el = $("bench-body");
  if (!b.measured) {
    el.innerHTML = `<span class="muted">NOT MEASURED — no benchmark result files found yet.</span>`;
    return;
  }
  const blocks = [];
  const pp = b.proxy_proof;
  if (pp && pp.live && Array.isArray(pp.live.presets)) {
    const liveRows = pp.live.presets.map((p) =>
      `<tr><td>${escapeHtml(p.name)}</td><td class="tabular">${num(p.unopt_prompt)}</td>` +
      `<td class="tabular">${num(p.opt_prompt)}</td><td class="tabular">${num(p.saved)}</td>` +
      `<td class="tabular"><strong>${Number(p.saved_pct).toFixed(1)}%</strong></td>` +
      `<td>${(p.passes || []).map((x) => `<span class="pass-chip">${escapeHtml(x)}</span>`).join("")}</td>` +
      `<td class="tabular">${p.p9_hit ? `Yes (${num(p.p9_hit_ms)} ms)` : "No"}</td>` +
      `<td class="tabular">${num(p.opt_rtt_ms)} ms</td></tr>`).join("");
    const lt = pp.live.total || {};
    const totalRow = `<tr style="font-weight:700;background:var(--bg2)"><td>TOTAL (3 presets)</td>` +
      `<td class="tabular">${num(lt.unopt_prompt)}</td><td class="tabular">${num(lt.opt_prompt)}</td>` +
      `<td class="tabular">${num(lt.saved)}</td><td class="tabular">${Number(lt.saved_pct || 0).toFixed(1)}%</td>` +
      `<td>P4–P7</td><td>—</td><td>—</td></tr>`;
    blocks.push(
      `<p class="muted" style="margin:6px 0 8px">Live actual-to-actual run (${escapeHtml(pp.date || "")}) — ` +
      `model: <code>${escapeHtml(pp.model || "")}</code>, target: <code>${escapeHtml(pp.target || "")}</code></p>` +
      `<div class="table-scroll"><table><thead><tr><th>Preset</th><th>Unopt</th><th>Opt</th><th>Saved</th>` +
      `<th>% Saved</th><th>Passes</th><th>P9 hit check*</th><th>Opt RTT</th></tr></thead>` +
      `<tbody>${liveRows}${totalRow}</tbody></table></div>` +
      `<p class="muted" style="font-size:11.5px;margin:6px 0 12px">*${escapeHtml(lt.p9_note || "P9 checks separate from TOTAL.")}</p>`,
    );
    if (pp.key_free_baseline && Array.isArray(pp.key_free_baseline.presets)) {
      const kfRows = pp.key_free_baseline.presets.map((p) =>
        `<tr><td>${escapeHtml(p.name)}</td><td class="tabular">${num(p.before_est)}</td>` +
        `<td class="tabular">${num(p.after_est)}</td><td class="tabular">${num(p.saved_est)}</td>` +
        `<td class="tabular"><strong>${Number(p.saved_pct).toFixed(1)}%</strong></td>` +
        `<td>${(p.passes || []).map((x) => `<span class="pass-chip">${escapeHtml(x)}</span>`).join("")}</td></tr>`).join("");
      const kt = pp.key_free_baseline.total || {};
      const kfTotal = `<tr style="font-weight:700;background:var(--bg2)"><td>TOTAL</td>` +
        `<td class="tabular">${num(kt.before_est)}</td><td class="tabular">${num(kt.after_est)}</td>` +
        `<td class="tabular">${num(kt.saved_est)}</td><td class="tabular">${Number(kt.saved_pct || 0).toFixed(1)}%</td>` +
        `<td>P4–P7</td></tr>`;
      blocks.push(
        `<p class="muted" style="margin:6px 0 8px">Key-free baseline (<code>${escapeHtml(pp.key_free_baseline.endpoint || "POST /v1/optimize")}</code>) — ` +
        `${escapeHtml(pp.key_free_baseline.method || "chars/4 estimate")}</p>` +
        `<div class="table-scroll"><table><thead><tr><th>Preset</th><th>Before (est)</th><th>After (est)</th>` +
        `<th>Saved (est)</th><th>% Saved</th><th>Passes</th></tr></thead>` +
        `<tbody>${kfRows}${kfTotal}</tbody></table></div>`,
      );
    }
    if (pp.scope_note) {
      blocks.push(`<p class="muted" style="font-size:11.5px;margin:8px 0 4px"><strong>Scope note:</strong> ${escapeHtml(pp.scope_note)}</p>`);
    }
  }
  const one = (exp) => {
    const d = b[exp];
    if (!d || !d.summary) return "";
    const p = d.paired;
    const pairedHtml = p && p.paired_n
      ? `<p class="muted">Paired (all modes completed): n=${p.paired_n}, ` +
        Object.entries(p.per_config).map(([cfg, s]) =>
          `${escapeHtml(cfg)}: ${s.tokens_in_avg} tok-in` +
          (s.tokens_in_delta_pct != null ? ` (${s.tokens_in_delta_pct > 0 ? "+" : ""}${s.tokens_in_delta_pct}%)` : "")
        ).join(", ") +
        `, tasks with differing outcomes: ${p.tasks_with_different_outcomes}</p>`
      : `<p class="muted">${exp.toUpperCase()} paired: NOT MEASURED</p>`;
    const rows = Object.entries(d.summary).map(([cfg, s]) =>
      `<tr><td>${escapeHtml(cfg)}</td><td>${s.n}</td><td>${(100 * s.pass_rate).toFixed(1)}%</td>` +
      `<td>${num(s.tokens_in_avg)}</td><td>${num(s.tokens_out_avg)}</td><td>${s.iterations_avg}</td></tr>`);
    return `<p>${exp.toUpperCase()} — model: <code>${escapeHtml(d.builder_model || "")}</code>, cells: ${d.n_cells}</p>` +
      `<div class="table-scroll"><table><thead><tr><th>config</th><th>n</th><th>pass rate</th><th>tokens in avg</th><th>tokens out avg</th><th>iterations</th></tr></thead>` +
      `<tbody>${rows.join("")}</tbody></table></div>${pairedHtml}`;
  };
  let warning = "";
  const e4 = b.e4, ledgerSaved = (window.__ledgerSavedEst || 0) > 0;
  const balDelta = e4 && e4.paired && e4.paired.per_config &&
    e4.paired.per_config.balanced && e4.paired.per_config.balanced.tokens_in_delta_pct;
  if (ledgerSaved && balDelta != null && balDelta > 0) {
    warning = `<div class="banner">⚠ Ledger estimates savings while the paired E4 measurement shows balanced input tokens INCREASED ` +
      `(+${balDelta}% vs off) — the ledger baseline is an estimate; trust the paired measurement.</div>`;
  }
  const eHtml = one("e4") + one("e5");
  if (eHtml) blocks.push(`<details style="margin-top:10px"><summary class="muted" style="cursor:pointer;font-size:12px">Legacy coding-agent evals (E4 / E5)</summary>${eHtml}</details>`);
  el.innerHTML = warning + (blocks.join("") || `<span class="muted">NOT MEASURED</span>`);
}

/* ---------- specs ---------- */
let allSpecs = [];

function isEvalSession(s) {
  const idea = s.idea || "";
  const sid = s.id || "";
  const evalPattern = /\bvariant\s*\d+\b|\bv\d+\b|\beval\b|\bbenchmark\b|\bprompt[-_]?\d+\b/i;
  return evalPattern.test(idea) || evalPattern.test(sid);
}

function specDisplayTitle(idea, sid) {
  const clean = String(idea || "").replace(/\s+/g, " ").trim();
  if (!clean) return sid || "Untitled specification";
  if (clean.length <= 55) return clean;
  const slice = clean.slice(0, 52);
  const lastSpace = slice.lastIndexOf(" ");
  const trimmed = (lastSpace > 20 ? slice.slice(0, lastSpace) : slice).replace(/[\s,.;:\-–—]+$/, "");
  return trimmed + "…";
}

function friendlyStatusBadge(status, failureReason) {
  if (status === "ready") return `<span class="status-pill ready">Ready</span>`;
  if (status === "awaiting_user") return `<span class="status-pill warn">Needs answers</span>`;
  if (status === "failed") {
    return `<span class="status-pill danger">Failed</span>` +
      (failureReason ? `<div class="muted" style="font-size:11px;margin-top:2px">${escapeHtml(failureReason)}</div>` : "");
  }
  if (status === "cancelled") return `<span class="status-pill">Paused</span>`;
  return `<span class="status-pill">Working…</span>`;
}

function renderSpecsList() {
  const list = $("specs-list");
  if (!list) return;
  const hideEval = $("specs-hide-eval") ? $("specs-hide-eval").checked : true;
  const statusFilter = $("specs-status-filter") ? $("specs-status-filter").value : "all";

  let filtered = allSpecs;
  if (hideEval) {
    filtered = filtered.filter((s) => !isEvalSession(s));
  }
  if (statusFilter && statusFilter !== "all") {
    filtered = filtered.filter((s) => s.status === statusFilter);
  }

  if (!filtered.length) {
    list.innerHTML = `<div class="muted">No specifications yet. Click <strong>New spec</strong> to create one.</div>`;
    return;
  }

  list.innerHTML = `<table><thead><tr><th>Specification</th><th>Status</th><th>Version</th><th></th></tr></thead><tbody>` +
    filtered.map((s) => {
      const title = specDisplayTitle(s.idea, s.id);
      const badge = friendlyStatusBadge(s.status, s.failure_reason);
      const hasVersion = s.current_version !== null && s.current_version !== undefined;
      let actionHtml = "";
      if (s.status === "awaiting_user") {
        actionHtml = `<button class="primary" data-answer-btn="${escapeHtml(s.id)}">Answer questions</button>`;
      } else if (hasVersion) {
        actionHtml = `<button class="ghost" data-view="${escapeHtml(s.id)}">View</button>`;
      } else if (s.status === "failed") {
        actionHtml = `<span class="muted" style="font-size:12px">No version</span>`;
      } else {
        actionHtml = `<button class="ghost" data-resume-sse="${escapeHtml(s.id)}">Check progress</button>`;
      }
      return `<tr>` +
        `<td><div style="font-weight:600;color:var(--text-strong)">${escapeHtml(title)}</div>` +
        `<div class="muted" style="font-size:11px"><code>${escapeHtml(s.id)}</code></div></td>` +
        `<td>${badge}</td>` +
        `<td>${hasVersion ? `v${escapeHtml(String(s.current_version))}` : "-"}</td>` +
        `<td>${actionHtml}</td></tr>`;
    }).join("") +
    `</tbody></table>`;

  list.querySelectorAll("[data-view]").forEach((b) =>
    b.addEventListener("click", () => viewSpec(b.dataset.view)));

  list.querySelectorAll("[data-answer-btn]").forEach((b) =>
    b.addEventListener("click", () => {
      showPage("newspec");
      location.hash = "newspec";
      setNewSpecStep(2);
      $("spec-progress").textContent = "Quick questions ready — answer below or skip with smart defaults.";
      loadBlockingQuestions(b.dataset.answerBtn);
    }));

  list.querySelectorAll("[data-resume-sse]").forEach((b) =>
    b.addEventListener("click", () => {
      showPage("newspec");
      location.hash = "newspec";
      setNewSpecStep(1);
      listenEvents(b.dataset.resumeSse);
    }));
}

async function openQuestionForm(sid) {
  showPage("newspec");
  location.hash = "newspec";
  setNewSpecStep(2);
  await loadBlockingQuestions(sid);
}

async function refreshSpecs() {
  try {
    const d = await api("/ui/api/sessions");
    allSpecs = d.sessions || [];
    renderSpecsList();
  } catch (e) { showError("Specs load failed: " + e.message); }
}

function scrollToPageTop() {
  try { window.scrollTo({ top: 0, behavior: "instant" }); }
  catch (_) { window.scrollTo(0, 0); }
}

function showSpecsListView() {
  const hdr = $("specs-list-header");
  const list = $("specs-list");
  const viewer = $("spec-viewer");
  if (hdr) hdr.classList.remove("hidden");
  if (list) list.classList.remove("hidden");
  if (viewer) viewer.classList.add("hidden");
  scrollToPageTop();
}

async function viewSpec(sid) {
  try {
    const hdr = $("specs-list-header");
    const list = $("specs-list");
    const r = await fetch("/ui/api/sessions/" + encodeURIComponent(sid), { headers: headers() });
    if (hdr) hdr.classList.add("hidden");
    if (list) list.classList.add("hidden");
    if (r.status === 404) {
      const v = $("spec-viewer");
      if (v) {
        v.classList.remove("hidden");
        const backBtn = domEl("button", { type: "button", class: "ghost back-specs-btn" }, "← Back to all specs");
        backBtn.addEventListener("click", showSpecsListView);
        const box = domEl("div", { class: "card" },
          backBtn,
          domEl("h2", { style: "margin-top:0" }, "No specification yet"),
          domEl("p", { class: "muted" }, "No specification yet — answer the quick questions first or wait for generation to finish."),
        );
        const ansBtn = domEl("button", { type: "button", class: "primary" }, "Answer questions");
        ansBtn.addEventListener("click", () => openQuestionForm(sid));
        box.appendChild(ansBtn);
        v.replaceChildren(box);
        scrollToPageTop();
      }
      return;
    }
    if (!r.ok) throw new Error(`${r.status}`);
    const d = await r.json();
    state.specCache[sid] = d;
    const v = $("spec-viewer");
    v.classList.remove("hidden");
    const hasSpeech = Boolean(d.speech && typeof d.speech === "object");
    const hasSpecMd = Boolean(hasSpeech && typeof d.speech.spec_markdown === "string" && d.speech.spec_markdown.trim());
    const primaryTabs = [];
    if (hasSpecMd) {
      primaryTabs.push({ id: "specification", label: "Specification" });
    } else {
      primaryTabs.push({ id: "master_spec", label: "Master spec" });
    }
    if (hasSpeech) {
      primaryTabs.push(
        { id: "bdd_tests", label: "Test cases" },
        { id: "diagrams", label: "Diagrams" },
      );
    }
    const devTabs = [];
    if (hasSpeech) devTabs.push({ id: "build_pack", label: "Build pack" });
    devTabs.push(
      { id: "contract", label: "Contract" },
      { id: "sub_specs", label: "Sub-specs" },
      { id: "assumptions", label: "Assumptions" },
    );
    if (hasSpecMd) devTabs.push({ id: "master_spec", label: "Master spec" });

    const card = domEl("div", { class: "card" });
    const backBtn = domEl("button", { type: "button", class: "ghost back-specs-btn" }, "← Back to all specs");
    backBtn.addEventListener("click", showSpecsListView);
    card.appendChild(backBtn);
    card.appendChild(domEl("h2", { style: "font-size:17px" }, `${specDisplayTitle(d.master_spec?.summary, sid)} — v${d.version}`));
    const warnings = (d.validation && Array.isArray(d.validation.warnings)) ? d.validation.warnings : [];
    if (warnings.length) {
      const warnBox = domEl("div", { class: "spec-warning-banner" },
        domEl("strong", {}, `Validation notes (${warnings.length}): `),
        warnings.join(" · "),
      );
      card.appendChild(warnBox);
    }

    const tabRow = domEl("div", { class: "row spec-tabs", style: "align-items:center" });
    const makeTabBtn = (t) => {
      const btn = domEl("button", { type: "button", class: "ghost spec-tab-btn", "data-tab": t.id }, t.label);
      btn.addEventListener("click", () => {
        tabRow.querySelectorAll(".spec-tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        renderSpecTab(sid, t.id);
      });
      return btn;
    };
    primaryTabs.forEach((t) => tabRow.appendChild(makeTabBtn(t)));

    const devGroup = domEl("div", { class: "spec-dev-group" },
      domEl("span", { class: "spec-dev-label" }, "For developers"),
    );
    devTabs.forEach((t) => devGroup.appendChild(makeTabBtn(t)));
    devGroup.appendChild(domEl("a", {
      class: "ghost",
      href: `/sessions/${encodeURIComponent(sid)}/export?format=openapi`,
      target: "_blank", rel: "noopener",
    }, "openapi.yaml"));
    tabRow.appendChild(devGroup);

    card.appendChild(tabRow);
    card.appendChild(domEl("div", { id: "tab-body" }));
    card.appendChild(domEl("div", { class: "muted", id: "diff-line" }));
    v.replaceChildren(card);
    if (d.diff_from_previous) {
      $("diff-line").textContent =
        `diff v${d.diff_from_previous.from}→v${d.diff_from_previous.to}: ` +
        (d.diff_from_previous.breaking ? "BREAKING CHANGES: " : "") +
        d.diff_from_previous.changes.map((c) => c.kind).join(", ");
    }
    const defaultTab = hasSpecMd ? "specification" : "master_spec";
    const firstBtn = tabRow.querySelector(`[data-tab="${defaultTab}"]`);
    if (firstBtn) firstBtn.classList.add("active");
    renderSpecTab(sid, defaultTab);
    scrollToPageTop();
  } catch (e) { showError("Spec view failed: " + e.message); }
}

function appendInlineCodeAndText(parent, text) {
  const codeRe = /(`[^`]+`)/g;
  let last = 0;
  let m;
  while ((m = codeRe.exec(text)) !== null) {
    if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
    parent.appendChild(domEl("code", {}, m[0].slice(1, -1)));
    last = m.index + m[0].length;
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
}

function appendInlineMarkdown(parent, text) {
  const tokenRe = /(`[^`]+`|\*\*[\s\S]+?\*\*)/g;
  let last = 0;
  let m;
  while ((m = tokenRe.exec(text)) !== null) {
    if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
    const tok = m[0];
    if (tok.startsWith("`")) {
      parent.appendChild(domEl("code", {}, tok.slice(1, -1)));
    } else {
      const strong = domEl("strong", {});
      appendInlineCodeAndText(strong, tok.slice(2, -2));
      parent.appendChild(strong);
    }
    last = m.index + tok.length;
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
}

function renderMarkdownToDom(mdText) {
  const root = domEl("div", { class: "spec-md" });
  const tocH2 = [];
  const tocH3 = [];
  const lines = String(mdText || "").replace(/\r\n/g, "\n").split("\n");
  let i = 0;
  let slugSeq = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }

    if (line.trim().startsWith("```")) {
      const codeLines = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      root.appendChild(domEl("pre", { class: "snippet" }, domEl("code", {}, codeLines.join("\n"))));
      continue;
    }

    const hMatch = /^(#{1,4})\s+(.+)$/.exec(line);
    if (hMatch) {
      const level = hMatch[1].length;
      const headingText = hMatch[2].trim();
      const tag = `h${level}`;
      const hEl = domEl(tag, {});
      appendInlineMarkdown(hEl, headingText);
      if (level === 2 || level === 3) {
        slugSeq += 1;
        const cleanTitle = headingText.replace(/[`*]/g, "").trim();
        const slug = `spec-sec-${slugSeq}-${cleanTitle.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")}`;
        hEl.id = slug;
        if (level === 2) tocH2.push({ id: slug, text: cleanTitle });
        else tocH3.push({ id: slug, text: cleanTitle });
      }
      root.appendChild(hEl);
      i += 1;
      continue;
    }

    if (line.trim().startsWith("|") && i + 1 < lines.length && /^\s*\|?[\s:-]+\|/.test(lines[i + 1])) {
      const parseRow = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const headersRow = parseRow(line);
      i += 2;
      const bodyRows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        bodyRows.push(parseRow(lines[i]));
        i += 1;
      }
      const thead = domEl("thead", {}, domEl("tr", {}, ...headersRow.map((h) => {
        const th = domEl("th", {});
        appendInlineMarkdown(th, h);
        return th;
      })));
      const tbody = domEl("tbody", {}, ...bodyRows.map((row) => domEl("tr", {}, ...row.map((cell) => {
        const td = domEl("td", {});
        appendInlineMarkdown(td, cell);
        return td;
      }))));
      root.appendChild(domEl("table", {}, thead, tbody));
      continue;
    }

    if (/^\s*[-*]\s+/.test(line) || /^\s*\d+\.\s+/.test(line)) {
      const isOrdered = /^\s*\d+\.\s+/.test(line);
      const listEl = domEl(isOrdered ? "ol" : "ul", {});
      while (i < lines.length && (isOrdered ? /^\s*\d+\.\s+/.test(lines[i]) : /^\s*[-*]\s+/.test(lines[i]))) {
        const rawItem = lines[i].replace(isOrdered ? /^\s*\d+\.\s+/ : /^\s*[-*]\s+/, "");
        const checkMatch = /^\[([ xX])\]\s+(.+)$/.exec(rawItem);
        if (checkMatch) {
          const cb = domEl("input", { type: "checkbox", disabled: "disabled" });
          if (checkMatch[1].toLowerCase() === "x") cb.checked = true;
          const span = domEl("span", {});
          appendInlineMarkdown(span, checkMatch[2]);
          listEl.appendChild(domEl("li", { class: "spec-check-item" }, cb, span));
        } else {
          const li = domEl("li", {});
          appendInlineMarkdown(li, rawItem);
          listEl.appendChild(li);
        }
        i += 1;
      }
      root.appendChild(listEl);
      continue;
    }

    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith("```") &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !(lines[i].trim().startsWith("|") && i + 1 < lines.length && /^\s*\|?[\s:-]+\|/.test(lines[i + 1]))
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    if (paraLines.length) {
      const p = domEl("p", {});
      appendInlineMarkdown(p, paraLines.join(" "));
      root.appendChild(p);
    } else {
      i += 1;
    }
  }
  return { root, toc: tocH2.length ? tocH2 : tocH3 };
}

function downloadMarkdownBlob(filename, text) {
  const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = domEl("a", { href: url, download: filename });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function renderSpecificationTab(el, sid, d) {
  const md = (d.speech && d.speech.spec_markdown) || "";
  if (!md.trim()) {
    el.replaceChildren(domEl("div", { class: "muted" }, "No 12-section Engineering Specification available for this session."));
    return;
  }
  const copyBtn = domEl("button", { type: "button", class: "ghost" }, "Copy");
  copyBtn.addEventListener("click", () => copyRawText(md, copyBtn));
  const dlBtn = domEl("button", { type: "button", class: "primary" }, "Download .md");
  dlBtn.addEventListener("click", () => downloadMarkdownBlob(`spec-${sid}-v${d.version || 1}.md`, md));

  const toolbar = domEl("div", { class: "spec-toolbar" },
    domEl("span", { class: "muted", style: "font-size:12px" }, "Engineering Specification (Markdown)"),
    domEl("div", { class: "spec-toolbar-actions" }, copyBtn, dlBtn),
  );

  const { root, toc } = renderMarkdownToDom(md);
  if (!toc.length) {
    el.replaceChildren(toolbar, root);
    return;
  }
  const tocList = domEl("ul", { class: "spec-toc-list" }, ...toc.map((item) => {
    const link = domEl("button", { type: "button", class: "spec-toc-link" }, item.text);
    link.addEventListener("click", () => {
      const target = document.getElementById(item.id);
      if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    return domEl("li", {}, link);
  }));
  const sidebar = domEl("aside", { class: "spec-toc", "aria-label": "On this page" },
    domEl("div", { class: "spec-toc-title" }, "On this page"),
    tocList,
  );
  const layout = domEl("div", { class: "spec-layout" }, root, sidebar);
  el.replaceChildren(toolbar, layout);
}

function renderSpecTab(sid, tab) {
  const d = state.specCache[sid];
  const el = $("tab-body");
  if (tab === "specification") {
    renderSpecificationTab(el, sid, d);
  } else if (tab === "master_spec") {
    const ms = d.master_spec || {};
    const nodes = [domEl("p", {}, ms.summary || "")];
    if (Array.isArray(ms.user_flows) && ms.user_flows.length) {
      nodes.push(domEl("h3", { style: "margin:12px 0 6px" }, "User flows"));
      nodes.push(domEl("ul", {}, ...ms.user_flows.map((uf) => domEl("li", {}, uf))));
    }
    (ms.features || []).forEach((f) => {
      nodes.push(domEl("div", { class: "card" },
        domEl("b", {}, `${f.id}: ${f.title}`),
        domEl("ul", {}, ...(f.acceptance || []).map((a) => domEl("li", {}, a))),
      ));
    });
    if (Array.isArray(ms.non_functional) && ms.non_functional.length) {
      nodes.push(domEl("h3", { style: "margin:12px 0 6px" }, "Non-functional requirements"));
      nodes.push(domEl("ul", {}, ...ms.non_functional.map((nf) => domEl("li", {}, nf))));
    }
    el.replaceChildren(...nodes);
  } else if (tab === "assumptions") {
    el.innerHTML = `<table><tbody>${(d.assumptions || []).map((a) =>
      `<tr><td><code>${escapeHtml(a.id)}</code></td><td>${escapeHtml(a.text)}</td>` +
      `<td>${escapeHtml(a.category)}</td><td>${a.overridable ? "overridable" : "flagged"}</td></tr>`).join("")}</tbody></table>`;
  } else if (tab === "sub_specs") {
    el.innerHTML = Object.entries(d.sub_specs || {}).map(([k, s]) =>
      `<div class="card"><b>${escapeHtml(k)}</b> <span class="muted">contract v${escapeHtml(String(s.contract_version))}</span>` +
      `<div class="muted">endpoints: ${(s.endpoints || []).map((e) => escapeHtml(e.op_id)).join(", ") || "none"}</div>` +
      `<div class="muted">pages: ${(s.pages || []).map((p) => escapeHtml(p.name)).join(", ") || "none"}</div></div>`).join("");
  } else if (tab === "contract") {
    const ops = [];
    const paths = (d.contract?.openapi?.paths) || {};
    for (const [path, item] of Object.entries(paths))
      for (const m of ["get", "post", "put", "patch", "delete"])
        if (item[m]) ops.push({ method: m.toUpperCase(), path, op: item[m].operationId });
    el.innerHTML = `<table><thead><tr><th>method</th><th>path</th><th>operationId</th></tr></thead><tbody>` +
      ops.map((o) => `<tr><td>${escapeHtml(o.method)}</td><td>${escapeHtml(o.path)}</td><td>${escapeHtml(o.op)}</td></tr>`).join("") +
      `</tbody></table>
      <div class="row"><a class="ghost" href="/ui/api/sessions/${encodeURIComponent(sid)}/openapi.yaml" target="_blank">openapi.yaml</a></div>`;
  } else if (tab === "bdd_tests") {
    renderBddTestsTab(el, d.speech);
  } else if (tab === "diagrams") {
    renderDiagramsTab(el, d.speech);
  } else if (tab === "build_pack") {
    renderBuildPackTab(el, d.speech);
  }
}

/* ---------- speech-to-spec (WP23, safe DOM only — zero innerHTML) ---------- */
const TRANSCRIPT_MIN_CHARS = 80;
const TRANSCRIPT_MAX_CHARS = 12000;
const PENALTY_HIGH = 15;
const PENALTY_MEDIUM = 8;
const PENALTY_MISSING = 4;
const YOU_DECIDE_ANSWER = "You decide (use the conservative default)";
// Pinned CDN exception to WP9 no-CDN rule; documented in docs/log.md and docs/STATUS.md.
const MERMAID_CDN_URL = "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js";
const BUILD_PACK_ORDER = ["antigravity", "cursor", "claude"];

const speechState = {
  inputMode: "idea",
  lastLint: null,
  lastTranscript: "",
  previewAnswers: {},
  mermaidPromise: null,
  diagramSeq: 0,
};

function domEl(tag, attrs, ...children) {
  const e = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      e.setAttribute(k, v === true ? "" : String(v));
    }
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    if (typeof child === "string" || typeof child === "number") {
      e.appendChild(document.createTextNode(String(child)));
    } else if (Array.isArray(child)) {
      child.forEach((c) => {
        if (c === null || c === undefined || c === false) return;
        e.appendChild(typeof c === "string" || typeof c === "number"
          ? document.createTextNode(String(c)) : c);
      });
    } else {
      e.appendChild(child);
    }
  }
  return e;
}

function copyRawText(text, btn) {
  const done = () => {
    if (!btn) return;
    btn.textContent = "Copied";
    setTimeout(() => { btn.textContent = "Copy"; }, 900);
  };
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopyText(text, done));
    return;
  }
  fallbackCopyText(text, done);
}

function fallbackCopyText(text, done) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand("copy"); } finally { document.body.removeChild(ta); }
  done();
}

function transcriptLengthStatus(text) {
  const length = String(text || "").trim().length;
  if (length === 0) {
    return { length, ok: false, cls: "warn", message: `0 / ${num(TRANSCRIPT_MAX_CHARS)} chars (min ${TRANSCRIPT_MIN_CHARS})` };
  }
  if (length < TRANSCRIPT_MIN_CHARS) {
    return {
      length, ok: false, cls: "bad",
      message: `${num(length)} / ${num(TRANSCRIPT_MAX_CHARS)} chars (${TRANSCRIPT_MIN_CHARS - length} more needed)`,
    };
  }
  if (length > TRANSCRIPT_MAX_CHARS) {
    return {
      length, ok: false, cls: "bad",
      message: `${num(length)} / ${num(TRANSCRIPT_MAX_CHARS)} chars (${num(length - TRANSCRIPT_MAX_CHARS)} over max)`,
    };
  }
  return { length, ok: true, cls: "ok", message: `${num(length)} / ${num(TRANSCRIPT_MAX_CHARS)} chars (ready)` };
}

const CUE_PATTERN = /\b(actually wait|scratch that|instead|wait|no login|must not|must|never|without|only|offline|local browser storage|local storage|no backend|private|anonymous|deadline|budget|free)\b/gi;
const CORRECTION_CUES = new Set(["actually wait", "scratch that", "instead", "wait"]);

function highlightTranscriptSegments(text) {
  const src = String(text || "");
  const segments = [];
  let constraints = 0;
  let corrections = 0;
  let lastIdx = 0;
  CUE_PATTERN.lastIndex = 0;
  let m;
  while ((m = CUE_PATTERN.exec(src)) !== null) {
    if (m.index > lastIdx) {
      segments.push({ text: src.slice(lastIdx, m.index), kind: "plain" });
    }
    const phrase = m[0];
    const kind = CORRECTION_CUES.has(phrase.toLowerCase()) ? "correction" : "constraint";
    if (kind === "correction") corrections += 1;
    else constraints += 1;
    segments.push({ text: phrase, kind });
    lastIdx = m.index + phrase.length;
  }
  if (lastIdx < src.length) {
    segments.push({ text: src.slice(lastIdx), kind: "plain" });
  }
  return { segments, constraints, corrections };
}

function isYouDecideAnswer(answer) {
  return typeof answer === "string" && answer.trim().toLowerCase() === YOU_DECIDE_ANSWER.toLowerCase();
}

function calculateReadinessClient(lint, answers) {
  const contradictions = (lint && lint.contradictions) || [];
  const missing = (lint && lint.missing_decisions) || [];
  const questions = (lint && lint.questions) || [];
  const ans = answers || {};

  const penaltyOf = (c) => (c.severity === "high" ? PENALTY_HIGH : PENALTY_MEDIUM);
  const unansweredFactor = (findingId) => {
    const tied = questions.filter((q) => (q.relates_to || []).includes(findingId));
    if (!tied.length) return 1.0;
    let total = 0.0;
    for (const q of tied) {
      const a = ans[q.id];
      if (isYouDecideAnswer(a)) total += 0.5;
      else if (a && String(a).trim()) total += 0.0;
      else total += 1.0;
    }
    return total / tied.length;
  };

  const baselinePenalty = contradictions.reduce((sum, c) => sum + penaltyOf(c), 0)
    + missing.length * PENALTY_MISSING;
  const currentPenalty = contradictions.reduce((sum, c) => sum + penaltyOf(c) * unansweredFactor(c.id), 0)
    + missing.reduce((sum, m) => sum + PENALTY_MISSING * unansweredFactor(m.id), 0);
  const clamped = Math.max(0, Math.min(100, 100 - currentPenalty));
  return {
    baseline: Math.max(0, 100 - baselinePenalty),
    current: Math.floor(clamped + 0.5),
  };
}

function lintErrorMessage(status, detail) {
  if (status === 401) {
    return typeof authHint === "function"
      ? authHint("lint")
      : "Unauthorized (401): save a valid Bearer token or BYOK key in the header and retry.";
  }
  if (status === 422) return detail ? `Invalid transcript (422): ${detail}` : "Invalid transcript (422): check length (80–12,000 characters).";
  if (status === 429) return "Rate limit reached (429): wait a moment and try again.";
  if (status === 502) return detail ? `Lint gateway error (502): ${detail}` : "Lint gateway error (502): upstream model failed.";
  if (status >= 400) return detail ? `Lint failed (${status}): ${detail}` : `Lint failed (${status}).`;
  return detail ? `Lint failed: ${detail}` : "Lint request failed — check network connection.";
}

function readinessGaugeSvg(current, baseline, w = 220, h = 135) {
  const score = Math.max(0, Math.min(100, Math.round(Number(current) || 0)));
  const base = Math.max(0, Math.min(100, Math.round(Number(baseline) || 0)));
  const svg = svgFrame(w, h);
  svg.setAttribute("aria-label", `Readiness score ${score} out of 100 (baseline ${base})`);
  const titleEl = svgEl("title", {});
  titleEl.textContent = `Readiness score ${score}/100 (baseline ${base}/100)`;
  svg.appendChild(titleEl);

  const cx = w / 2;
  const cy = h - 22;
  const r = 76;
  const arcLen = Math.PI * r;
  const arcD = `M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`;
  const color = score >= 80 ? "var(--accent2)" : score >= 50 ? "var(--warn)" : "var(--danger)";

  svg.appendChild(svgEl("path", {
    d: arcD, fill: "none", stroke: "var(--line-strong)",
    "stroke-width": 14, "stroke-linecap": "round",
  }));
  svg.appendChild(svgEl("path", {
    d: arcD, fill: "none", stroke: color,
    "stroke-width": 14, "stroke-linecap": "round",
    "stroke-dasharray": `${(arcLen * score) / 100} ${arcLen}`,
  }));

  // Baseline tick mark
  const bAngle = Math.PI - (base / 100) * Math.PI;
  const tx1 = cx + (r - 11) * Math.cos(bAngle);
  const ty1 = cy - (r - 11) * Math.sin(bAngle);
  const tx2 = cx + (r + 11) * Math.cos(bAngle);
  const ty2 = cy - (r + 11) * Math.sin(bAngle);
  svg.appendChild(svgEl("line", {
    x1: tx1.toFixed(1), y1: ty1.toFixed(1), x2: tx2.toFixed(1), y2: ty2.toFixed(1),
    stroke: "var(--text)", "stroke-width": 2,
  }));

  const valText = svgEl("text", {
    x: cx, y: cy - 18, "text-anchor": "middle",
    fill: "var(--text)", "font-size": 32, "font-weight": 800,
  });
  valText.textContent = String(score);
  svg.appendChild(valText);

  const subText = svgEl("text", {
    x: cx, y: cy + 2, "text-anchor": "middle",
    fill: "var(--muted)", "font-size": 11,
  });
  subText.textContent = `/ 100 · baseline ${base}`;
  svg.appendChild(subText);

  const loText = svgEl("text", { x: cx - r, y: cy + 16, "text-anchor": "middle", fill: "var(--muted)", "font-size": 10 });
  loText.textContent = "0";
  svg.appendChild(loText);
  const hiText = svgEl("text", { x: cx + r, y: cy + 16, "text-anchor": "middle", fill: "var(--muted)", "font-size": 10 });
  hiText.textContent = "100";
  svg.appendChild(hiText);
  return svg;
}

function setInputMode(mode) {
  speechState.inputMode = mode === "transcript" ? "transcript" : "idea";
  const isTr = speechState.inputMode === "transcript";
  const ideaBtn = $("mode-idea-btn");
  const trBtn = $("mode-transcript-btn");
  const ideaPanel = $("newspec-idea-panel");
  const trPanel = $("newspec-transcript-panel");
  if (ideaBtn) { ideaBtn.classList.toggle("active", !isTr); ideaBtn.setAttribute("aria-selected", String(!isTr)); }
  if (trBtn) { trBtn.classList.toggle("active", isTr); trBtn.setAttribute("aria-selected", String(isTr)); }
  if (ideaPanel) ideaPanel.classList.toggle("hidden", isTr);
  if (trPanel) trPanel.classList.toggle("hidden", !isTr);
}

function updateTranscriptPreview() {
  const ta = $("transcript-input");
  const countEl = $("transcript-char-count");
  const cueEl = $("transcript-cue-summary");
  const hlEl = $("transcript-highlights");
  if (!ta || !countEl) return;
  const status = transcriptLengthStatus(ta.value);
  countEl.textContent = status.message;
  countEl.className = "char-count " + status.cls;
  ta.setAttribute("aria-invalid", status.length > 0 && !status.ok ? "true" : "false");

  if (!cueEl || !hlEl) return;
  if (!ta.value.trim()) {
    cueEl.textContent = "No cues detected yet.";
    hlEl.classList.add("hidden");
    hlEl.replaceChildren();
    return;
  }
  const { segments, constraints, corrections } = highlightTranscriptSegments(ta.value);
  cueEl.textContent = `${constraints} constraint cue${constraints === 1 ? "" : "s"} · ${corrections} self-correction cue${corrections === 1 ? "" : "s"}`;
  if (constraints === 0 && corrections === 0) {
    hlEl.classList.add("hidden");
    hlEl.replaceChildren();
    return;
  }
  const frag = document.createDocumentFragment();
  const limit = 2500;
  let emitted = 0;
  for (const seg of segments) {
    if (emitted >= limit) break;
    const chunk = seg.text.slice(0, limit - emitted);
    emitted += chunk.length;
    if (seg.kind === "constraint") {
      frag.appendChild(domEl("mark", { class: "hl-constraint" }, chunk));
    } else if (seg.kind === "correction") {
      frag.appendChild(domEl("mark", { class: "hl-correction" }, chunk));
    } else {
      frag.appendChild(document.createTextNode(chunk));
    }
  }
  if (ta.value.length > limit) {
    frag.appendChild(domEl("span", { class: "muted" }, " … (highlight preview truncated)"));
  }
  hlEl.replaceChildren(frag);
  hlEl.classList.remove("hidden");
}

function showLintError(msg) {
  const el = $("lint-error");
  if (el) {
    el.textContent = msg;
    el.classList.remove("hidden");
  }
  showError(msg);
}

function clearLintError() {
  const el = $("lint-error");
  if (el) {
    el.textContent = "";
    el.classList.add("hidden");
  }
}

function isFindingAddressed(findingId, questions, answers) {
  const tied = (questions || []).filter((q) => (q.relates_to || []).includes(findingId));
  if (!tied.length) return "open";
  const allAnswered = tied.every((q) => answers[q.id] && String(answers[q.id]).trim());
  if (!allAnswered) return "open";
  return tied.some((q) => isYouDecideAnswer(answers[q.id])) ? "delegated" : "resolved";
}

function renderLintResults() {
  const container = $("transcript-lint-results");
  const lint = speechState.lastLint;
  if (!container || !lint) return;
  container.classList.remove("hidden");

  const score = calculateReadinessClient(lint, speechState.previewAnswers);
  const top = domEl("div", { class: "lint-top" });

  const gaugeWrap = domEl("div", { class: "gauge-wrap" },
    readinessGaugeSvg(score.current, score.baseline),
    domEl("div", { class: "gauge-caption" },
      score.current === score.baseline
        ? "Spec readiness (before answers)"
        : `Readiness moved ${score.baseline} → ${score.current}`),
  );
  top.appendChild(gaugeWrap);

  const summaryBox = domEl("div", {},
    domEl("h3", { style: "margin-top:0" }, "Lint summary"),
    domEl("p", { style: "margin:4px 0 8px" }, lint.summary || "No summary returned."),
  );
  const constraints = (lint.analysis && lint.analysis.constraints) || [];
  const requirements = (lint.analysis && lint.analysis.requirements) || [];
  if (constraints.length) {
    summaryBox.appendChild(domEl("div", { class: "muted", style: "font-size:12px" }, "Constraints"));
    summaryBox.appendChild(domEl("div", { class: "pill-list" },
      constraints.map((c) => domEl("span", { class: "pill" }, c))));
  }
  if (requirements.length) {
    summaryBox.appendChild(domEl("div", { class: "muted", style: "font-size:12px;margin-top:8px" }, "Requirements"));
    summaryBox.appendChild(domEl("div", { class: "pill-list" },
      requirements.map((r) => domEl("span", { class: "pill req" }, r))));
  }
  top.appendChild(summaryBox);

  const nodes = [top];

  // Conflict map & verbatim quote callouts
  const contradictions = lint.contradictions || [];
  const selfCorrections = lint.self_corrections || [];
  const missing = lint.missing_decisions || [];
  const questions = lint.questions || [];

  const conflictSection = domEl("div", { id: "transcript-conflict-map" });
  conflictSection.appendChild(domEl("h3", {}, "Conflict map & verbatim quotes"));
  if (!contradictions.length && !selfCorrections.length && !missing.length) {
    conflictSection.appendChild(domEl("div", { class: "muted" }, "No contradictions, self-corrections, or missing decisions flagged."));
  } else {
    const grid = domEl("div", { class: "conflict-grid" });
    contradictions.forEach((c) => {
      const st = isFindingAddressed(c.id, questions, speechState.previewAnswers);
      const badgeCls = st === "resolved" ? "pill resolved" : (c.severity === "high" ? "pill sev-high" : "pill sev-medium");
      const badgeLabel = st === "resolved" ? `${c.severity} · resolved` : (st === "delegated" ? `${c.severity} · delegated` : c.severity);
      grid.appendChild(domEl("div", { class: `finding-card sev-${c.severity === "high" ? "high" : "medium"}` },
        domEl("div", { class: "finding-head" },
          domEl("strong", {}, `Contradiction (${c.id})`),
          domEl("span", { class: badgeCls }, badgeLabel),
        ),
        domEl("blockquote", { class: "quote-callout conflict" }, `“${c.quote_a}”`),
        domEl("div", { class: "muted", style: "font-size:11px;text-align:center" }, "conflicts with"),
        domEl("blockquote", { class: "quote-callout conflict" }, `“${c.quote_b}”`),
        domEl("div", { class: "muted", style: "font-size:12px;margin-top:6px" }, c.why),
      ));
    });
    selfCorrections.forEach((sc) => {
      grid.appendChild(domEl("div", { class: "finding-card kind-correction" },
        domEl("div", { class: "finding-head" },
          domEl("strong", {}, `Self-correction (${sc.id})`),
          domEl("span", { class: "pill req" }, "superseded"),
        ),
        domEl("blockquote", { class: "quote-callout superseded" }, `“${sc.earlier_quote}”`),
        domEl("blockquote", { class: "quote-callout final" }, `“${sc.final_quote}”`),
        domEl("div", { class: "muted", style: "font-size:12px;margin-top:6px" }, sc.resolution),
      ));
    });
    missing.forEach((md) => {
      const st = isFindingAddressed(md.id, questions, speechState.previewAnswers);
      grid.appendChild(domEl("div", { class: "finding-card kind-missing" },
        domEl("div", { class: "finding-head" },
          domEl("strong", {}, md.topic),
          domEl("span", { class: st === "resolved" ? "pill resolved" : "pill" }, st === "resolved" ? "resolved" : (st === "delegated" ? "delegated" : `missing · ${md.id}`)),
        ),
        domEl("div", { class: "muted", style: "font-size:12px" }, md.why_it_matters),
      ));
    });
    conflictSection.appendChild(grid);
  }
  nodes.push(conflictSection);

  // Interactive lint question preview (moves readiness gauge live)
  if (questions.length) {
    const qSec = domEl("div");
    qSec.appendChild(domEl("h3", {}, "Preview clarifying questions (updates readiness gauge)"));
    qSec.appendChild(domEl("p", { class: "muted", style: "margin:0 0 6px;font-size:12px" },
      "Preview how resolving these items changes your score. Click “Create session” below to run the pipeline; authoritative session questions will appear beneath."));
    questions.forEach((q) => {
      const card = domEl("div", { class: "lint-question-card" },
        domEl("div", {},
          domEl("strong", {}, `${q.id}: `),
          q.question,
          " ",
          domEl("span", { class: "tag" }, (q.relates_to || []).join(", ")),
        ),
      );
      const optsRow = domEl("div", { class: "lint-q-options" });
      const choices = [...(q.options || []), YOU_DECIDE_ANSWER];
      choices.forEach((opt) => {
        const selected = speechState.previewAnswers[q.id] === opt;
        const btn = domEl("button", {
          type: "button",
          class: selected ? "ghost selected" : "ghost",
        }, opt === YOU_DECIDE_ANSWER ? "You decide" : opt);
        btn.addEventListener("click", () => {
          if (speechState.previewAnswers[q.id] === opt) delete speechState.previewAnswers[q.id];
          else speechState.previewAnswers[q.id] = opt;
          renderLintResults();
        });
        optsRow.appendChild(btn);
      });
      card.appendChild(optsRow);
      qSec.appendChild(card);
    });
    nodes.push(qSec);
  }

  container.replaceChildren(...nodes);
}

async function lintTranscriptAction() {
  const ta = $("transcript-input");
  const btn = $("lint-transcript");
  if (!ta || !btn) return;
  clearLintError();
  const transcript = ta.value.trim();
  const st = transcriptLengthStatus(transcript);
  if (!st.ok) {
    showLintError(`Transcript must be between ${TRANSCRIPT_MIN_CHARS} and ${num(TRANSCRIPT_MAX_CHARS)} characters (got ${num(st.length)}).`);
    return;
  }
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Linting…";
  $("spec-progress").textContent = "linting transcript…";
  try {
    const resp = await fetch("/speech/lint", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers() },
      body: JSON.stringify({ transcript }),
    });
    let payload = null;
    try { payload = await resp.json(); } catch { payload = null; }
    if (!resp.ok) {
      const detail = payload && (payload.detail || payload.message || payload.error);
      const msg = lintErrorMessage(resp.status, typeof detail === "string" ? detail : "");
      showLintError(msg);
      $("spec-progress").textContent = msg;
      return;
    }
    speechState.lastLint = payload.lint || {};
    speechState.lastTranscript = transcript;
    speechState.previewAnswers = {};
    renderLintResults();
    const base = payload.readiness ? payload.readiness.baseline : 0;
    $("spec-progress").textContent = `lint complete — baseline readiness ${base}/100`;
  } catch (e) {
    const msg = lintErrorMessage(0, e && e.message ? e.message : "");
    showLintError(msg);
    $("spec-progress").textContent = msg;
  } finally {
    btn.disabled = false;
    btn.textContent = origText;
  }
}

function newTranscriptSpec() {
  const ta = $("transcript-input");
  if (!ta) return;
  clearLintError();
  const readyBox = $("spec-ready-actions");
  if (readyBox) readyBox.classList.add("hidden");
  const transcript = ta.value.trim();
  const st = transcriptLengthStatus(transcript);
  if (!st.ok) {
    showLintError(`Transcript must be between ${TRANSCRIPT_MIN_CHARS} and ${num(TRANSCRIPT_MAX_CHARS)} characters (got ${num(st.length)}).`);
    return;
  }
  const btn = $("create-transcript-spec");
  if (btn) btn.disabled = true;
  const idemEl = $("transcript-idem-input");
  const idem = (idemEl && idemEl.value.trim()) || "ui-tr-" + Date.now();
  setNewSpecStep(1);
  $("spec-progress").textContent = "Starting up…";
  fetch("/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idem, ...headers() },
    body: JSON.stringify({ idea: transcript, input_type: "transcript", single_round_questions: true }),
  }).then(async (r) => {
    const body = await r.json().catch(() => ({}));
    if (!r.ok) {
      throw new Error(body.detail || `HTTP ${r.status}`);
    }
    return body;
  }).then((s) => {
    $("spec-progress").textContent = "Reading your idea and checking for missing details…";
    listenEvents(s.id);
  }).catch((e) => showLintError("Create transcript session failed: " + e.message))
    .finally(() => { if (btn) btn.disabled = false; });
}

function renderBddTestsTab(el, speech) {
  const tests = (speech && speech.test_cases) || [];
  const conflicts = (speech && speech.answer_conflicts) || [];
  const nodes = [];
  if (speech && typeof speech.readiness_baseline === "number") {
    nodes.push(domEl("div", { class: "muted", style: "margin-bottom:8px" },
      "Readiness baseline: ", domEl("strong", {}, `${speech.readiness_baseline} / 100`)));
  }
  if (conflicts.length) {
    const cBox = domEl("div", { class: "banner", style: "margin-bottom:10px" },
      domEl("strong", {}, "Answer conflicts detected: "),
    );
    conflicts.forEach((ac) => {
      cBox.appendChild(domEl("div", { style: "margin-top:4px;font-size:12px" },
        `${(ac.question_ids || []).join(", ")}: ${ac.description}` +
        (ac.suggested_fix ? ` (Suggested fix: ${ac.suggested_fix})` : "")));
    });
    nodes.push(cBox);
  }
  if (!tests.length) {
    nodes.push(domEl("div", { class: "muted" }, "No BDD test cases generated for this session."));
    el.replaceChildren(...nodes);
    return;
  }
  const grid = domEl("div", { class: "bdd-grid" });
  tests.forEach((tc) => {
    grid.appendChild(domEl("div", { class: "bdd-card" },
      domEl("div", { class: "finding-head" },
        domEl("strong", {}, `${tc.id}: ${tc.title}`),
        domEl("span", { class: "tag" }, tc.related_checklist_item || ""),
      ),
      domEl("dl", {},
        domEl("dt", {}, "Given"), domEl("dd", {}, tc.given || ""),
        domEl("dt", {}, "When"), domEl("dd", {}, tc.when || ""),
        domEl("dt", {}, "Then"), domEl("dd", {}, tc.then || ""),
      ),
    ));
  });
  nodes.push(grid);
  el.replaceChildren(...nodes);
}

function mermaidFallbackPre(source, reason) {
  const pre = domEl("pre", { class: "snippet" }, domEl("code", {}, source || ""));
  if (!reason) return pre;
  return domEl("div", {},
    domEl("div", { class: "muted", style: "font-size:12px;margin-bottom:6px" }, reason),
    pre,
  );
}

function sanitizeMermaidSvg(svgText) {
  if (typeof DOMParser !== "function" || !svgText) return null;
  const doc = new DOMParser().parseFromString(String(svgText), "image/svg+xml");
  if (doc.querySelector("parsererror")) return null;
  const svg = doc.documentElement;
  if (!svg || svg.tagName.toLowerCase() !== "svg") return null;
  svg.querySelectorAll("script, foreignObject, iframe, object, embed").forEach((bad) => bad.remove());
  const textAttrs = new Set(["text-anchor", "dominant-baseline", "fill", "font-size", "font-family", "font-weight", "x", "y", "dx", "dy", "transform"]);
  svg.querySelectorAll("*").forEach((node) => {
    const tag = node.tagName.toLowerCase();
    [...node.attributes].forEach((attr) => {
      const name = attr.name.toLowerCase();
      const val = attr.value.trim().toLowerCase();
      if (name.startsWith("on") || (name === "href" && val.startsWith("javascript:")) || (name === "xlink:href" && val.startsWith("javascript:"))) {
        node.removeAttribute(attr.name);
      }
      if ((tag === "text" || tag === "tspan") && textAttrs.has(name)) {
        // Explicitly preserve native SVG text attributes and fill/baseline
        node.setAttribute(attr.name, attr.value);
      }
    });
  });
  return document.importNode(svg, true);
}

function loadMermaid() {
  if (window.mermaid && typeof window.mermaid.render === "function") {
    return Promise.resolve(window.mermaid);
  }
  if (speechState.mermaidPromise) return speechState.mermaidPromise;
  speechState.mermaidPromise = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = MERMAID_CDN_URL;
    script.async = true;
    script.crossOrigin = "anonymous";
    script.onload = () => {
      if (window.mermaid && typeof window.mermaid.render === "function") resolve(window.mermaid);
      else reject(new Error("mermaid global unavailable"));
    };
    script.onerror = () => {
      speechState.mermaidPromise = null;
      reject(new Error("mermaid script failed to load"));
    };
    document.head.appendChild(script);
  });
  return speechState.mermaidPromise;
}

function renderOneDiagram(title, source) {
  const isLight = document.documentElement.dataset.theme === "light";
  const copyBtn = domEl("button", { type: "button", class: "ghost copy-icon-btn" }, "Copy source");
  copyBtn.addEventListener("click", () => copyRawText(source, copyBtn));

  const srcWrap = domEl("div", { class: "diagram-source-wrap hidden" },
    domEl("pre", { class: "snippet code-panel" }, domEl("code", {}, source || "")),
  );
  const toggleBtn = domEl("button", { type: "button", class: "ghost" }, "Show source");
  toggleBtn.addEventListener("click", () => {
    const hidden = srcWrap.classList.toggle("hidden");
    toggleBtn.textContent = hidden ? "Show source" : "Hide source";
  });

  // Toolbar sits OUTSIDE horizontally scrollable canvas so Copy never clips
  const toolbar = domEl("div", { class: "diagram-toolbar" },
    domEl("strong", { style: "font-size:13px;color:var(--text-strong)" }, title),
    domEl("div", { class: "diagram-toolbar-actions" }, toggleBtn, copyBtn),
  );
  const canvas = domEl("div", { class: "diagram-canvas" }, mermaidFallbackPre(source, "Rendering diagram…"));
  const card = domEl("div", { class: "diagram-card" }, toolbar, canvas, srcWrap);
  if (!source || !source.trim()) {
    canvas.replaceChildren(domEl("div", { class: "muted" }, "No diagram source available."));
    return card;
  }
  loadMermaid().then(async (mermaid) => {
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      htmlLabels: false,
      flowchart: { htmlLabels: false, useMaxWidth: true },
      er: { useMaxWidth: true, entityPadding: 18, minEntityWidth: 160, minEntityHeight: 75, fontSize: 13 },
      theme: "base",
      themeVariables: isLight ? {
        background: "transparent",
        primaryColor: "#eef2ff",
        primaryBorderColor: "#5b6ad0",
        primaryTextColor: "#0f172a",
        lineColor: "#64748b",
        secondaryColor: "#ecfdf5",
        tertiaryColor: "#f8fafc",
        edgeLabelBackground: "#ffffff",
        nodeTextColor: "#0f172a",
        textColor: "#0f172a",
        attributeBackgroundColorOdd: "#f8fafc",
        attributeBackgroundColorEven: "#eef2ff",
      } : {
        background: "transparent",
        primaryColor: "#1e293b",
        primaryBorderColor: "#818cf8",
        primaryTextColor: "#f8fafc",
        lineColor: "#94a3b8",
        secondaryColor: "#134e4a",
        tertiaryColor: "#0f172a",
        edgeLabelBackground: "#111827",
        nodeTextColor: "#f8fafc",
        textColor: "#f8fafc",
        attributeBackgroundColorOdd: "#0f172a",
        attributeBackgroundColorEven: "#1e293b",
      },
    });
    speechState.diagramSeq += 1;
    const renderId = `optispec-mermaid-${speechState.diagramSeq}`;
    const result = await mermaid.render(renderId, source);
    const svgNode = sanitizeMermaidSvg(result && result.svg);
    if (!svgNode) {
      canvas.replaceChildren(mermaidFallbackPre(source, "Diagram output rejected — showing raw Mermaid source."));
      return;
    }
    canvas.replaceChildren(svgNode);
  }).catch(() => {
    canvas.replaceChildren(mermaidFallbackPre(source, "Diagram preview unavailable (syntax or CDN load failure) — showing raw Mermaid source."));
  });
  return card;
}

function renderDiagramsTab(el, speech) {
  const diagrams = speech && speech.diagrams;
  if (!diagrams || (!diagrams.flowchart && !diagrams.er_diagram)) {
    el.replaceChildren(domEl("div", { class: "muted" }, "No diagrams generated for this session."));
    return;
  }
  const nodes = [];
  if (diagrams.flowchart) nodes.push(renderOneDiagram("Flowchart", diagrams.flowchart));
  if (diagrams.er_diagram) nodes.push(renderOneDiagram("Entity relationship diagram", diagrams.er_diagram));
  el.replaceChildren(...nodes);
}

function renderBuildPackTab(el, speech) {
  const pack = (speech && speech.build_pack) || {};
  const agents = BUILD_PACK_ORDER.filter((a) => typeof pack[a] === "string" && pack[a].length > 0);
  Object.keys(pack).forEach((k) => {
    if (!agents.includes(k) && typeof pack[k] === "string" && pack[k].length > 0) agents.push(k);
  });
  if (!agents.length) {
    el.replaceChildren(domEl("div", { class: "muted" }, "No build-pack prompts available for this session."));
    return;
  }
  let activeAgent = agents[0];
  const pre = domEl("pre", { class: "snippet buildpack-pre", id: "buildpack-code" }, pack[activeAgent]);
  const copyBtn = domEl("button", { type: "button", class: "primary", "data-buildpack-copy": "true" }, "Copy");
  copyBtn.addEventListener("click", () => copyRawText(pack[activeAgent] || "", copyBtn));

  const tabBar = domEl("div", { class: "buildpack-tabs" });
  agents.forEach((agent) => {
    const btn = domEl("button", {
      type: "button",
      class: agent === activeAgent ? "ghost spec-tab-btn active" : "ghost spec-tab-btn",
      "data-buildpack-agent": agent,
    }, agent);
    btn.addEventListener("click", () => {
      activeAgent = agent;
      pre.textContent = pack[agent] || "";
      copyBtn.textContent = "Copy";
      tabBar.querySelectorAll("[data-buildpack-agent]").forEach((b) =>
        b.classList.toggle("active", b === btn));
    });
    tabBar.appendChild(btn);
  });
  tabBar.appendChild(copyBtn);
  el.replaceChildren(tabBar, pre);
}

/* ---------- new spec ---------- */
let sse = null;

function setNewSpecStep(stepNum) {
  const stepper = $("newspec-stepper");
  if (!stepper) return;
  stepper.querySelectorAll(".step-item").forEach((el) => {
    const n = Number(el.dataset.step || 1);
    const isDone = n < stepNum;
    el.classList.toggle("active", n === stepNum);
    el.classList.toggle("done", isDone);
    const numEl = el.querySelector(".step-num");
    if (numEl) numEl.textContent = isDone ? "✓" : String(n);
  });
}

function friendlyPipelineLabel(evType, payload) {
  if (evType === "session_created") return "Starting up…";
  if (evType === "lint_completed") return "Checking for missing details…";
  if (evType === "answers_received") return "Got your answers — writing your specification…";
  if (evType === "version_created") return "Your specification is ready!";
  if (evType === "state_changed" && payload) {
    const to = payload.to;
    if (to === "queued") return "Starting up…";
    if (to === "analyzing") return "Reading your idea and checking for missing details…";
    if (to === "awaiting_user") return "Quick questions ready — answer below or skip with smart defaults.";
    if (to === "drafting") return "Writing your specification…";
    if (to === "validating") return "Drawing diagrams and checking consistency…";
    if (to === "revising") return "Updating your specification…";
    if (to === "ready") return "Your specification is ready!";
    if (to === "failed") return "Something went wrong while generating. Check Specs for details.";
  }
  return "Working on your specification…";
}

function parseQuestionOptions(rawText) {
  const text = String(rawText || "");
  const m = /^(.*?)\s+Options:\s+(.+)$/.exec(text);
  if (!m) return { prompt: text, options: [] };
  const opts = m[2].split("|").map((s) => s.trim()).filter(Boolean);
  return { prompt: m[1].trim(), options: opts };
}

function newSpec() {
  const idea = $("idea-input").value.trim();
  if (!idea) { showError("Describe what you want to build first."); return; }
  const btn = $("create-spec");
  if (btn && btn.disabled) return;
  if (btn) btn.disabled = true;
  const readyBox = $("spec-ready-actions");
  if (readyBox) readyBox.classList.add("hidden");
  const qBox = $("questions-box");
  if (qBox) qBox.classList.add("hidden");
  setNewSpecStep(1);
  $("spec-progress").textContent = "Starting up…";
  const idem = $("idem-input").value.trim() || "ui-" + Date.now();
  const inputType = idea.length >= TRANSCRIPT_MIN_CHARS ? "transcript" : "idea";
  fetch("/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idem, ...headers() },
    body: JSON.stringify({ idea, input_type: inputType, single_round_questions: true }),
  }).then(async (r) => {
    const body = await r.json().catch(() => ({}));
    if (!r.ok) {
      throw new Error(r.status === 401 ? authHint("session") : (body.detail || `HTTP ${r.status}`));
    }
    return body;
  }).then((s) => {
    clearError();
    $("spec-progress").textContent = "Reading your idea and checking for missing details…";
    listenEvents(s.id);
  }).catch((e) => {
    showError("Could not start specification: " + e.message);
    $("spec-progress").textContent = "Ready when you are.";
  }).finally(() => {
    if (btn) btn.disabled = false;
  });
}

async function submitQuickAnswers(sid, answers, { useDefaults = false, skipRemaining = false } = {}) {
  const box = $("questions-box");
  const errEl = box ? box.querySelector(".q-submit-error") : null;
  if (errEl) errEl.classList.add("hidden");
  const btns = box ? [...box.querySelectorAll("button.q-action-btn")] : [];
  btns.forEach((b) => { b.disabled = true; });
  try {
    const resp = await fetch(`/sessions/${encodeURIComponent(sid)}/answers`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers() },
      body: JSON.stringify({ answers, use_defaults: useDefaults, skip_remaining: skipRemaining }),
    });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const msg = resp.status === 401
        ? authHint("session")
        : (typeof body.detail === "string" ? body.detail : `Could not submit answers (HTTP ${resp.status}).`);
      if (errEl) {
        errEl.textContent = msg;
        errEl.classList.remove("hidden");
      } else {
        showError(msg);
      }
      return;
    }
    if (box) box.classList.add("hidden");
    setNewSpecStep(3);
    $("spec-progress").textContent = "Writing your specification…";
    listenEvents(sid);
  } catch (e) {
    const msg = "Could not reach the server to submit your answers: " + (e && e.message ? e.message : "network error");
    if (errEl) {
      errEl.textContent = msg;
      errEl.classList.remove("hidden");
    } else {
      showError(msg);
    }
  } finally {
    btns.forEach((b) => { b.disabled = false; });
  }
}

async function loadBlockingQuestions(sid) {
  try {
    const r = await fetch(`/sessions/${encodeURIComponent(sid)}/questions`, { headers: headers() });
    if (!r.ok) return;
    const q = await r.json();
    const qs = q.questions || [];
    if (!qs.length) return;
    const box = $("questions-box");
    if (!box) return;
    setNewSpecStep(2);
    box.classList.remove("hidden");
    const wrap = domEl("div", { style: "margin-top:14px" });
    wrap.appendChild(domEl("h3", { style: "margin-bottom:4px" }, "Quick questions"));
    wrap.appendChild(domEl("p", { class: "muted", style: "margin-top:0;font-size:13px" },
      "Pick an option or type a short answer — or skip and let OptiSpec choose conservative defaults."));

    qs.forEach((qq) => {
      const { prompt, options } = parseQuestionOptions(qq.text);
      const card = domEl("div", { class: "q-card" });
      card.appendChild(domEl("div", { class: "q-card-title" }, prompt));
      const inp = domEl("input", { "data-q": qq.id, placeholder: "Optional short answer…" });

      const chipsRow = domEl("div", { class: "q-chips" });
      options.forEach((opt) => {
        const chip = domEl("button", { type: "button", class: "ghost q-chip" }, opt);
        chip.addEventListener("click", () => {
          inp.value = opt;
          chipsRow.querySelectorAll(".q-chip").forEach((c) => c.classList.toggle("selected", c === chip));
        });
        chipsRow.appendChild(chip);
      });
      const defaultChip = domEl("button", { type: "button", class: "ghost q-chip", "data-you-decide": qq.id },
        "Not sure — pick the best default");
      defaultChip.addEventListener("click", () => {
        inp.value = YOU_DECIDE_ANSWER;
        chipsRow.querySelectorAll(".q-chip").forEach((c) => c.classList.toggle("selected", c === defaultChip));
      });
      chipsRow.appendChild(defaultChip);
      card.appendChild(chipsRow);
      card.appendChild(inp);
      wrap.appendChild(card);
    });

    const errBanner = domEl("div", { class: "banner error hidden q-submit-error", role: "alert" });
    wrap.appendChild(errBanner);

    const sendBtn = domEl("button", { type: "button", class: "primary q-action-btn", id: "send-answers" }, "Generate my spec");
    sendBtn.onclick = () => {
      const answers = [...box.querySelectorAll("[data-q]")]
        .map((inp) => ({ id: inp.dataset.q, answer: inp.value.trim() }))
        .filter((a) => a.answer);
      submitQuickAnswers(sid, answers, { skipRemaining: true });
    };
    const skipBtn = domEl("button", { type: "button", class: "ghost q-action-btn", id: "skip-answers" }, "Skip & use smart defaults");
    skipBtn.onclick = () => submitQuickAnswers(sid, [], { useDefaults: true, skipRemaining: true });

    wrap.appendChild(domEl("div", { class: "row", style: "margin-top:12px" }, sendBtn, skipBtn));
    box.replaceChildren(wrap);
  } catch (_) { /* ignore transient poll errors */ }
}

function listenEvents(sid) {
  if (sse) { sse.close(); sse = null; }
  if (window.__sseAbort) { window.__sseAbort.abort(); window.__sseAbort = null; }
  const lastSeqKey = "qo_last_seq_" + sid;
  if (sessionStorage.getItem(lastSeqKey) === null) {
    sessionStorage.setItem(lastSeqKey, "0");
  }
  const handleEvent = (evId, rawData) => {
    if (evId) sessionStorage.setItem(lastSeqKey, evId);
    const data = JSON.parse(rawData);
    $("spec-progress").textContent = friendlyPipelineLabel(data.type, data.payload);
    if (data.type === "state_changed" && data.payload && data.payload.to === "awaiting_user") {
      setNewSpecStep(2);
      loadBlockingQuestions(sid);
    }
    if (data.type === "state_changed" && data.payload && (data.payload.to === "drafting" || data.payload.to === "validating")) {
      setNewSpecStep(3);
    }
    if (data.type === "error" || (data.type === "state_changed" && data.payload && data.payload.to === "failed")) {
      $("spec-progress").textContent = "Something went wrong while generating. Check Specs for details.";
      if (sse) sse.close();
      if (window.__sseAbort) window.__sseAbort.abort();
      refreshSpecs();
    }
    if (data.type === "version_created") {
      setNewSpecStep(3);
      $("spec-progress").textContent = "Your specification is ready!";
      if (sse) sse.close();
      if (window.__sseAbort) window.__sseAbort.abort();
      const readyBox = $("spec-ready-actions");
      if (readyBox) {
        const viewBtn = domEl("button", { type: "button", class: "primary" }, "View specification →");
        viewBtn.addEventListener("click", () => {
          showPage("specs");
          location.hash = "specs";
          viewSpec(sid);
        });
        readyBox.replaceChildren(viewBtn);
        readyBox.classList.remove("hidden");
      }
      refreshSpecs();
      showPage("specs");
      location.hash = "specs";
      viewSpec(sid);
    }
  };
  if (sessionStorage.getItem("qo_byok_key")) {
    const ctrl = new AbortController();
    window.__sseAbort = ctrl;
    const hdrs = { ...headers() };
    const lastId = sessionStorage.getItem(lastSeqKey);
    if (lastId && lastId !== "0") hdrs["Last-Event-ID"] = lastId;
    $("spec-progress").textContent = "Reading your idea and checking for missing details…";
    fetch("/sessions/" + encodeURIComponent(sid) + "/events", { headers: hdrs, signal: ctrl.signal })
      .then(async (resp) => {
        if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
        const reader = resp.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const frames = buf.split("\n\n");
          buf = frames.pop() || "";
          for (const frame of frames) {
            let evId = "";
            const dataLines = [];
            for (const line of frame.split("\n")) {
              if (line.startsWith("id:")) evId = line.slice(3).trim();
              else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
            }
            if (dataLines.length) handleEvent(evId, dataLines.join("\n"));
          }
        }
      })
      .catch((e) => {
        if (e && e.name !== "AbortError") $("spec-progress").textContent = "stream closed: " + e.message;
      });
    loadBlockingQuestions(sid);
    return;
  }
  sse = new EventSource("/sessions/" + encodeURIComponent(sid) + "/events", {
    withCredentials: false,
  });
  sse.onopen = () => { $("spec-progress").textContent = "streaming events…"; };
  sse.onmessage = (ev) => handleEvent(ev.lastEventId, ev.data);
  sse.onerror = () => {
    // Last-Event-ID reconnect: EventSource replays from last id automatically
    $("spec-progress").textContent = "reconnecting…";
  };
  loadBlockingQuestions(sid);
}

/* ---------- connect ---------- */
function renderConnect() {
  const host = location.origin;
  const mcp = host + "/mcp";
  $("openai-url").textContent = host + "/v1";
  $("anthropic-url").textContent = host;
  $("mcp-url").textContent = mcp;
  $("empty-snippet").textContent =
    `curl ${host}/v1/chat/completions -H "Content-Type: application/json" ` +
    `-H "x-optimizer-mode: ${state.mode}" ` +
    `-d '{"model":"groq/openai/gpt-oss-20b","messages":[{"role":"user","content":"hi"}]}'`;
  const s = JSON.stringify({
    mcpServers: { optispec: { url: mcp } },
  }, null, 2);
  const ccCmd = `claude mcp add optispec --transport http ${mcp}`;
  const opencodeJson = `{ "mcp": { "optispec": { "url": "${mcp}" } } }`;
  $("snip-claude").textContent = "claude_desktop_config.json:\n" + s;
  $("snip-claude").dataset.copyValue = s;
  $("snip-cursor").textContent = ".cursor/mcp.json:\n" + s;
  $("snip-cursor").dataset.copyValue = s;
  $("snip-claudecode").textContent = ccCmd;
  $("snip-claudecode").dataset.copyValue = ccCmd;
  $("snip-opencode").textContent = `opencode config: ${opencodeJson}`;
  $("snip-opencode").dataset.copyValue = opencodeJson;
}

/* ---------- wiring ---------- */
document.querySelectorAll(".nav-btn").forEach((b) =>
  b.addEventListener("click", () => {
    showPage(b.dataset.page);
    location.hash = b.dataset.page;
  }));
// hash navigation: show the right page on load and on back/forward
function showPageFromHash() {
  const h = location.hash.replace("#", "");
  if (["overview", "playground", "specs", "newspec", "connect"].includes(h)) showPage(h);
}
window.addEventListener("hashchange", showPageFromHash);
showPageFromHash();
$("range-select").addEventListener("change", (e) => {
  state.range = e.target.value; state.page = 0; refreshOverview();
});
$("mode-select").addEventListener("change", (e) => { state.mode = e.target.value; renderConnect(); });
$("auto-refresh").addEventListener("change", (e) => {
  state.auto = e.target.checked;
  if (state.auto) state.timer = setInterval(refreshOverview, 10000);
  else clearInterval(state.timer);
});
$("create-spec").addEventListener("click", newSpec);
const modeIdeaBtn = $("mode-idea-btn");
if (modeIdeaBtn) modeIdeaBtn.addEventListener("click", () => setInputMode("idea"));
const modeTranscriptBtn = $("mode-transcript-btn");
if (modeTranscriptBtn) modeTranscriptBtn.addEventListener("click", () => setInputMode("transcript"));
const transcriptInput = $("transcript-input");
if (transcriptInput) {
  transcriptInput.addEventListener("input", updateTranscriptPreview);
  updateTranscriptPreview();
}
const lintBtn = $("lint-transcript");
if (lintBtn) lintBtn.addEventListener("click", lintTranscriptAction);
const createTranscriptBtn = $("create-transcript-spec");
if (createTranscriptBtn) createTranscriptBtn.addEventListener("click", newTranscriptSpec);
const hideEvalCb = $("specs-hide-eval");
if (hideEvalCb) hideEvalCb.addEventListener("change", renderSpecsList);
const statusFilterSel = $("specs-status-filter");
if (statusFilterSel) statusFilterSel.addEventListener("change", renderSpecsList);
$("theme-toggle").addEventListener("click", () => {
  const cur = document.documentElement.dataset.theme;
  const next = cur === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  sessionStorage.setItem("qo_theme", next);
  // Re-render visible Mermaid diagrams so themeVariables update immediately
  const activeTab = document.querySelector(".spec-tab-btn.active");
  if (activeTab && activeTab.dataset.tab === "diagrams") {
    const sid = Object.keys(state.specCache).find((id) => {
      const viewer = $("spec-viewer");
      return viewer && !viewer.classList.contains("hidden") && (viewer.textContent || "").includes(`v${state.specCache[id].version}`);
    });
    if (sid && state.specCache[sid]) renderDiagramsTab($("tab-body"), state.specCache[sid].speech);
  }
});
const askForm = $("ask-form");
if (askForm) {
  askForm.addEventListener("submit", (e) => {
    e.preventDefault();
    askMetricsAction($("ask-input") ? $("ask-input").value : "");
  });
}
document.querySelectorAll("[data-ask]").forEach((btn) =>
  btn.addEventListener("click", () => {
    const inp = $("ask-input");
    if (inp) inp.value = btn.dataset.ask;
    askMetricsAction(btn.dataset.ask);
  }));
const clearPtBtn = $("clear-pt-filter");
if (clearPtBtn) {
  clearPtBtn.addEventListener("click", () => {
    state.passthroughOnly = false;
    if (state.lastReqs) renderRequests(state.lastReqs);
  });
}
$("token-save").addEventListener("click", () => {
  sessionStorage.setItem("qo_token", $("token-input").value.trim());
  $("token-input").value = "";
  refreshOverview();
});
function detectKeyProvider(apiKey) {
  const k = String(apiKey || "").trim();
  if (!k) return { label: "", model: null, ok: false };
  if (k.startsWith("AQ.") || k.startsWith("AIza")) return { label: "Gemini detected", model: "gemini/gemini-3.5-flash-lite", ok: true };
  if (k.startsWith("gsk_")) return { label: "Groq detected", model: "groq/llama-3.1-8b-instant", ok: true };
  if (k.startsWith("sk-ant-")) return { label: "Anthropic detected", model: "anthropic/claude-3-5-haiku-latest", ok: true };
  if (k.startsWith("sk-")) return { label: "OpenAI detected", model: "openai/gpt-4o-mini", ok: true };
  return { label: "Unknown format", model: null, ok: false };
}

function syncByokBadge() {
  const key = (sessionStorage.getItem("qo_byok_key") || "").trim();
  const hasKey = Boolean(key);
  const model = (sessionStorage.getItem("qo_byok_model") || "").trim();
  const btn = $("byok-btn");
  const lbl = $("byok-btn-label");
  const st = $("byok-status");
  if (btn) btn.classList.toggle("byok-btn-active", hasKey);
  if (lbl) lbl.textContent = hasKey ? "BYOK active" : "BYOK key";
  else if (btn) btn.textContent = hasKey ? "BYOK active" : "BYOK key";
  if (st) {
    if (!hasKey) {
      st.textContent = "No BYOK key active.";
    } else {
      const det = detectKeyProvider(key);
      const pillCls = det.ok ? "status-pill ready" : "status-pill warn";
      const pillText = model ? `Override: ${model}` : det.label;
      st.replaceChildren(
        document.createTextNode("Key active in sessionStorage "),
        domEl("span", { class: pillCls, style: "margin-left:4px" }, pillText),
      );
    }
  }
}
const byokBtn = $("byok-btn");
const byokPop = $("byok-popover");
if (byokBtn && byokPop) {
  byokBtn.addEventListener("click", () => {
    const open = byokPop.classList.toggle("hidden") === false;
    byokBtn.setAttribute("aria-expanded", String(open));
    const sel = $("byok-model");
    if (sel) sel.value = sessionStorage.getItem("qo_byok_model") || "";
  });
}
const byokSave = $("byok-save");
if (byokSave) {
  byokSave.addEventListener("click", () => {
    const k = ($("byok-key-input") ? $("byok-key-input").value : "").trim();
    const m = ($("byok-model") ? $("byok-model").value : "").trim();
    if (k) sessionStorage.setItem("qo_byok_key", k);
    if (m) sessionStorage.setItem("qo_byok_model", m);
    else sessionStorage.removeItem("qo_byok_model");
    if ($("byok-key-input")) $("byok-key-input").value = "";
    clearError();
    syncByokBadge();
    if (byokPop) byokPop.classList.add("hidden");
    refreshOverview();
  });
}
const byokTest = $("byok-test");
if (byokTest) {
  byokTest.addEventListener("click", async () => {
    const k = ($("byok-key-input") ? $("byok-key-input").value : "").trim()
      || sessionStorage.getItem("qo_byok_key") || "";
    const m = ($("byok-model") ? $("byok-model").value : "").trim()
      || sessionStorage.getItem("qo_byok_model") || "";
    const st = $("byok-status");
    if (!k) { if (st) st.textContent = "Enter an API key first."; return; }
    if (st) st.textContent = "Testing key…";
    try {
      const hdrs = { "Content-Type": "application/json", "x-provider-api-key": k };
      if (m) hdrs["x-model"] = m;
      const resp = await fetch("/v1/keys/verify", {
        method: "POST", headers: hdrs, body: JSON.stringify(m ? { model: m } : {}),
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data.ok) {
        sessionStorage.setItem("qo_byok_key", k);
        if (m) sessionStorage.setItem("qo_byok_model", m);
        if ($("byok-key-input")) $("byok-key-input").value = "";
        clearError();
        syncByokBadge();
        if (st) st.textContent = `Verified (${data.model || "ok"}, tenant ${data.tenant_id || ""}).`;
      } else {
        if (st) st.textContent = `Verify failed (${resp.status}): ${data.error || data.hint || "invalid key"}`;
      }
    } catch (e) {
      if (st) st.textContent = "Verify error: " + (e.message || "network error");
    }
  });
}
const byokClear = $("byok-clear");
if (byokClear) {
  byokClear.addEventListener("click", () => {
    sessionStorage.removeItem("qo_byok_key");
    sessionStorage.removeItem("qo_byok_model");
    if ($("byok-key-input")) $("byok-key-input").value = "";
    syncByokBadge();
    refreshOverview();
  });
}
syncByokBadge();
document.querySelectorAll("[data-copy]").forEach((b) =>
  b.addEventListener("click", () => copyText(b.dataset.copy)));
const savedTheme = sessionStorage.getItem("qo_theme");
document.documentElement.dataset.theme = savedTheme === "dark" ? "dark" : "light";
if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
  document.querySelectorAll(".skeleton").forEach((e) => (e.style.animation = "none"));
}
loadUiConfig();
$("health").textContent = "checking…";
api("/ui/api/health").then((h) => {
  $("health").textContent = h.ok ? "healthy" : "DB down";
  $("health").className = "health " + (h.ok ? "ok" : "bad");
}).catch(() => {
  $("health").textContent = "unreachable"; $("health").className = "health bad";
});
const initialHash = location.hash.replace("#", "");
if (["overview", "playground", "specs", "newspec", "connect"].includes(initialHash)) {
  showPage(initialHash);
} else {
  showPage("overview");
}

/* ---------- Playground ("Try it") + Sample Idea ---------- */
function pgBuildPresets() {
  const buildLines = [];
  for (let i = 1; i < 55; i++) {
    buildLines.push(`\u001b[32mINFO\u001b[0m [step ${String(i).padStart(3, "0")}] compiling module_${i % 7}.py ... ok`);
  }
  buildLines.push(
    "\u001b[31mERROR\u001b[0m tests/test_auth.py::test_byok_header - AssertionError: expected 401 got 500",
    "Traceback (most recent call last):",
    '  File "server/app/security.py", line 110, in resolve_byok_context',
    "    raise HTTPException(status_code=401)",
  );
  for (let i = 55; i < 85; i++) {
    buildLines.push(`\u001b[33mWARN\u001b[0m [step ${String(i).padStart(3, "0")}] deprecation warning in legacy_shim.py`);
  }
  const ci = [
    { role: "system", content: "You are a concise DevOps assistant." },
    { role: "user", content: "Run the CI build and tell me why it failed." },
    { role: "assistant", content: null, tool_calls: [{ id: "call_ci_1", type: "function", function: { name: "run_ci_build", arguments: "{}" } }] },
    { role: "tool", tool_call_id: "call_ci_1", content: buildLines.join("\n") },
    { role: "user", content: "In 2 bullets, why did the build fail and which file is implicated?" },
  ];

  const review = [{ role: "system", content: "You are a senior Python code reviewer." }];
  for (let i = 1; i <= 5; i++) {
    review.push({
      role: "user",
      content: (`Review note #${i}: Check rate_limiter, tenant_id derivation, and error redaction across middleware handlers. Make sure no secrets leak in logs or stack traces. `).repeat(3).trim(),
    });
    review.push({
      role: "assistant",
      content: `Acknowledged review note #${i}. Checked SlidingWindowRateLimiter, derive_tenant_id, and redact_secrets in security.py; all three paths mask sensitive headers.`,
    });
  }
  review.push({ role: "user", content: "In 2 bullets, summarize the key security guarantees we verified." });

  const traceLines = [];
  for (let i = 1; i < 55; i++) {
    traceLines.push(JSON.stringify({ ts: `2026-12-20T00:${String(i).padStart(2, "0")}:00Z`, endpoint: "/v1/chat/completions", status: 200, ms: 140 + i }));
  }
  traceLines.push(JSON.stringify({ ts: "2026-12-20T00:55:00Z", endpoint: "/v1/keys/verify", status: 502, error: "upstream timeout" }));
  const trace = [
    { role: "system", content: "You are an API reliability engineer." },
    { role: "user", content: "Fetch the recent gateway trace logs." },
    { role: "assistant", content: null, tool_calls: [{ id: "call_trace_1", type: "function", function: { name: "fetch_gateway_logs", arguments: '{"limit":55}' } }] },
    { role: "tool", tool_call_id: "call_trace_1", content: traceLines.join("\n") },
    { role: "user", content: "Which endpoint returned 502 and what was the error?" },
  ];
  return { ci, review, trace };
}

const PG_PRESETS = pgBuildPresets();

function pgEstTokens(messages) {
  return Math.max(1, Math.floor(JSON.stringify(messages).length / 4));
}

function pgParseMessages(raw) {
  const txt = (raw || "").trim();
  if (!txt) return [{ role: "user", content: "Summarize this API contract cleanly." }];
  try {
    const parsed = JSON.parse(txt);
    if (Array.isArray(parsed)) return parsed;
    if (parsed && Array.isArray(parsed.messages)) return parsed.messages;
  } catch (_) { /* treat plain text as single user message */ }
  return [{ role: "user", content: txt }];
}

function pgInferModel(apiKey) {
  const saved = (sessionStorage.getItem("qo_byok_model") || "").trim();
  if (saved) return saved;
  return detectKeyProvider(apiKey).model;
}

function pgLoadPreset(key) {
  const msgs = PG_PRESETS[key] || PG_PRESETS.ci;
  const ta = $("pg-prompt-input");
  if (ta) ta.value = JSON.stringify(msgs, null, 2);
  document.querySelectorAll("[data-pg-preset]").forEach((b) =>
    b.classList.toggle("active", b.dataset.pgPreset === key));
}

async function runPlaygroundOptimize() {
  const ta = $("pg-prompt-input");
  const st = $("pg-opt-status");
  const resBox = $("pg-opt-result");
  const messages = pgParseMessages(ta ? ta.value : "");
  const beforeEst = pgEstTokens(messages);
  if (st) st.textContent = "Running /v1/optimize…";
  try {
    const r = await fetch("/v1/optimize", {
      method: "POST",
      headers: { ...headers(), "Content-Type": "application/json", "x-optimizer-mode": state.mode },
      body: JSON.stringify({ messages }),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok || !data.request) {
      if (st) st.textContent = `Optimize failed (HTTP ${r.status}).`;
      return;
    }
    const optMsgs = data.request.messages || [];
    const afterEst = pgEstTokens(optMsgs);
    const saved = beforeEst - afterEst;
    const pct = beforeEst > 0 ? ((saved / beforeEst) * 100).toFixed(1) : "0.0";
    const applied = (data.reports || []).filter((x) => x.changed).map((x) => x.pass);

    const metricsEl = $("pg-opt-metrics");
    if (metricsEl) {
      metricsEl.replaceChildren(
        domEl("div", { class: "pg-metric" }, domEl("div", { class: "pg-metric-lbl" }, "Before_est"), domEl("div", { class: "pg-metric-val" }, num(beforeEst))),
        domEl("div", { class: "pg-metric" }, domEl("div", { class: "pg-metric-lbl" }, "After_est"), domEl("div", { class: "pg-metric-val" }, num(afterEst))),
        domEl("div", { class: "pg-metric" }, domEl("div", { class: "pg-metric-lbl" }, "Saved_est"), domEl("div", { class: "pg-metric-val saved" }, num(saved))),
        domEl("div", { class: "pg-metric" }, domEl("div", { class: "pg-metric-lbl" }, "Reduction"), domEl("div", { class: "pg-metric-val saved" }, `${pct}%`)),
      );
    }
    const passesEl = $("pg-opt-passes");
    if (passesEl) {
      const children = [domEl("span", { class: "muted", style: "font-size:12px" }, "Applied passes:")];
      if (applied.length) applied.forEach((p) => children.push(domEl("span", { class: "tag" }, p)));
      else children.push(domEl("span", { class: "tag" }, "none"));
      passesEl.replaceChildren(...children);
    }
    if ($("pg-before-pre")) $("pg-before-pre").textContent = JSON.stringify(messages, null, 2);
    if ($("pg-after-pre")) $("pg-after-pre").textContent = JSON.stringify(optMsgs, null, 2);
    if (resBox) resBox.classList.remove("hidden");
    if (st) st.textContent = "Done (0 LLM calls).";
  } catch (e) {
    if (st) st.textContent = "Error: " + (e.message || "request failed");
  }
}

async function runPlaygroundLive() {
  const apiKey = (sessionStorage.getItem("qo_byok_key") || "").trim();
  const hint = $("pg-byok-hint");
  const st = $("pg-live-status");
  const box = $("pg-live-result");
  if (!apiKey) {
    if (hint) hint.classList.remove("hidden");
    if (st) st.textContent = "BYOK key required for live /v1 calls.";
    return;
  }
  if (hint) hint.classList.add("hidden");

  const model = pgInferModel(apiKey);
  if (!model) {
    if (st) {
      st.textContent = "Unrecognized key format — use a Gemini (AQ. / AIza…), Groq (gsk_…), or choose a provider/model in BYOK key settings.";
    }
    return;
  }
  const rawMsgs = pgParseMessages($("pg-prompt-input") ? $("pg-prompt-input").value : "");
  const nonce = Math.random().toString(36).slice(2, 8);
  const msgs = rawMsgs.map((m, i) => (i === 0 && typeof m.content === "string"
    ? { ...m, content: `${m.content} [pg:${nonce}]` }
    : m));
  const estBefore = pgEstTokens(msgs);

  if (st) st.textContent = `Sending 2 requests via ${model}…`;
  const rows = [];
  let estAfter = estBefore;
  try {
    const optResp = await fetch("/v1/optimize", {
      method: "POST",
      headers: { ...headers(), "Content-Type": "application/json", "x-optimizer-mode": state.mode },
      body: JSON.stringify({ messages: msgs }),
    });
    if (optResp.ok) {
      const od = await optResp.json();
      estAfter = pgEstTokens((od.request && od.request.messages) || msgs);
    }

    for (const callNum of [1, 2]) {
      const t0 = performance.now();
      const resp = await fetch("/v1/chat/completions", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-provider-api-key": apiKey,
          "x-optimizer-mode": state.mode,
        },
        body: JSON.stringify({ model, messages: msgs, max_tokens: 120 }),
      });
      const ms = Math.round(performance.now() - t0);
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        if (st) st.textContent = `Call #${callNum} failed (HTTP ${resp.status}): ${(data.error && data.error.message) || data.detail || "error"}`;
        return;
      }
      const usage = data.usage || {};
      rows.push({
        call: `#${callNum}`,
        actualIn: usage.prompt_tokens ?? "-",
        actualOut: usage.completion_tokens ?? "-",
        cacheHit: data.cache_hit ? "Yes (P9)" : "No",
        ms,
      });
    }

    if (box) {
      const table = domEl("table", { class: "req-table" },
        domEl("thead", {}, domEl("tr", {},
          domEl("th", {}, "Call"),
          domEl("th", {}, "Actual prompt tokens"),
          domEl("th", {}, "Output tokens"),
          domEl("th", {}, "Cache hit"),
          domEl("th", {}, "Latency (ms)"),
        )),
        domEl("tbody", {}, ...rows.map((r) => domEl("tr", {},
          domEl("td", {}, r.call),
          domEl("td", { class: "tabular" }, String(r.actualIn)),
          domEl("td", { class: "tabular" }, String(r.actualOut)),
          domEl("td", {}, r.cacheHit),
          domEl("td", { class: "tabular" }, String(r.ms)),
        ))),
      );
      const note = domEl("p", { class: "muted", style: "margin:10px 0 10px;font-size:12px" },
        `Model: ${model}. Deterministic estimate was ${num(estBefore)} → ${num(estAfter)} _est (chars/4); actual provider tokenization may differ.`);
      const openBtn = domEl("button", { type: "button", class: "ghost" }, "Open Overview →");
      openBtn.addEventListener("click", () => {
        showPage("overview");
        location.hash = "overview";
      });
      box.replaceChildren(table, note, openBtn);
      box.classList.remove("hidden");
    }
    if (st) st.textContent = "Completed 2 live calls.";
    refreshOverview();
  } catch (e) {
    if (st) st.textContent = "Live test error: " + (e.message || "network error");
  }
}

document.querySelectorAll("[data-pg-preset]").forEach((btn) =>
  btn.addEventListener("click", () => pgLoadPreset(btn.dataset.pgPreset)));
if ($("pg-prompt-input")) pgLoadPreset("ci");
if ($("pg-optimize-btn")) $("pg-optimize-btn").addEventListener("click", runPlaygroundOptimize);
if ($("pg-live-btn")) $("pg-live-btn").addEventListener("click", runPlaygroundLive);
if ($("pg-open-byok")) {
  $("pg-open-byok").addEventListener("click", () => {
    if (byokPop) {
      byokPop.classList.remove("hidden");
      if (byokBtn) byokBtn.setAttribute("aria-expanded", "true");
      if ($("byok-key-input")) $("byok-key-input").focus();
    }
  });
}
if ($("pg-goto-newspec")) {
  $("pg-goto-newspec").addEventListener("click", () => {
    showPage("newspec");
    location.hash = "newspec";
  });
}
if ($("fill-sample-idea")) {
  $("fill-sample-idea").addEventListener("click", () => {
    const inp = $("idea-input");
    if (inp) {
      inp.value = "Build a lightweight URL shortener API with POST /links to create short codes, GET /{code} to redirect, click-count analytics, and per-key rate limiting.";
      inp.dispatchEvent(new Event("input"));
      inp.focus();
    }
  });
}
if ($("idea-input")) {
  $("idea-input").addEventListener("input", () => {
    const note = $("idea-length-note");
    if (!note) return;
    const len = $("idea-input").value.trim().length;
    if (len >= TRANSCRIPT_MIN_CHARS) {
      note.textContent = "Full 12-section Specification, Test cases, and Diagrams enabled.";
    } else {
      note.textContent = "Tip: Add at least 80 characters (a couple of sentences) to unlock the full 12-section Engineering Specification, Test cases, and Diagrams.";
    }
  });
}
