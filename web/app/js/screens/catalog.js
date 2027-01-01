// Catalogue des missions : une liste dense et filtrable plutôt qu'une mosaïque de cartes.
import { html } from "../lib/h.js";
import { useState } from "preact/hooks";
import { api } from "../api.js";
import { PageHeader, Async, useAsync, Difficulty, SKILLS, fmtDuration, Empty } from "../ui.js";

export function Catalog() {
  const st = useAsync(() => api.missions(), []);
  const [skill, setSkill] = useState("");
  const [text, setText] = useState("");
  return html`<div class="page">
    <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Missions" }]} eyebrow="Catalogue" title="Missions"
      why="Chaque mission se déroule dans une entreprise simulée dont la plateforme connaît la vérité. Choisissez selon les compétences que vous voulez éprouver." />
    <${Async} state=${st}>${(missions) => {
      const skills = [...new Set(missions.flatMap((m) => m.skills || []))];
      const shown = missions.filter((m) => (!skill || (m.skills || []).includes(skill)) && (!text || (m.title + " " + (m.summary || "") + " " + m.sector).toLowerCase().includes(text.toLowerCase())));
      return html`
        <div class="filters" role="search">
          <label class="field filters__search"><span class="visually-hidden">Rechercher</span><input class="input" type="search" placeholder="Rechercher une mission, un secteur…" value=${text} onInput=${(e) => setText(e.currentTarget.value)} /></label>
          <div class="chips" role="group" aria-label="Filtrer par compétence">
            <button class="chip" aria-pressed=${!skill} onClick=${() => setSkill("")}>Toutes</button>
            ${skills.map((s) => html`<button class="chip" aria-pressed=${skill === s} onClick=${() => setSkill(skill === s ? "" : s)}>${SKILLS[s] || s}</button>`)}
          </div>
        </div>
        ${shown.length === 0 ? html`<${Empty} title="Aucune mission ne correspond" body="Retirez un filtre pour élargir la recherche." action=${{ label: "Effacer les filtres", onClick: () => { setSkill(""); setText(""); } }} />` : html`
        <ol class="mission-list">
          ${shown.map((m, i) => {
            const locked = m.status === "locked";
            const done = m.submitted || (m.runs || []).some((r) => r.status === "submitted");
            return html`<li class=${"mission-row" + (locked ? " is-locked" : "")}>
              <div class="mission-row__index mono">${String(i + 1).padStart(2, "0")}</div>
              <div class="mission-row__main">
                <div class="label">${m.sector}${m.world ? " · " + m.world : ""}</div>
                <h2 class="mission-row__title">${locked ? m.title : html`<a href=${`#/missions/${m.id}`}>${m.title}</a>`}</h2>
                <p class="muted">${m.summary}</p>
                <div class="mission-row__skills">${(m.skills || []).map((s) => html`<span class="tag">${SKILLS[s] || s}</span>`)}</div>
              </div>
              <dl class="mission-row__meta kv">
                <dt>Durée</dt><dd>${fmtDuration(m.duration_estimate_min)}</dd>
                <dt>Difficulté</dt><dd><${Difficulty} level=${m.difficulty} /></dd>
                <dt>Outils</dt><dd>${(m.technologies || []).join(", ")}</dd>
              </dl>
              <div class="mission-row__cta">
                ${locked ? html`<span class="tag">verrouillée</span><p class="faint" style="font-size:var(--text-xs);margin-top:6px">Prérequis : ${(m.prerequisites || []).join(", ") || "—"}</p>`
                  : m.active_run ? html`<a class="btn btn--primary" href=${`#/missions/${m.id}`}>Reprendre</a>`
                  : html`<a class="btn" href=${`#/missions/${m.id}`}>${done ? "Rejouer (entraînement)" : "Lire le briefing"}</a>`}
                ${done && html`<span class="tag tag--good" style="margin-top:6px">soumise</span>`}
              </div>
            </li>`;
          })}
        </ol>`}`;
    }}<//>
  </div>`;
}
