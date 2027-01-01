// Composants d'interface partagés par tous les écrans.
import { html, render } from "./lib/h.js";
import { useState, useEffect, useCallback, useRef } from "preact/hooks";
import { md } from "./lib/md.js";

export const SKILLS = {
  business: "Compréhension métier", sql: "SQL", data_quality: "Qualité des données", kpi: "Indicateurs",
  investigation: "Investigation", root_cause: "Analyse des causes", systems: "Pensée systémique",
  decision: "Décision", communication: "Communication", modeling: "Modélisation",
};

/** Chargement asynchrone avec états explicites. */
export function useAsync(fn, deps = []) {
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const alive = useRef(true);
  const run = useCallback(async () => {
    setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const data = await fn();
      if (alive.current) setState({ loading: false, data, error: null });
    } catch (error) {
      if (alive.current) setState({ loading: false, data: null, error });
    }
  }, deps);
  useEffect(() => { alive.current = true; run(); return () => { alive.current = false; }; }, [run]);
  return { ...state, reload: run, setData: (d) => setState((s) => ({ ...s, data: typeof d === "function" ? d(s.data) : d })) };
}

export function useLocal(key, initial) {
  const [v, setV] = useState(() => { try { const s = localStorage.getItem(key); return s == null ? initial : JSON.parse(s); } catch { return initial; } });
  useEffect(() => { try { localStorage.setItem(key, JSON.stringify(v)); } catch {} }, [key, v]);
  return [v, setV];
}

/** En-tête d'écran : où je suis (fil d'Ariane), ce que je regarde (titre), pourquoi (chapeau), prochaine action. */
export function PageHeader({ crumbs = [], title, why, next, children, eyebrow }) {
  return html`
    <header class="page-header">
      <nav class="crumbs" aria-label="Fil d'Ariane">
        <ol>${crumbs.map((c, i) => html`<li>${c.href && i < crumbs.length - 1 ? html`<a href=${c.href}>${c.label}</a>` : html`<span aria-current=${i === crumbs.length - 1 ? "page" : undefined}>${c.label}</span>`}</li>`)}</ol>
      </nav>
      <div class="page-header__row">
        <div class="page-header__text">
          ${eyebrow && html`<div class="eyebrow">${eyebrow}</div>`}
          <h1>${title}</h1>
          ${why && html`<p class="page-header__why">${why}</p>`}
        </div>
        ${next && html`<div class="page-header__next">
          <div class="label">Prochaine action</div>
          ${next.href ? html`<a class="btn btn--primary" href=${next.href}>${next.label} <span aria-hidden="true">→</span></a>`
            : html`<button class="btn btn--primary" onClick=${next.onClick}>${next.label} <span aria-hidden="true">→</span></button>`}
          ${next.hint && html`<div class="faint" style="font-size:var(--text-xs);margin-top:6px;max-width:28ch">${next.hint}</div>`}
        </div>`}
      </div>
      ${children}
    </header>`;
}

export function Loading({ lines = 4, label = "Chargement…" }) {
  return html`<div class="loading" role="status" aria-live="polite">
    <span class="visually-hidden">${label}</span>
    ${Array.from({ length: lines }, (_, i) => html`<div class="skeleton" style=${{ height: i === 0 ? "28px" : "14px", width: i === 0 ? "40%" : `${90 - i * 12}%`, marginBottom: "12px" }}></div>`)}
  </div>`;
}

export function Empty({ title, body, action, compact }) {
  return html`<div class=${"state" + (compact ? " state--compact" : "")}>
    <div class="state__title">${title}</div>
    ${body && html`<p class="state__body">${body}</p>`}
    ${action && (action.href ? html`<a class="btn" href=${action.href}>${action.label}</a>` : html`<button class="btn" onClick=${action.onClick}>${action.label}</button>`)}
  </div>`;
}

export function ErrorState({ error, retry, title = "Impossible de charger cette page" }) {
  const msg = error?.status === 0 ? error.message
    : error?.status === 404 ? "La ressource demandée n'existe pas (ou plus)."
    : error?.status === 403 ? (error.message || "Accès refusé.")
    : error?.message || String(error);
  return html`<div class="state state--error" role="alert">
    <div class="state__title">${title}</div>
    <p class="state__body">${msg}</p>
    ${retry && html`<button class="btn" onClick=${retry}>Réessayer</button>`}
  </div>`;
}

/** Garde de chargement : rend children(data) quand prêt. */
export function Async({ state, children, lines, errorTitle }) {
  if (state.loading && !state.data) return html`<${Loading} lines=${lines} />`;
  if (state.error) return html`<${ErrorState} error=${state.error} retry=${state.reload} title=${errorTitle} />`;
  return children(state.data);
}

export function Markdown({ src, className = "prose" }) {
  return html`<div class=${className} dangerouslySetInnerHTML=${{ __html: md(src) }}></div>`;
}

export function Difficulty({ level = 1 }) {
  return html`<span class="difficulty" title=${`Difficulté ${level} sur 5`}>
    <span aria-hidden="true">${Array.from({ length: 5 }, (_, i) => html`<i class=${i < level ? "on" : ""}></i>`)}</span>
    <span class="visually-hidden">Difficulté ${level} sur 5</span><span class="difficulty__txt">${level}/5</span>
  </span>`;
}

export function NatureTag({ nature }) {
  return nature === "self"
    ? html`<span class="tag tag--self" title="Auto-évaluation guidée : jugement humain, non vérifié par la plateforme">auto-évaluation</span>`
    : html`<span class="tag tag--auto" title="Vérifié automatiquement par la plateforme">vérifié</span>`;
}

/** Accord en nombre : plural(1, "requête") → « 1 requête », plural(2, "requête") → « 2 requêtes » (0 et 1 au singulier). */
export const plural = (n, sing, plur = sing + "s") => `${typeof n === "number" ? n.toLocaleString("fr-FR") : n} ${Math.abs(Number(n)) >= 2 ? plur : sing}`;
export const fmtDuration = (min) => (min >= 60 ? `${Math.floor(min / 60)} h${min % 60 ? String(min % 60).padStart(2, "0") : ""}` : `${min} min`);
export const fmtDate = (s) => { if (!s) return ""; const d = new Date(s); return Number.isNaN(+d) ? s : d.toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }); };
export const fmtDateTime = (s) => { if (!s) return ""; const d = new Date(s); return Number.isNaN(+d) ? s : d.toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); };

// ---------- Notifications ----------
let zone;
export function toast(msg, kind = "") {
  if (!zone) { zone = document.createElement("div"); zone.className = "toast-zone"; zone.setAttribute("aria-live", "polite"); document.body.appendChild(zone); }
  const el = document.createElement("div");
  el.className = "toast" + (kind ? " toast--" + kind : "");
  el.textContent = msg;
  zone.appendChild(el);
  setTimeout(() => el.remove(), 3600);
}

/** Téléchargement d'un texte en fichier (export CSV, livrable). */
export function download(filename, text, type = "text/csv;charset=utf-8") {
  const blob = new Blob([text], { type });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 100);
}

export function toCSV(columns, rows) {
  const cell = (v) => { if (v == null) return ""; const s = String(v); return /[",;\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return [columns.map(cell).join(","), ...rows.map((r) => r.map(cell).join(","))].join("\n");
}
