// Explorateur SQL : éditeur coloré, Ctrl+Entrée, historique, requêtes sauvegardées, résultats paginés,
// export CSV, graphique automatique (colonne date/ordonnée + colonnes numériques).
import { html } from "../lib/h.js";
import { useState, useMemo, useRef } from "preact/hooks";
import { api } from "../api.js";
import { SqlEditor } from "../lib/sql.js";
import { LineChart, BarChart, autoChartSpec, fmtNum } from "../lib/charts.js";
import { useAsync, toast, download, toCSV, Empty } from "../ui.js";

const PAGE = 100;
const isNumType = (t) => /INT|DOUBLE|DECIMAL|FLOAT|REAL|NUMERIC/i.test(t || "");

function fmtCell(v, t) {
  if (v == null) return null;
  if (typeof v === "number") return isNumType(t) && !/INT/i.test(t || "") ? v.toLocaleString("fr-FR", { maximumFractionDigits: 4 }) : v.toLocaleString("fr-FR");
  if (typeof v === "boolean") return v ? "vrai" : "faux";
  if (/TIMESTAMP/i.test(t || "") && typeof v === "string") return v.replace("T", " ").replace(/(\.\d+)?(Z|[+-]00:?00)?$/, "");
  return String(v);
}

export function ResultTable({ res }) {
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(res.rows.length / PAGE));
  const rows = res.rows.slice(page * PAGE, page * PAGE + PAGE);
  return html`<div>
    <div class="table-wrap results__table" tabindex="0" aria-label="Résultats de la requête">
      <table class="data-table">
        <thead><tr><th class="rownum">#</th>${res.columns.map((c, i) => html`<th class=${isNumType(res.types?.[i]) ? "n" : ""}>${c}<span class="type">${(res.types?.[i] || "").toLowerCase()}</span></th>`)}</tr></thead>
        <tbody>${rows.map((r, ri) => html`<tr><td class="rownum">${page * PAGE + ri + 1}</td>${r.map((v, i) => { const f = fmtCell(v, res.types?.[i]); return f == null ? html`<td class="null">NULL</td>` : html`<td class=${typeof v === "number" ? "n" : ""} title=${f.length > 40 ? f : undefined}>${f}</td>`; })}</tr>`)}</tbody>
      </table>
    </div>
    ${rows.length > 15 && html`<p class="faint results__more">${rows.length.toLocaleString("fr-FR")} lignes ${pages > 1 ? "sur cette page" : "au total"} : faites défiler le tableau pour tout voir (l'en-tête reste visible).</p>`}
    ${pages > 1 && html`<nav class="pager" aria-label="Pagination des résultats">
      <button class="btn btn--sm" disabled=${page === 0} onClick=${() => setPage(page - 1)}>Précédent</button>
      <span class="mono faint">lignes ${page * PAGE + 1}–${Math.min(res.rows.length, (page + 1) * PAGE)} sur ${res.rows.length.toLocaleString("fr-FR")}</span>
      <button class="btn btn--sm" disabled=${page >= pages - 1} onClick=${() => setPage(page + 1)}>Suivant</button>
    </nav>`}
  </div>`;
}

export function SqlExplorer({ run, runId, reloadRun, sql, setSql, go }) {
  const [res, setRes] = useState(null);
  const [error, setError] = useState(null);
  const [running, setRunning] = useState(false);
  const [view, setView] = useState("table");
  const [saveName, setSaveName] = useState("");
  const [showSave, setShowSave] = useState(false);
  const schema = useAsync(() => api.schema(), []);
  const locked = run.status === "submitted";
  const spec = useMemo(() => autoChartSpec(res), [res]);

  const exec = async (name) => {
    if (running || !sql.trim()) return;
    setRunning(true); setError(null);
    try {
      const r = await api.query(sql, locked ? undefined : runId, name);
      setRes(r);
      setView("table");
      if (name) toast(`Requête sauvegardée : « ${name} ».`);
      reloadRun();
    } catch (e) {
      setError(e); setRes(null);
    }
    setRunning(false);
  };
  const save = (e) => { e.preventDefault(); if (!saveName.trim()) return; exec(saveName.trim()); setShowSave(false); setSaveName(""); };
  const history = [...(run.queries || [])].sort((x, y) => String(y.created_at || "").localeCompare(String(x.created_at || "")));
  const saved = history.filter((q) => q.saved_as);
  const tables = (schema.data?.schemas || []).flatMap((s) => s.tables.map((t) => `${s.name}.${t.name}`));

  return html`<div class="sql">
    <div class="sql__top">
      <div class="sql__editor">
        <${SqlEditor} value=${sql} onInput=${setSql} onRun=${() => exec()} />
        <div class="sql__toolbar">
          <button class="btn btn--primary" onClick=${() => exec()} disabled=${running}>${running ? "Exécution…" : "Exécuter"} <span class="kbd-hint">Ctrl+Entrée</span></button>
          ${!locked && (showSave
            ? html`<form class="sql__save" onSubmit=${save}><label class="visually-hidden" for="save-name">Nom de la requête</label><input id="save-name" class="input" placeholder="Nom de la requête (ex. volume mensuel)" value=${saveName} onInput=${(e) => setSaveName(e.currentTarget.value)} autofocus /><button class="btn">Exécuter et sauvegarder</button><button type="button" class="btn btn--ghost" onClick=${() => setShowSave(false)}>Annuler</button></form>`
            : html`<button class="btn" onClick=${() => setShowSave(true)}>Sauvegarder…</button>`)}
          <span class="sql__status mono" aria-live="polite">
            ${res && html`${res.row_count.toLocaleString("fr-FR")} ligne${res.row_count > 1 ? "s" : ""} · ${res.elapsed_ms} ms${res.query_id ? html` · <span class="tag">${res.query_id}</span>` : ""}`}
          </span>
        </div>
      </div>
      <aside class="sql__side">
        <details open>
          <summary class="label">Requêtes sauvegardées (${saved.length})</summary>
          ${saved.length ? html`<ul class="sql__saved">${saved.map((q) => html`<li><button class="linkish" onClick=${() => setSql(q.sql)}>${q.saved_as}</button> <span class="faint mono">${q.query_id}</span></li>`)}</ul>` : html`<p class="faint">Sauvegardez les requêtes qui prouvent quelque chose : vous les citerez dans le livrable.</p>`}
        </details>
        <details>
          <summary class="label">Historique (${history.length})</summary>
          <ul class="sql__history">${history.slice(0, 25).map((q) => html`<li><button class="linkish mono" title=${q.sql} onClick=${() => setSql(q.sql)}>${q.sql.replace(/--.*$/gm, "").replace(/\s+/g, " ").trim().slice(0, 60)}</button></li>`)}</ul>
        </details>
        <details>
          <summary class="label">Tables (${tables.length})</summary>
          <ul class="sql__tables">${tables.map((t) => html`<li><button class="linkish mono" onClick=${() => setSql(`SELECT *\nFROM ${t}\nLIMIT 100;`)}>${t}</button></li>`)}</ul>
          <button class="btn btn--sm btn--ghost" onClick=${() => go("donnees")}>Dictionnaire complet</button>
        </details>
      </aside>
    </div>

    <section class="results" aria-label="Résultats">
      ${error && html`<div class="sql-error" role="alert">
        <div class="label" style="color:var(--bad)">La requête a échoué</div>
        <pre>${error.message}</pre>
        <p class="faint">Vérifiez les noms de tables (schéma.table) et de colonnes dans les sources de données. Le moteur est DuckDB.</p>
      </div>`}
      ${!error && !res && html`<${Empty} compact title="Aucun résultat pour l'instant" body="Écrivez une requête puis appuyez sur Ctrl+Entrée. Astuce : commencez par regarder quelques lignes (LIMIT 100) avant d'agréger." />`}
      ${res && html`
        ${res.truncated && html`<div class="callout callout-attention" style="margin-bottom:12px">Résultat tronqué à ${res.row_count.toLocaleString("fr-FR")} lignes : agrégez ou filtrez pour tout voir.</div>`}
        <div class="results__bar">
          <div class="tabs" role="tablist">
            <button class="tab" role="tab" aria-selected=${view === "table"} onClick=${() => setView("table")}>Tableau</button>
            <button class="tab" role="tab" aria-selected=${view === "chart"} disabled=${!spec} title=${spec ? "" : "Pas de colonne date ou de mesure numérique détectée"} onClick=${() => setView("chart")}>Graphique${spec ? "" : " (indisponible)"}</button>
          </div>
          <button class="btn btn--sm" onClick=${() => download(`${res.query_id || "resultat"}.csv`, toCSV(res.columns, res.rows))} disabled=${!res.rows.length}>Exporter en CSV</button>
        </div>
        ${res.rows.length === 0 ? html`<${Empty} compact title="La requête ne renvoie aucune ligne" body="Un filtre trop strict ? Vérifiez les valeurs possibles avec SELECT DISTINCT." />`
          : view === "chart" && spec ? html`<div class="results__chart">
              ${spec.kind === "line" ? html`<${LineChart} dates=${spec.dates} series=${spec.series} title=${spec.series.map((s) => s.label).join(", ") + " selon " + spec.x} sub="Graphique automatique : vérifiez que l'axe et l'agrégation ont un sens avant d'en tirer une conclusion." />`
                : html`<${BarChart} items=${spec.items} title=${spec.measure} />`}
            </div>`
          : html`<${ResultTable} res=${res} key=${res.query_id} />`}
      `}
    </section>
  </div>`;
}
