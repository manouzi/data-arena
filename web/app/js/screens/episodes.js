// Enquêtes éclair : épisodes courts générés (10 à 25 min), réponse avec un niveau de confiance, retour immédiat,
// explication, question de transfert, historique et courbe de calibration.
//   #/eclair          choisir un type (ou « surprise »), reprendre, voir sa calibration
//   #/eclair/<id>     jouer une instance : lire → explorer → répondre → comprendre
import { html } from "../lib/h.js";
import { useState, useEffect, useMemo } from "preact/hooks";
import { api, isMock } from "../api.js";
import { PageHeader, Async, useAsync, Markdown, Empty, ErrorState, Loading, fmtDateTime, toast } from "../ui.js";
import { SqlEditor } from "../lib/sql.js";
import { LineChart, fmtNum } from "../lib/charts.js";
import { ResultTable } from "./mission-sql.js";

// Styles propres à l'écran (préfixe .ep-), construits sur les jetons du design system partagé.
const CSS = `
.ep-grid { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: var(--space-7); align-items: start; }
.ep-grid > * { min-width: 0; }
.ep-types { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: var(--space-4); }
.ep-type { display: grid; grid-template-rows: auto auto 1fr auto; gap: var(--space-2); height: 100%; padding: var(--space-4); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-3); }
.ep-type h3 { margin: 0; font: 650 var(--text-lg)/var(--leading-snug) var(--font-sans); }
.ep-type p { margin: 0; color: var(--fg-2); font-size: var(--text-sm); line-height: var(--leading-normal); }
.ep-type__meta { font: 500 var(--text-xs) var(--font-mono); color: var(--fg-3); letter-spacing: 0.02em; }
.ep-type__foot { display: flex; justify-content: space-between; align-items: center; gap: var(--space-2); padding-top: var(--space-2); border-top: 1px dotted var(--border); }
.ep-how { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--space-4); margin: 0 0 var(--space-6); padding: 0; list-style: none; counter-reset: ep; }
.ep-how li { border-top: 3px solid var(--border); padding-top: var(--space-2); font-size: var(--text-sm); color: var(--fg-2); }
.ep-how b { display: block; color: var(--fg); font-size: var(--text-md); margin-bottom: 2px; }
.ep-hist { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
.ep-hist li { display: grid; grid-template-columns: 1fr auto; gap: 2px var(--space-3); padding: var(--space-2) 0; border-bottom: 1px dotted var(--border); font-size: var(--text-sm); }
.ep-hist a { font-weight: 600; }
.ep-hist .faint { grid-column: 1 / -1; font-size: var(--text-xs); }
.ep-play { display: grid; grid-template-columns: minmax(0, 1fr) 380px; gap: var(--space-6); align-items: start; }
.ep-play > * { min-width: 0; }
.ep-side { position: sticky; top: var(--space-4); display: grid; gap: var(--space-4); }
.ep-prompt { font-size: var(--text-lg); line-height: var(--leading-reading); max-width: var(--measure); }
.ep-prompt blockquote { margin: var(--space-4) 0; padding: var(--space-3) var(--space-4); border-left: 3px solid var(--accent); background: var(--surface); font-size: var(--text-md); }
.ep-prompt blockquote p { margin: 0; }
.ep-section { margin-top: var(--space-6); }
.ep-code { margin: 0; padding: var(--space-3); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-2); font: var(--text-sm)/1.5 var(--font-mono); overflow-x: auto; white-space: pre; }
.ep-dict { display: grid; gap: var(--space-3); }
.ep-dict details { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-2); padding: var(--space-2) var(--space-3); }
.ep-dict summary { cursor: pointer; font-weight: 600; }
.ep-dict table { margin-top: var(--space-2); }
.ep-run { display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: center; margin: var(--space-2) 0 var(--space-3); }
.ep-panels { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-5); }
.ep-section pre, .ep-prompt pre { overflow-x: auto; max-width: 100%; }
.ep-gran { display: flex; gap: var(--space-3); align-items: center; flex-wrap: wrap; margin-bottom: var(--space-3); }
.ep-panels > * { min-width: 0; }
.ep-answer { padding: var(--space-4); background: var(--surface); border: 1px solid var(--border-strong); border-radius: var(--radius-3); display: grid; gap: var(--space-3); }
.ep-answer h2 { margin: 0; font: 650 var(--text-md) var(--font-sans); }
.ep-options { display: grid; gap: var(--space-2); border: 0; margin: 0; padding: 0; }
.ep-options label { display: flex; gap: var(--space-2); align-items: flex-start; padding: var(--space-2) var(--space-3); border: 1px solid var(--border); border-radius: var(--radius-2); cursor: pointer; font-size: var(--text-sm); background: var(--bg); }
.ep-options label.on { border-color: var(--accent); background: var(--accent-soft); }
.ep-options input { margin-top: 3px; }
.ep-conf { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--space-2); border: 0; margin: 0; padding: 0; }
.ep-conf legend { font-size: var(--text-sm); font-weight: 600; margin-bottom: var(--space-2); }
.ep-conf label { display: grid; gap: 0; text-align: center; padding: var(--space-2) var(--space-1); border: 1px solid var(--border-strong); border-radius: var(--radius-2); cursor: pointer; background: var(--bg); }
.ep-conf label b { font: 650 var(--text-lg) var(--font-mono); }
.ep-conf label span { font-size: var(--text-xs); color: var(--fg-3); }
.ep-conf label.on { background: var(--fg); color: var(--bg); border-color: var(--fg); }
.ep-conf label.on span { color: var(--bg); opacity: 0.8; }
.ep-conf input, .ep-options input.vh { position: absolute; opacity: 0; width: 1px; height: 1px; }
.ep-conf label:has(input:focus-visible) { outline: 2px solid var(--focus); outline-offset: 1px; }
.ep-num { display: flex; align-items: center; gap: var(--space-2); }
.ep-num .input { font: 600 var(--text-lg) var(--font-mono); max-width: 12ch; }
.ep-verdict { padding: var(--space-4); border-radius: var(--radius-3); border: 1px solid; display: grid; gap: var(--space-2); }
.ep-verdict.is-good { background: var(--good-soft); border-color: var(--good); }
.ep-verdict.is-bad { background: var(--bad-soft); border-color: var(--bad); }
.ep-verdict__t { font: 700 var(--text-xl) var(--font-sans); margin: 0; }
.ep-verdict dl { margin: 0; }
.ep-timer { font: 500 var(--text-sm) var(--font-mono); color: var(--fg-3); }
.ep-timer.is-late { color: var(--warn); }
.ep-calib svg text { font: 500 12px var(--font-sans); fill: var(--fg-3); }
.ep-calib .ep-calib__diag { stroke: var(--border-strong); stroke-dasharray: 4 4; stroke-width: 1.5; }
.ep-calib .ep-calib__pt { fill: var(--series-1); stroke: var(--surface); stroke-width: 2; }
.ep-calib .ep-calib__pt:hover, .ep-calib .ep-calib__pt:focus { stroke: var(--fg); outline: none; }
.ep-calib { margin-top: var(--space-4) !important; }
.ep-calib .ep-calib__pt.is-thin { fill-opacity: .35; stroke-dasharray: 3 2; }
.ep-thin td { color: var(--fg-2); }
.ep-thin-note td { font-size: var(--text-xs); color: var(--fg-3); font-style: italic; padding-top: 0; border-top: 0; }
.ep-range-err { color: var(--bad); font-size: var(--text-xs); margin-top: 4px; }
.ep-calib .ep-calib__lbl { fill: var(--fg); font: 600 12px var(--font-mono); paint-order: stroke; stroke: var(--surface); stroke-width: 4px; stroke-linejoin: round; }
.ep-calib .ep-calib__zone { fill: var(--fg-3); font-size: 11px; }
.ep-stat { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3) var(--space-5); margin: var(--space-2) 0; }
.ep-stat div { display: grid; }
.ep-stat b { font: 650 var(--text-2xl) var(--font-mono); }
.ep-stat span { font-size: var(--text-xs); color: var(--fg-3); }
.ep-only-narrow { display: none; }
@media (max-width: 1100px) {
  .ep-only-narrow { display: block; margin-bottom: var(--space-5); }
  .ep-only-wide { display: none; }
  .ep-grid, .ep-play { grid-template-columns: minmax(0, 1fr); }
  .ep-side { position: static; }
}
@media (max-width: 640px) {
  .ep-how { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ep-prompt { font-size: var(--text-md); }
}`;

