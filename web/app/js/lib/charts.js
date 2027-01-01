// Bibliothèque de graphiques SVG maison (Atlas). Principes : un seul axe Y, grille discrète, traits de 2 px,
// couleurs de séries dans un ordre fixe (--series-1..4) avec tirets en codage secondaire, libellés directs en bout de
// courbe (≤ 4 séries), légende dès 2 séries, réticule + infobulle au survol et au clavier, tableau de données accessible.
import { html } from "./h.js";
import { useState, useRef, useEffect, useMemo } from "preact/hooks";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
export const DASH = ["", "6 4", "2 3", "10 3 2 3"];

const fmtNum = (v, digits) => v == null || Number.isNaN(v) ? "—" : Number(v).toLocaleString("fr-FR", { maximumFractionDigits: digits ?? (Math.abs(v) < 10 ? 2 : Math.abs(v) < 100 ? 1 : 0) });
export { fmtNum };

export function niceTicks(min, max, count = 5) {
  if (min === max) { min -= 1; max += 1; }
  const span = max - min;
  const step0 = span / count;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= step0) || 10 * mag;
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}

function useWidth(fallback = 640) {
  const ref = useRef(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.round(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

function dateTicks(dates, maxTicks) {
  const n = dates.length;
  if (n <= 1) return [0];
  const step = Math.ceil(n / maxTicks);
  const idx = [];
  for (let i = 0; i < n; i += step) idx.push(i);
  const last = idx[idx.length - 1];
  if (last !== n - 1) {
    if (n - 1 - last >= step * 0.7) idx.push(n - 1);
    else if (idx.length > 1) idx[idx.length - 1] = n - 1;
  }
  // garde un écart minimal entre les deux dernières graduations (étiquettes de dates longues)
  if (idx.length > 2 && (idx.length > maxTicks + 1 || idx[idx.length - 1] - idx[idx.length - 2] < step * 0.7)) idx.splice(idx.length - 2, 1);
  if (maxTicks <= 2 && idx.length > 2) return [0, n - 1];
  return idx;
}
const shortDate = (d) => (d && d.length >= 10 ? d.slice(0, 10) : d) ?? "";

/**
 * LineChart
 * props : dates[], series[{id,label,values[],band?:{lo[],hi[]}}], unit, yDomain?, events?[{date,label}],
 *         height, title, sub, digits, zeroBased, colorOffset, note, showTable
 */
export function LineChart({ dates = [], series = [], unit = "", yDomain, events = [], height = 260, title, sub, digits, zeroBased = false, note, compact = false, ariaLabel }) {
  const [ref, W] = useWidth();
  const [hover, setHover] = useState(null);
  const [showTable, setShowTable] = useState(false);
  const many = series.length > 1;
  const endLabels = many && series.length <= 4 && !compact;
  const m = { t: 16, r: endLabels ? 110 : 20, b: 28, l: 52 };
  const iw = Math.max(50, W - m.l - m.r), ih = height - m.t - m.b;
  const all = series.flatMap((s) => [...s.values, ...(s.band ? [...s.band.lo, ...s.band.hi] : [])]).filter((v) => v != null && !Number.isNaN(v));
  let [lo, hi] = yDomain || [Math.min(...all), Math.max(...all)];
  if (!all.length) { lo = 0; hi = 1; }
  if (zeroBased && !yDomain) lo = Math.min(0, lo);
  const ticks = niceTicks(lo, hi, compact ? 3 : 5);
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const n = dates.length;
  const x = (i) => m.l + (n <= 1 ? iw / 2 : (i / (n - 1)) * iw);
  const y = (v) => m.t + ih - ((v - y0) / (y1 - y0 || 1)) * ih;
  const path = (vals) => { let d = "", pen = false; vals.forEach((v, i) => { if (v == null || Number.isNaN(v)) { pen = false; return; } d += (pen ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); pen = true; }); return d; };
  const area = (b) => { const top = b.hi.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(""); const bot = b.lo.map((v, i) => [i, v]).reverse().map(([i, v]) => `L${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(""); return top + bot + "Z"; };
  const xt = dateTicks(dates, Math.max(2, Math.floor(iw / 130)));
  // libellés de fin : écartés pour éviter les collisions
  const ends = endLabels ? (() => {
    const arr = series.map((s, k) => { let i = s.values.length - 1; while (i > 0 && s.values[i] == null) i--; return { k, yv: y(s.values[i]), label: s.label, v: s.values[i] }; }).sort((a, b) => a.yv - b.yv);
    for (let i = 1; i < arr.length; i++) if (arr[i].yv - arr[i - 1].yv < 15) arr[i].yv = arr[i - 1].yv + 15;
    return arr;
  })() : [];
  const onMove = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    const i = Math.round(((px - m.l) / iw) * (n - 1));
    setHover(Math.max(0, Math.min(n - 1, i)));
  };
  const onKey = (e) => {
    if (e.key === "ArrowRight") { setHover((h) => Math.min(n - 1, (h ?? -1) + 1)); e.preventDefault(); }
    if (e.key === "ArrowLeft") { setHover((h) => Math.max(0, (h ?? n) - 1)); e.preventDefault(); }
    if (e.key === "Escape") setHover(null);
  };
  const label = ariaLabel || `${title || "Graphique"} : ${series.map((s) => s.label).join(", ")}`;
  return html`
    <figure class="chart" style="margin:0">
      ${title && html`<figcaption><p class="chart-title">${title}</p>${sub && html`<p class="chart-sub">${sub}</p>`}</figcaption>`}
      ${many && html`<div class="chart-legend" aria-hidden="true">${series.map((s, k) => html`<span><i style=${{ borderColor: SERIES[k % 4], borderTopStyle: k ? "dashed" : "solid" }}></i>${s.label}</span>`)}</div>`}
      <div ref=${ref} style="position:relative">
        <svg viewBox=${`0 0 ${W} ${height}`} width=${W} height=${height} role="img" aria-label=${label} tabindex="0"
          onMouseMove=${onMove} onMouseLeave=${() => setHover(null)} onKeyDown=${onKey} onFocus=${() => setHover((h) => h ?? n - 1)} onBlur=${() => setHover(null)}>
          <g class="grid">${ticks.map((t) => html`<line x1=${m.l} x2=${m.l + iw} y1=${y(t)} y2=${y(t)} />`)}</g>
          <g class="axis">
            ${ticks.map((t) => html`<text x=${m.l - 8} y=${y(t) + 4} text-anchor="end">${fmtNum(t, digits)}${unit === "%" ? " %" : ""}</text>`)}
            ${xt.map((i) => html`<text x=${x(i)} y=${height - 8} text-anchor=${i === 0 ? "start" : i === n - 1 ? "end" : "middle"}>${shortDate(dates[i])}</text>`)}
          </g>
          <line class="baseline" x1=${m.l} x2=${m.l + iw} y1=${m.t + ih} y2=${m.t + ih} />
          ${events.map((ev) => { const i = dates.indexOf(ev.date); if (i < 0) return null; return html`<g class="event"><line x1=${x(i)} x2=${x(i)} y1=${m.t} y2=${m.t + ih} /><text x=${x(i) + 6} y=${m.t + 10}>${ev.label}</text></g>`; })}
          ${series.map((s, k) => s.band && html`<path class="band" d=${area(s.band)} fill=${SERIES[k % 4]} />`)}
          ${series.map((s, k) => html`<path class="series" d=${path(s.values)} stroke=${SERIES[k % 4]} stroke-dasharray=${DASH[k % 4]} />`)}
          ${ends.map((e) => html`<text class="label-end" x=${m.l + iw + 8} y=${e.yv + 4}>${e.label}</text>`)}
          ${hover != null && html`<g>
            <line class="crosshair" x1=${x(hover)} x2=${x(hover)} y1=${m.t} y2=${m.t + ih} />
            ${series.map((s, k) => s.values[hover] != null && html`<circle class="dot" cx=${x(hover)} cy=${y(s.values[hover])} r="4.5" fill=${SERIES[k % 4]} />`)}
          </g>`}
        </svg>
        ${hover != null && html`<div class="tooltip" role="status" style=${{ left: Math.min(x(hover) + 12, W - 220) + "px", top: "8px" }}>
          <b>${shortDate(dates[hover])}</b>
          ${series.map((s, k) => html`<div><span style=${{ display: "inline-block", width: "10px", height: "2px", background: SERIES[k % 4], verticalAlign: "middle", marginRight: "6px" }}></span>${s.label} : <b>${fmtNum(s.values[hover], digits)}${unit ? " " + unit : ""}</b>${s.band ? html` <span style="opacity:.75">(${fmtNum(s.band.lo[hover], digits)}–${fmtNum(s.band.hi[hover], digits)})</span>` : ""}</div>`)}
        </div>`}
      </div>
      ${note && html`<p class="chart-note">${note}</p>`}
      ${!compact && html`<button class="btn btn--ghost btn--sm" aria-expanded=${showTable} onClick=${() => setShowTable(!showTable)}>${showTable ? "Masquer" : "Voir"} les données</button>`}
      ${showTable && html`<div class="table-wrap" style="max-height:240px;margin-top:8px"><table class="data-table"><thead><tr><th>date</th>${series.map((s) => html`<th class="n">${s.label}</th>`)}</tr></thead>
        <tbody>${dates.map((d, i) => html`<tr><td>${shortDate(d)}</td>${series.map((s) => html`<td class="n">${fmtNum(s.values[i], digits)}</td>`)}</tr>`)}</tbody></table></div>`}
    </figure>`;
}

/** BarChart horizontal : comparaison de grandeurs par catégorie. items[{label, value, note?}] */
export function BarChart({ items = [], unit = "", title, sub, digits, highlight }) {
  const [ref, W] = useWidth();
  const max = Math.max(...items.map((d) => d.value), 0) || 1;
  const rowH = 30, labelW = Math.min(200, W * 0.32), valueW = 72;
  const iw = Math.max(40, W - labelW - valueW);
  const H = items.length * rowH + 8;
  return html`
    <figure class="chart" style="margin:0">
      ${title && html`<figcaption><p class="chart-title">${title}</p>${sub && html`<p class="chart-sub">${sub}</p>`}</figcaption>`}
      <div ref=${ref}>
        <svg viewBox=${`0 0 ${W} ${H}`} width=${W} height=${H} role="img" aria-label=${title || "Diagramme en barres"}>
          ${items.map((d, i) => html`<g>
            <text x=${labelW - 10} y=${i * rowH + 19} text-anchor="end" style="font:500 13px var(--font-sans);fill:var(--fg-2)">${d.label}</text>
            <rect class="bar" x=${labelW} y=${i * rowH + 7} width=${Math.max(1, (d.value / max) * iw)} height="16" rx="2"
              fill=${highlight && highlight !== d.label ? "var(--border-strong)" : "var(--series-1)"}><title>${d.label} : ${fmtNum(d.value, digits)} ${unit}</title></rect>
            <text x=${labelW + (d.value / max) * iw + 8} y=${i * rowH + 19} style="font:500 12px var(--font-mono);fill:var(--fg)">${fmtNum(d.value, digits)}${unit ? " " + unit : ""}</text>
          </g>`)}
          <line class="baseline" x1=${labelW} x2=${labelW} y1="0" y2=${H} style="stroke:var(--chart-axis)" />
        </svg>
      </div>
    </figure>`;
}

/** Petits multiples : un panneau par indicateur, mêmes dates, mêmes séries, échelles propres (un seul axe par panneau). */
export function SmallMultiples({ dates, panels = [], columns = 3, events }) {
  return html`<div class="small-multiples" style=${{ "--cols": columns }}>
    ${panels.map((p) => html`<div class="small-multiples__cell">
      <${LineChart} dates=${dates} series=${p.series} unit=${p.unit} title=${p.title} sub=${p.sub} height=${p.height || 200} compact=${p.compact ?? false} events=${events} digits=${p.digits} zeroBased=${p.zeroBased} />
    </div>`)}
  </div>`;
}

/** Intervalle comparé : médiane (point) et p10–p90 (segment) pour « ne rien faire » vs « vos décisions ». */
export function RangeCompare({ rows = [], labels = ["Ne rien faire", "Vos décisions"] }) {
  const [ref, W] = useWidth();
  const labelW = Math.min(230, W * 0.34), pad = 24;
  const rowH = 64;
  const H = rows.length * rowH + 30;
  return html`<figure class="chart" style="margin:0">
    <div class="chart-legend"><span><i style="border-color:var(--fg-3)"></i>${labels[0]}</span><span><i style="border-color:var(--series-1)"></i>${labels[1]}</span><span>point = médiane · trait = p10–p90</span></div>
    <div ref=${ref}><svg viewBox=${`0 0 ${W} ${H}`} width=${W} height=${H} role="img" aria-label="Comparaison des décisions à la référence « ne rien faire »">
      ${rows.map((r, i) => {
        const vals = [r.baseline.p10, r.baseline.p90, r.selected.p10, r.selected.p90];
        let lo = Math.min(...vals), hi = Math.max(...vals);
        if (lo === hi) { lo -= 1; hi += 1; }
        const span = hi - lo; lo -= span * 0.15; hi += span * 0.15;
        const x = (v) => labelW + pad + ((v - lo) / (hi - lo)) * (W - labelW - pad * 2 - 60);
        const y0 = i * rowH + 20;
        const line = (s, yy, col) => html`<line x1=${x(s.p10)} x2=${x(s.p90)} y1=${yy} y2=${yy} stroke=${col} stroke-width="3" stroke-linecap="round" /><circle cx=${x(s.median)} cy=${yy} r="6" fill=${col} stroke="var(--surface)" stroke-width="2" /><text x=${x(s.p90) + 12} y=${yy + 4} style="font:500 12px var(--font-mono);fill:var(--fg)">${fmtNum(s.median)} ${r.unit}</text>`;
        return html`<g>
          <text x="0" y=${y0 + 10} style="font:600 14px var(--font-sans);fill:var(--fg)">${r.label}</text>
          <text x="0" y=${y0 + 28} style="font:400 12px var(--font-sans);fill:var(--fg-3)">${r.better === "lower" ? "plus bas = mieux" : "plus haut = mieux"}</text>
          ${line(r.baseline, y0 + 4, "var(--fg-3)")}
          ${line(r.selected, y0 + 24, "var(--series-1)")}
        </g>`;
      })}
    </svg></div></figure>`;
}

/** Détection d'un graphique automatique pour un résultat SQL : une colonne date/texte ordonnée + des colonnes numériques. */
export function autoChartSpec(res) {
  if (!res || !res.columns || res.rows.length < 2 || res.rows.length > 2000) return null;
  const types = res.types || [];
  const isNumT = (t) => /INT|DOUBLE|DECIMAL|FLOAT|REAL|NUMERIC|HUGEINT/i.test(t || "");
  const isDateT = (t) => /DATE|TIME/i.test(t || "");
  // axe temporel : la première colonne (nommée comme une période, puis typée date/heure) dont les valeurs sont toutes
  // distinctes — un horodatage de calcul identique sur chaque ligne ne doit pas empêcher le graphique
  const unique = (i) => new Set(res.rows.map((r) => String(r[i]))).size === res.rows.length;
  const named = res.columns.map((c, i) => i).filter((i) => /^(mois|month|date|day|jour|semaine|week|annee|year|periode|period)/i.test(res.columns[i]) && !isNumT(types[i]));
  const typed = types.map((t, i) => i).filter((i) => isDateT(types[i]));
  const timeCols = [...new Set([...named, ...typed])];
  let xi = timeCols.find(unique) ?? -1;
  const nums = res.columns.map((c, i) => i).filter((i) => i !== xi && !timeCols.includes(i) && (isNumT(types[i]) || (!types[i] && typeof res.rows[0][i] === "number")));
  if (!nums.length) return null;
  if (timeCols.length && xi < 0) return null; // lignes brutes : tracer n'a pas de sens
  if (xi >= 0) {
    const rows = [...res.rows].sort((a, b) => String(a[xi]).localeCompare(String(b[xi])));
    return { kind: "line", dates: rows.map((r) => String(r[xi]).slice(0, 10)), series: nums.slice(0, 4).map((i) => ({ id: res.columns[i], label: res.columns[i], values: rows.map((r) => (r[i] == null ? null : +r[i])) })), x: res.columns[xi] };
  }
  const ci = res.columns.findIndex((c, i) => !isNumT(types[i]) && !timeCols.includes(i));
  if (ci >= 0 && res.rows.length <= 30) return { kind: "bar", items: res.rows.map((r) => ({ label: String(r[ci]), value: +r[nums[0]] })), measure: res.columns[nums[0]] };
  return null;
}
