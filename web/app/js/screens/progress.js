// Progression : carte des compétences honnête. Une compétence n'existe sur la carte que par ses preuves datées.
import { html } from "../lib/h.js";
import { useState } from "preact/hooks";
import { api } from "../api.js";
import { PageHeader, Async, useAsync, SKILLS, fmtDate, Empty } from "../ui.js";

const FAMILIES = [
  ["Comprendre", ["business", "systems"]],
  ["Explorer", ["sql", "data_quality", "modeling"]],
  ["Raisonner", ["kpi", "investigation", "root_cause"]],
  ["Agir", ["decision", "communication"]],
];

function state(ev) {
  if (!ev.length) return ["aucune preuve", "none"];
  if (ev.some((e) => e.nature === "auto")) return ["preuve vérifiée", "auto"];
  return ["auto-évaluée seulement", "self"];
}

export function Progress() {
  const st = useAsync(() => api.progressFull(), []);
  const [open, setOpen] = useState(null);
  return html`<div class="page">
    <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Progression" }]} eyebrow="Progression" title="Carte des compétences"
      why="Chaque case ne se remplit que par des preuves : un résultat vérifié par la plateforme, ou une auto-évaluation signalée comme telle. Les tentatives d'entraînement n'y figurent pas." />
    <${Async} state=${st}>${(p) => {
      const byId = Object.fromEntries((p.skills || []).map((s) => [s.id, s]));
      const sel = open && byId[open];
      return html`
        <div class="skillmap" role="list">
          ${FAMILIES.map(([fam, ids]) => html`<div class="skillmap__family" role="listitem">
            <div class="label">${fam}</div>
            <ul>${ids.map((id) => { const s = byId[id] || { id, evidence: [] }; const ev = s.evidence || []; const [lbl, k] = state(ev); const last = ev.map((e) => e.date).sort().pop();
              return html`<li><button class=${"skill skill--" + k + (open === id ? " on" : "")} aria-pressed=${open === id} onClick=${() => setOpen(open === id ? null : id)}>
                <span class="skill__name">${SKILLS[id] || s.label}</span>
                <span class="skill__state">${lbl}</span>
                <span class="skill__meta num">${ev.length ? `${ev.length} preuve${ev.length > 1 ? "s" : ""} · ${fmtDate(last)}${s.level_auto != null ? ` · niveau ${Math.round(s.level_auto * 100)} %` : ""}` : "—"}</span>
              </button></li>`; })}</ul>
          </div>`)}
        </div>
        <div class="skill-legend faint"><span><i class="sw sw--auto"></i>preuve vérifiée par la plateforme</span><span><i class="sw sw--self"></i>auto-évaluation seulement</span><span><i class="sw sw--none"></i>aucune preuve : rien n'est supposé</span></div>

        ${sel && html`<section class="panel" style="margin-top:24px" aria-live="polite">
          <div class="panel__head"><h2>${SKILLS[sel.id] || sel.label} — preuves</h2><button class="btn btn--ghost btn--sm" onClick=${() => setOpen(null)}>Fermer</button></div>
          <div class="panel__body">${(sel.evidence || []).length ? html`<ul class="evidence">${sel.evidence.map((e) => html`<li><span class="mono faint">${e.date}</span> <span class=${"tag tag--" + (e.nature === "self" ? "self" : "auto")}>${e.nature === "self" ? "auto-évaluation" : "vérifié"}</span> ${e.label} ${e.run_id && html`<a href=${`#/evaluation/${e.run_id}`}>voir l'évaluation</a>`}</li>`)}</ul>`
            : html`<p class="muted">Aucune preuve pour l'instant. Cette compétence n'est pas « faible » : elle n'a simplement pas encore été observée.</p>`}</div>
        </section>`}

        <div class="section-rule"><h2>Historique des tentatives</h2></div>
        ${(p.history || []).length === 0 ? html`<${Empty} compact title="Aucune mission soumise" body="La carte se remplira à votre première soumission." action=${{ label: "Voir les missions", href: "#/missions" }} />`
          : html`<div class="table-wrap"><table class="data-table"><thead><tr><th>date</th><th>mission</th><th>mode</th><th class="n">score vérifié</th><th></th></tr></thead>
            <tbody>${p.history.map((h) => html`<tr><td class="mono">${h.date}</td><td>${h.title || h.mission_id}</td><td>${h.mode === "training" ? html`<span class="tag">entraînement</span>` : html`<span class="tag tag--accent">évaluée</span>`}</td><td class="n">${h.auto_score ?? "—"}</td><td><a href=${`#/evaluation/${h.run_id}`}>évaluation</a></td></tr>`)}</tbody></table></div>`}

        <div class="section-rule"><h2>À travailler ensuite</h2></div>
        <ol class="recs">${(p.recommendations || []).map((r) => html`<li><a href=${r.href || "#/"}>${r.title}</a><p>${r.why}</p></li>`)}</ol>`;
    }}<//>
  </div>`;
}