function Style() { return html`<style>${CSS}</style>`; }

const CONF = [[50, "pile ou face"], [70, "plutôt sûr"], [90, "presque certain"]];
const fmtSec = (s) => (s == null ? "—" : s < 60 ? `${s} s` : s >= 3600 ? `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`);
const fmtVal = (v, unit) => (typeof v === "number" ? `${fmtNum(v, Math.abs(v) >= 100 ? 0 : 2)}${unit ? " " + unit : ""}` : String(v ?? "—"));

/** Courbe de calibration : confiance déclarée (x) contre exactitude observée (y), diagonale de référence, n par point. */
const MIN_N = 5; // en dessous, un niveau de confiance ne permet aucune conclusion (même seuil que le serveur)

export function CalibrationChart({ cal, height = 260 }) {
  const [hover, setHover] = useState(null);
  const W = 340, H = height, m = { t: 14, r: 16, b: 40, l: 44 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const x = (c) => m.l + ((c - 40) / 60) * iw;
  const y = (r) => m.t + ih - (r / 100) * ih;
  const pts = (cal?.levels || []).filter((l) => l.n > 0);
  const maxN = Math.max(1, ...pts.map((p) => p.n));
  const rad = (n) => 5 + 7 * Math.sqrt(n / maxN);
  return html`<figure class="chart ep-calib" style="margin:0">
    <figcaption><p class="chart-title">Quand vous dites « 90 % », avez-vous raison 9 fois sur 10 ?</p>
      <p class="chart-sub">Chaque point : vos réponses à un niveau de confiance. Sur la diagonale, vous êtes calibré ; en dessous, trop confiant ; au-dessus, trop prudent.</p></figcaption>
    <div style="position:relative">
      <svg viewBox=${`0 0 ${W} ${H}`} width="100%" role="img" aria-label=${"Courbe de calibration : " + (pts.length ? pts.map((p) => `${p.confidence} % déclarés, ${fmtNum(p.rate, 0)} % justes sur ${p.n}`).join(" ; ") : "aucune réponse")}>
        <g class="grid">${[0, 25, 50, 75, 100].map((t) => html`<line x1=${m.l} x2=${m.l + iw} y1=${y(t)} y2=${y(t)} />`)}</g>
        <g class="axis">
          ${[0, 25, 50, 75, 100].map((t) => html`<text x=${m.l - 8} y=${y(t) + 4} text-anchor="end">${t} %</text>`)}
          ${[50, 70, 90].map((c) => html`<text x=${x(c)} y=${H - 22} text-anchor="middle">${c} %</text>`)}
          <text x=${m.l + iw / 2} y=${H - 4} text-anchor="middle">confiance déclarée</text>
        </g>
        <line class="baseline" x1=${m.l} x2=${m.l + iw} y1=${y(0)} y2=${y(0)} />
        <line class="ep-calib__diag" x1=${x(40)} y1=${y(40)} x2=${x(100)} y2=${y(100)} />
        <text class="ep-calib__zone" x=${x(97)} y=${y(12)} text-anchor="end">trop confiant</text>
        <text class="ep-calib__zone" x=${x(43)} y=${y(92)}>trop prudent</text>
        ${pts.length > 1 && html`<path d=${pts.map((p, i) => `${i ? "L" : "M"}${x(p.confidence)},${y(p.rate)}`).join("")} fill="none" stroke="var(--series-1)" stroke-width="2" />`}
        ${pts.map((p) => html`<g>
          <circle class=${"ep-calib__pt" + (p.n < MIN_N ? " is-thin" : "")} cx=${x(p.confidence)} cy=${y(p.rate)} r=${rad(p.n)} tabindex="0"
            onMouseEnter=${() => setHover(p)} onMouseLeave=${() => setHover(null)} onFocus=${() => setHover(p)} onBlur=${() => setHover(null)} />
          <text class="ep-calib__lbl" x=${x(p.confidence)} y=${p.rate >= 30 ? y(p.rate) + rad(p.n) + 14 : y(p.rate) - rad(p.n) - 6} text-anchor="middle">n=${p.n}${p.n < MIN_N ? " (peu)" : ""}</text>
        </g>`)}
      </svg>
      ${hover && html`<div class="tooltip" role="status" style=${{ left: "50%", top: "8px", transform: "translateX(-50%)" }}>
        <b>Confiance déclarée ${hover.confidence} %</b><div>${hover.correct} juste${hover.correct > 1 ? "s" : ""} sur ${hover.n} : <b>${fmtNum(hover.rate, 0)} %</b></div>${hover.n < MIN_N ? html`<div>Trop peu de réponses pour conclure.</div>` : ""}</div>`}
    </div>
    <table class="data-table" style="margin-top:8px"><caption class="visually-hidden">Calibration par niveau de confiance</caption>
      <thead><tr><th>confiance</th><th class="n">réponses</th><th class="n">justes</th><th class="n">taux observé</th></tr></thead>
      <tbody>${(cal?.levels || []).map((l) => html`<tr class=${l.n < MIN_N ? "ep-thin" : ""}><td>${l.confidence} %</td><td class="n">${l.n}</td><td class="n">${l.correct}</td><td class="n">${l.n ? fmtNum(l.rate, 0) + " %" : "—"}</td></tr>
        ${l.n < MIN_N ? html`<tr class="ep-thin-note"><td colspan="4">${l.n ? `Trop peu de réponses pour conclure (${l.n} sur ${MIN_N} minimum).` : "Aucune réponse à ce niveau."}</td></tr>` : ""}`)}</tbody>
    </table>
    <p class="faint" style="font-size:var(--text-xs);margin:6px 0 0">Point pâle et « (peu) » : moins de ${MIN_N} réponses à ce niveau, trop peu pour conclure.</p>
  </figure>`;
}

function CalibrationPanel({ cal }) {
  return html`<section class="panel panel--flat" aria-labelledby="cal-h">
    <div class="panel__head"><h2 id="cal-h">Votre calibration</h2></div>
    <div class="panel__body">
      <div class="ep-stat">
        <div><b>${cal.n}</b><span>réponses</span></div>
        <div><b>${cal.n ? fmtNum(cal.rate, 0) + " %" : "—"}</b><span>justes</span></div>
        <div><b>${cal.n ? fmtNum(cal.mean_confidence, 0) + " %" : "—"}</b><span>confiance moyenne</span></div>
        <div title="Score de Brier : moyenne de (confiance − résultat)². 0 = parfait ; 0,25 = toujours répondre 50 %."><b>${cal.brier == null ? "—" : fmtNum(cal.brier, 3)}</b><span>score de Brier</span></div>
      </div>
      <${Markdown} src=${cal.reading_md} className="prose prose--sans" />
      ${cal.n ? html`<${CalibrationChart} cal=${cal} />` : html`<p class="faint" style="font-size:var(--text-sm)">La courbe apparaît après votre première réponse.</p>`}
      <p class="faint" style="font-size:var(--text-xs)">La calibration est difficile à manipuler : répondre « 90 % » à tout ne la rend pas meilleure. <a href="/docs/05-data-analysis/calibration-et-enquetes-eclair.html">Pourquoi ?</a></p>
    </div>
  </section>`;
}

async function loadHome() {
  const [types, history, cal] = await Promise.all([api.episodeTypes(), api.episodeHistory(), api.episodeCalibration()]);
  return { types, history, cal };
}

function start(type, setBusy) {
  setBusy(type);
  return api.newEpisode(type).then((ep) => { location.hash = `#/eclair/${ep.id}`; })
    .catch((e) => { toast(e.message || "Impossible de créer l'épisode.", "bad"); setBusy(null); });
}

export function EpisodesHome() {
  const st = useAsync(loadHome, []);
  const [busy, setBusy] = useState(null);
  if (isMock()) return html`<div class="page"><${Style} /><${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Enquêtes éclair" }]} title="Enquêtes éclair" />
    <${Empty} title="Indisponible en mode maquette" body="Les enquêtes éclair sont générées par le serveur. Lancez l'application avec son API (bin/arena start)." /></div>`;
  return html`<div class="page page--wide">
    <${Style} />
    <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Enquêtes éclair" }]} eyebrow="Entraînement court · 10 à 25 minutes"
      title="Enquêtes éclair"
      why="Une situation, des données, une question précise. Vous répondez en déclarant votre confiance ; la plateforme connaît la réponse, vous la montre aussitôt avec le raisonnement, puis vous demande où vous avez déjà vu ce mécanisme au travail."
      next=${{ label: busy === "surprise" ? "Génération…" : "Enquête surprise", onClick: () => !busy && start("surprise", setBusy), hint: "Un type tiré au sort : vous ne savez pas quel piège vous attend." }} />
    <ol class="ep-how" aria-label="Déroulé d'une enquête">
      <li><b>1 · Lire</b>La situation et ce qu'on vous demande.</li>
      <li><b>2 · Explorer</b>SQL sur la base de l'épisode, ou séries du moteur école.</li>
      <li><b>3 · Répondre</b>Une valeur ou un choix, avec 50, 70 ou 90 % de confiance.</li>
      <li><b>4 · Comprendre</b>Correction, explication, question de transfert.</li>
    </ol>
    <${Async} state=${st}>${({ types, history, cal }) => {
      const open = history.items.filter((i) => !i.answered);
      const done = history.items.filter((i) => i.answered);
      return html`<div class="ep-grid">
        <div>
          ${open.length > 0 && html`<section class="panel" style="margin-bottom:var(--space-5)" aria-labelledby="open-h">
            <div class="panel__head"><h2 id="open-h">En cours (${open.length})</h2><span class="label">reprenez là où vous étiez</span></div>
            <div class="panel__body"><ul class="ep-hist">${open.slice(0, 4).map((i) => html`<li><a href=${`#/eclair/${i.id}`}>${i.title}</a><span class="tag tag--warn">sans réponse</span><span class="faint">${i.type_label} · ouverte le ${fmtDateTime(i.created_at)}</span></li>`)}</ul></div>
          </section>`}
          <div class="section-rule"><h2>Choisir un type d'enquête</h2></div>
          <p class="muted" style="margin-top:0">Chaque enquête est générée à la demande : paramètres et défauts sont tirés au sort, personne ne connaît la réponse avant vous.</p>
          <ul class="ep-types">${types.map((t) => html`<li><article class="ep-type">
            <div class="ep-type__meta">${t.duration_min} min · ${t.needs === "sql" ? "SQL" : "séries simulées"}</div>
            <h3>${t.label}</h3>
            <p>${t.summary}</p>
            <div class="ep-type__foot">
              <a href=${t.concept.href} class="faint" style="font-size:var(--text-xs)">${t.concept.label} ↗</a>
              <button class="btn btn--sm btn--primary" disabled=${!!busy} onClick=${() => start(t.id, setBusy)}>${busy === t.id ? "Génération…" : "Commencer"}</button>
            </div>
          </article></li>`)}</ul>
        </div>
        <aside style="display:grid;gap:var(--space-5)">
          <${CalibrationPanel} cal=${cal} />
          <section class="panel panel--flat" aria-labelledby="hist-h">
            <div class="panel__head"><h2 id="hist-h">Historique</h2><span class="label">${done.length} réponse${done.length > 1 ? "s" : ""}</span></div>
            <div class="panel__body">
              ${done.length ? html`<ul class="ep-hist">${done.slice(0, 12).map((i) => html`<li>
                <a href=${`#/eclair/${i.id}`}>${i.title}</a>
                <span class=${"tag tag--" + (i.correct ? "good" : "bad")}>${i.correct ? "juste" : "faux"} · ${i.confidence} %</span>
                <span class="faint">${i.type_label} · ${fmtDateTime(i.answered_at)} · ${fmtSec(i.elapsed_s)}${i.sql_count ? ` · ${i.sql_count} requête${i.sql_count > 1 ? "s" : ""}` : ""}</span>
              </li>`)}</ul>` : html`<p class="faint" style="margin:0">Aucune réponse pour l'instant.</p>`}
            </div>
          </section>
        </aside>
      </div>`;
    }}<//>
  </div>`;
}

// ---- jouer une instance ---------------------------------------------------------------------------

function Timer({ since, frozen }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { if (frozen != null) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, [frozen]);
  const s = frozen ?? Math.max(0, Math.floor((now - new Date(since).getTime()) / 1000));
  return html`<span class=${"ep-timer" + (s > 25 * 60 && frozen == null ? " is-late" : "")} title="Temps depuis l'ouverture de l'enquête">${frozen != null ? "durée " : ""}${fmtSec(s)}</span>`;
}

function Dictionary({ tables, onPick }) {
  return html`<div class="ep-dict">${tables.map((t) => html`<details>
    <summary><span class="mono">${t.name}</span> <span class="faint" style="font-weight:400">· ${t.rows.toLocaleString("fr-FR")} lignes · ${t.comment}</span></summary>
    <div class="table-wrap"><table class="data-table"><thead><tr><th>colonne</th><th>type</th><th>signification</th></tr></thead>
      <tbody>${t.columns.map((c) => html`<tr><td class="mono">${c.name}</td><td class="mono faint">${c.type.toLowerCase()}</td><td style="white-space:normal">${c.comment}</td></tr>`)}</tbody></table></div>
    <button class="btn btn--sm btn--ghost" onClick=${() => onPick(`SELECT *\nFROM ${t.name}\nLIMIT 50;`)}>Voir 50 lignes</button>
  </details>`)}</div>`;
}

function SqlExplore({ ep }) {
  const [sql, setSql] = useState(ep.data.starter_sql || "SHOW TABLES;");
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  const [running, setRunning] = useState(false);
  const run = async (text = sql) => {
    if (running || !text.trim()) return;
    setRunning(true); setErr(null);
    try { setRes(await api.episodeSql(ep.id, text)); } catch (e) { setErr(e); setRes(null); }
    setRunning(false);
  };
  const pick = (s) => { setSql(s); run(s); };
  return html`<div>
    ${ep.data.dashboard_sql && html`<div class="ep-section">
      <div class="section-rule"><h2>La requête du tableau de bord</h2></div>
      <pre class="ep-code" tabindex="0" aria-label="Requête du tableau de bord">${ep.data.dashboard_sql}</pre>
      <button class="btn btn--sm" style="margin-top:8px" onClick=${() => pick(ep.data.dashboard_sql)}>La charger dans l'éditeur et l'exécuter</button>
    </div>`}
    <div class="ep-section">
      <div class="section-rule"><h2>Explorer les données de l'épisode</h2></div>
      <p class="faint" style="font-size:var(--text-sm);margin-top:0">Base propre à cette enquête, en lecture seule (DuckDB). Ctrl+Entrée pour exécuter.</p>
      <${SqlEditor} value=${sql} onInput=${setSql} onRun=${() => run()} minRows=${7} label="Requête SQL de l'épisode" />
      <div class="ep-run">
        <button class="btn btn--primary" onClick=${() => run()} disabled=${running}>${running ? "Exécution…" : "Exécuter"} <span class="kbd-hint">Ctrl+Entrée</span></button>
        ${res && html`<span class="mono faint" aria-live="polite">${res.row_count.toLocaleString("fr-FR")} ligne${res.row_count > 1 ? "s" : ""} · ${res.elapsed_ms} ms${res.truncated ? " · tronqué" : ""}</span>`}
      </div>
      ${err && html`<div class="sql-error" role="alert"><div class="label" style="color:var(--bad)">La requête a échoué</div><pre>${err.message}</pre></div>`}
      ${res && (res.rows.length ? html`<${ResultTable} res=${res} key=${res.query_id} />` : html`<${Empty} compact title="Aucune ligne" body="La requête ne renvoie rien : un filtre trop strict ?" />`)}
    </div>
    <div class="ep-section">
      <div class="section-rule"><h2>Dictionnaire de données</h2></div>
      <${Dictionary} tables=${ep.data.tables} onPick=${pick} />
    </div>
  </div>`;
}

function DataTable({ t }) {
  return html`<div class="ep-section"><p class="chart-title">${t.title}</p>
    <div class="table-wrap"><table class="data-table"><thead><tr>${t.columns.map((c, i) => html`<th class=${i ? "n" : ""}>${c}</th>`)}</tr></thead>
      <tbody>${t.rows.map((r) => html`<tr>${r.map((v, i) => html`<td class=${typeof v === "number" ? "n" : ""}>${typeof v === "number" ? fmtNum(v, Math.abs(v) >= 100 ? 0 : 2) : v ?? "—"}</td>`)}</tr>`)}</tbody></table></div></div>`;
}

// Moyennes hebdomadaires (jours calendaires) : les dimanches sans activité rendent les séries journalières difficiles à lire.
function weekly(dates, values) {
  const out = { dates: [], values: [] };
  for (let i = 0; i < dates.length; i += 7) {
    const sl = values.slice(i, i + 7).filter((v) => v != null);
    out.dates.push(dates[i]);
    out.values.push(sl.length ? sl.reduce((a, b) => a + b, 0) / sl.length : null);
  }
  return out;
}

function SeriesExplore({ data }) {
  const [gran, setGran] = useState("semaine");
  const view = (p) => {
    if (gran === "jour") return { dates: data.dates, series: p.series.map((s, k) => ({ id: s.label + k, ...s })) };
    const ser = p.series.map((s, k) => { const w = weekly(data.dates, s.values); return { id: s.label + k, label: s.label, values: w.values, dates: w.dates }; });
    return { dates: ser[0]?.dates || [], series: ser };
  };
  return html`<div>
    <div class="ep-section">
      <div class="section-rule"><h2>Les séries (moteur école)</h2></div>
      <div class="ep-gran"><div class="segmented" role="radiogroup" aria-label="Pas de temps des graphiques">
        ${[["semaine", "Moyennes par semaine"], ["jour", "Valeurs par jour"]].map(([v, l]) => html`<label class=${gran === v ? "on" : ""}><input type="radio" name="ep-gran" checked=${gran === v} onChange=${() => setGran(v)} />${l}</label>`)}
      </div><span class="faint" style="font-size:var(--text-xs)">${gran === "semaine" ? "Chaque point : moyenne des 7 jours de la semaine (dimanches compris)." : "Les dimanches, sans préparation, font des creux : regardez les tendances, pas les pics."}</span></div>
      <div class="ep-panels">${data.panels.map((p) => { const v = view(p); return html`<${LineChart} key=${gran + p.title} dates=${v.dates} series=${v.series} unit=${p.unit} title=${p.title} height=${220} digits=${p.digits} note=${p.note} />`; })}</div>
    </div>
    ${(data.tables || []).map((t) => html`<${DataTable} t=${t} />`)}
  </div>`;
}

function AnswerForm({ ep, onDone }) {
  const q = ep.question;
  const [value, setValue] = useState(q.kind === "multi" ? [] : "");
  const [conf, setConf] = useState(null);
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState(null);
  const num = q.kind === "numeric" && String(value).trim() ? Number(String(value).replace(/[\s\u00a0\u202f%]/g, "").replace(",", ".")) : null;
  const lo = q.min ?? (q.unit === "%" ? 0 : null), hi = q.max ?? (q.unit === "%" ? 100 : null);
  const rangeErr = num == null ? null : !Number.isFinite(num) ? "Ce n'est pas un nombre."
    : (lo != null && num < lo) || (hi != null && num > hi) ? `Hors de la plage plausible : entre ${fmtNum(lo ?? -Infinity, 0)} et ${fmtNum(hi ?? Infinity, 0)} ${q.unit}. Vérifiez l'unité.` : null;
  const ready = conf && (q.kind === "multi" ? value.length : String(value).trim()) && !rangeErr;
  const submit = async (e) => {
    e.preventDefault();
    if (!ready || sending) return;
    setSending(true); setErr(null);
    try { onDone(await api.answerEpisode(ep.id, value, conf)); } catch (x) { setErr(x); }
    setSending(false);
  };
  return html`<form class="ep-answer" onSubmit=${submit} aria-labelledby="ans-h">
    <h2 id="ans-h">Votre réponse</h2>
    <div class="faint" style="font-size:var(--text-sm);margin-top:-6px">${q.label}</div>
    ${q.kind === "numeric" ? html`<label class="ep-num"><span class="visually-hidden">${q.label}</span>
        <input class="input" inputmode="decimal" placeholder=${q.placeholder || ""} value=${value} aria-invalid=${rangeErr ? "true" : undefined} aria-describedby="ep-range" onInput=${(e) => setValue(e.currentTarget.value)} />
        <span class="muted">${q.unit}</span></label>
        ${rangeErr && html`<div class="ep-range-err" id="ep-range" role="alert">${rangeErr}</div>`}
        <div class="faint" style="font-size:var(--text-xs)">Tolérance : ±${q.tolerance_kind === "rel" ? fmtNum(q.tolerance * 100, 0) + " %" : fmtNum(q.tolerance, 2) + " " + (q.unit === "%" ? "point" : q.unit)}${lo != null && hi != null ? ` · plage : ${fmtNum(lo, 0)} à ${fmtNum(hi, 0)}` : ""}. Virgule ou point acceptés.</div>`
      : html`<fieldset class="ep-options"><legend class="visually-hidden">${q.label}</legend>
        ${q.options.map((o) => { const on = q.kind === "multi" ? value.includes(o.id) : value === o.id; return html`<label class=${on ? "on" : ""}>
          <input type=${q.kind === "multi" ? "checkbox" : "radio"} name="ep-opt" checked=${on}
            onChange=${() => setValue(q.kind === "multi" ? (on ? value.filter((x) => x !== o.id) : [...value, o.id]) : o.id)} />${o.label}</label>`; })}
      </fieldset>`}
    <fieldset class="ep-conf"><legend>Votre confiance</legend>
      ${CONF.map(([c, l]) => html`<label class=${conf === c ? "on" : ""}><input type="radio" name="ep-conf" checked=${conf === c} onChange=${() => setConf(c)} /><b>${c} %</b><span>${l}</span></label>`)}
    </fieldset>
    <p class="faint" style="font-size:var(--text-xs);margin:0">Choisissez la probabilité que votre réponse soit juste. Réponse définitive : seule la première compte.</p>
    ${err && html`<div class="sql-error" role="alert"><pre>${err.message}</pre></div>`}
    <button class="btn btn--primary btn--lg" disabled=${!ready || sending}>${sending ? "Vérification…" : "Répondre et voir la correction"}</button>
    ${!ready && html`<p class="faint" style="font-size:var(--text-xs);margin:0">${rangeErr ? "Corrigez la valeur avant de répondre." : !conf ? "Il manque votre niveau de confiance." : "Il manque votre réponse."}</p>`}
  </form>`;
}

function Verdict({ ep, r }) {
  const q = ep.question;
  const lbl = (v) => (q.kind === "choice" ? (q.options.find((o) => o.id === v)?.label ?? v) : fmtVal(v, q.unit));
  return html`<section class=${"ep-verdict " + (r.correct ? "is-good" : "is-bad")} aria-live="polite">
    <p class="ep-verdict__t">${r.correct ? "Juste." : "Pas cette fois."}</p>
    <dl class="kv">
      <dt>Votre réponse</dt><dd class="mono">${lbl(r.value)}</dd>
      <dt>Attendu</dt><dd class="mono"><b>${lbl(r.expected)}</b></dd>
      <dt>Confiance</dt><dd>${r.confidence} %</dd>
      <dt>Durée</dt><dd>${fmtSec(r.elapsed_s)}</dd>
    </dl>
    <p style="margin:0;font-size:var(--text-sm)">${r.correct ? (r.confidence === 50 ? "Vous aviez raison en doutant beaucoup : votre intuition était peut-être meilleure que vous ne le pensiez." : "Confirmé par la vérité de l'épisode.")
      : r.confidence === 90 ? "Vous étiez presque certain : c'est l'erreur la plus instructive. Lisez l'explication avant de relancer." : "Lisez l'explication : quel indice vous a manqué ?"}</p>
  </section>`;
}

function Debrief({ ep, r, onAgain, busy }) {
  return html`<div>
    <div class="ep-section"><div class="section-rule"><h2>L'explication</h2></div>
      <${Markdown} src=${r.explanation_md} className="prose prose--sans" /></div>
    ${r.reveal && r.reveal.panels && html`<div class="ep-section"><div class="section-rule"><h2>Ce que le moteur a répondu</h2></div>
      ${r.reveal.panels.map((p) => html`<${LineChart} dates=${r.reveal.dates} series=${p.series.map((s, k) => ({ id: s.label + k, ...s }))} unit=${p.unit} title=${p.title} height=${240} />`)}</div>`}
    <div class="ep-section"><div class="callout callout-exercice" data-title="Question de transfert"><${Markdown} src=${r.transfer_question_md} className="prose prose--sans" />
      <p class="faint" style="font-size:var(--text-sm);margin:8px 0 0">Prenez deux minutes pour y répondre par écrit, hors de la plateforme : c'est le pont vers votre travail réel.</p></div></div>
    <div class="ep-section" style="display:flex;flex-wrap:wrap;gap:8px">
      <button class="btn btn--primary" disabled=${busy} onClick=${() => onAgain(ep.type)}>Une autre enquête « ${ep.type_label} »</button>
      <button class="btn" disabled=${busy} onClick=${() => onAgain("surprise")}>Enquête surprise</button>
      <a class="btn btn--ghost" href="#/eclair">Voir ma calibration</a>
      ${r.concept && html`<a class="btn btn--ghost" href=${r.concept.href}>Comprendre : ${r.concept.label} ↗</a>`}
    </div>
  </div>`;
}

export function EpisodePlay({ id }) {
  const st = useAsync(() => api.episode(id), [id]);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setResult(null), [id]);
  const again = (t) => start(t, (v) => setBusy(!!v));
  return html`<div class="page page--wide"><${Style} />
    <${Async} state=${st} errorTitle="Enquête introuvable">${(ep) => {
      const r = result || ep.result;
      const step = r ? 4 : 2;
      return html`
        <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Enquêtes éclair", href: "#/eclair" }, { label: ep.type_label }]}
          eyebrow=${html`${ep.type_label} · ${ep.duration_min} min visées · <${Timer} since=${ep.created_at} frozen=${r ? r.elapsed_s : null} />`}
          title=${ep.title}
          why=${r ? "La correction est ci-dessous : lisez le raisonnement, puis la question de transfert." : "Lisez la situation, explorez les données, puis répondez dans le cadre « Votre réponse » en déclarant votre confiance."} />
        <ol class="stepper" style="grid-template-columns:repeat(4,minmax(0,1fr))" aria-label="Étapes de l'enquête">
          ${["Lire", "Explorer", "Répondre", "Comprendre"].map((l, i) => html`<li class=${"stepper__item " + (i + 1 < step || r ? "is-complet" : i + 1 === step ? "is-current" : "")}>
            <button type="button" tabindex="-1" aria-current=${i + 1 === step ? "step" : undefined}><span class="stepper__n mono">${i + 1}</span><span class="stepper__label">${l}</span>
            <span class="stepper__state">${i + 1 < step || r ? "fait" : i + 1 === step ? "maintenant" : "ensuite"}</span></button></li>`)}
        </ol>
        <div class="ep-play">
          <div>
            ${r && html`<div class="ep-only-narrow"><${Verdict} ep=${ep} r=${r} /></div>`}
            <div class="ep-prompt"><${Markdown} src=${ep.prompt_md} className="prose" /></div>
            ${r && html`<${Debrief} ep=${ep} r=${r} onAgain=${again} busy=${busy} />`}
            ${ep.data.kind === "sql" ? html`<${SqlExplore} key=${"sql-" + ep.id} ep=${ep} />` : html`<${SeriesExplore} key=${"ser-" + ep.id} data=${ep.data} />`}
          </div>
          <aside class="ep-side" aria-label="Réponse">
            ${r ? html`<div class="ep-only-wide"><${Verdict} ep=${ep} r=${r} /></div>` : html`<${AnswerForm} key=${"ans-" + ep.id} ep=${ep} onDone=${(x) => { setResult(x); window.scrollTo({ top: 0, behavior: "smooth" }); }} />`}
            <p class="faint" style="font-size:var(--text-xs);margin:0">Concept : <a href=${ep.concept.href}>${ep.concept.label} ↗</a></p>
          </aside>
        </div>`;
    }}<//>
  </div>`;
}
