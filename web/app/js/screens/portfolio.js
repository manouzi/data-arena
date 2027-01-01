// Portfolio : les missions soumises, chacune exportable en rapport HTML autonome.
import { html } from "../lib/h.js";
import { api, isMock } from "../api.js";
import { PageHeader, Async, useAsync, Empty, download, toast, fmtDate } from "../ui.js";
import { md, escapeHtml } from "../lib/md.js";

// Rapport autonome généré côté navigateur (utilisé en maquette ; l'API fournit /api/runs/{id}/report.html).
function localReport(ev, title) {
  const rows = ev.sections.map((s) => `<h2>${escapeHtml(s.title)} <small>(${s.nature === "self" ? "auto-évaluation" : "vérifié"})</small></h2><p>${s.max ? `${s.score} / ${s.max}` : "non noté"}</p><ul>${(s.items || []).map((i) => `<li><b>${escapeHtml(i.label)}</b> — ${escapeHtml(i.status)}<div>${md(i.detail_md)}</div></li>`).join("")}</ul>`).join("");
  const memo = ev.deliverable?.memo_md ? `<h2>Mémo remis à la direction</h2>${md(ev.deliverable.memo_md)}` : "";
  return `<!DOCTYPE html><html lang="fr"><meta charset="utf-8"><title>${escapeHtml(title)} — rapport</title>
<style>body{font:18px/1.6 Georgia,serif;max-width:760px;margin:48px auto;padding:0 24px;color:#1B2430;background:#FBFAF6}h1{font-size:34px;line-height:1.15}h2{font-size:22px;margin-top:32px;border-top:1px solid #D9D1C1;padding-top:16px}small{font:12px monospace;color:#5A626D}li{margin:8px 0}</style>
<p style="font:12px monospace;letter-spacing:.08em;text-transform:uppercase;color:#1F4E79">Data Arena · rapport de mission · ${escapeHtml(ev.mode === "training" ? "entraînement" : "tentative évaluée")}</p>
<h1>${escapeHtml(title)}</h1><p>Soumis le ${escapeHtml(fmtDate(ev.submitted_at))} · score vérifié ${ev.summary?.auto_score ?? "—"} / ${ev.summary?.auto_max ?? 100}</p>${md(ev.summary?.headline_md || "")}${memo}${rows}
<p style="font-size:13px;color:#5A626D;margin-top:48px">Données fictives. Les parties « auto-évaluation » relèvent du jugement de l'auteur et ne sont pas vérifiées par la plateforme.</p></html>`;
}

export function Portfolio() {
  const st = useAsync(() => api.progressFull(), []);
  const exportRun = async (h) => {
    const url = api.reportUrl(h.run_id);
    if (url) { window.open(url, "_blank", "noopener"); return; }
    try { const ev = await api.evaluation(h.run_id); download(`rapport-${h.run_id}.html`, localReport(ev, h.title || h.mission_id), "text/html;charset=utf-8"); }
    catch (e) { toast(e.message, "bad"); }
  };
  return html`<div class="page">
    <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Portfolio" }]} eyebrow="Portfolio" title="Ce que vous pouvez montrer"
      why="Chaque mission soumise devient un rapport HTML autonome : le problème, votre raisonnement, vos décisions et leur évaluation, avec la part de jugement humain signalée." />
    <${Async} state=${st}>${(p) => (p.history || []).length === 0
      ? html`<${Empty} title="Votre portfolio est vide" body="Il se remplit quand vous soumettez une mission. Les tentatives d'entraînement y figurent aussi, marquées comme telles." action=${{ label: "Choisir une mission", href: "#/missions" }} />`
      : html`<ol class="portfolio">${p.history.map((h) => html`<li class="portfolio__item">
          <div class="label">${fmtDate(h.date)} · ${h.mode === "training" ? "entraînement" : "tentative évaluée"}</div>
          <h2 class="portfolio__title">${h.title || h.mission_id}</h2>
          <p class="muted">Score vérifié : <b class="num">${h.auto_score ?? "—"}</b> / 100${h.attempts > 1 ? html` · ${h.attempts} soumissions (les suivantes sont des entraînements)` : ""}</p>
          <div class="portfolio__actions"><a class="btn" href=${`#/evaluation/${h.run_id}`}>Relire l'évaluation</a><button class="btn btn--primary" onClick=${() => exportRun(h)}>Exporter le rapport HTML</button></div>
        </li>`)}</ol>
        ${isMock() && html`<p class="faint">En mode maquette, le rapport est généré dans le navigateur.</p>`}`}<//>
  </div>`;
}
