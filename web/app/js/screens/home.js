// Accueil : tableau de bord personnel. Une seule question y répond : « que faire maintenant ? »
import { html } from "../lib/h.js";
import { api, currentRun } from "../api.js";
import { PageHeader, Loading, ErrorState, Empty, SKILLS, fmtDateTime, fmtDuration, Difficulty } from "../ui.js";
import { useAsync } from "../ui.js";

async function loadHome() {
  const [missions, progress] = await Promise.all([api.missions(), api.progress().catch(() => null)]);
  // tentative active : celle que l'API signale, sinon celle mémorisée localement
  let active = null;
  for (const m of missions) {
    const rid = m.active_run || currentRun.get(m.id);
    if (!rid) continue;
    try {
      const run = await api.run(rid);
      if (run.status !== "submitted") { active = { mission: m, run }; break; }
    } catch { /* tentative disparue : on l'ignore */ }
  }
  return { missions, progress, active };
}

function ResumePanel({ active }) {
  const { mission, run } = active;
  const r = run.resume || {};
  const open = r.open_hypotheses || (run.hypotheses || []).filter((h) => h.status === "ouverte");
  const saved = r.saved_queries || (run.queries || []).filter((q) => q.saved_as).slice(-3);
  return html`<section class="panel resume" aria-labelledby="resume-h">
    <div class="panel__head"><h2 id="resume-h">Mission en cours</h2><span class="label">${run.mode === "training" ? "entraînement" : "tentative évaluée"} · ${run.run_id}</span></div>
    <div class="panel__body resume__body">
      <div>
        <h3 class="resume__title"><a href=${`#/missions/${mission.id}`}>${mission.title}</a></h3>
        <p class="muted">Dernière activité : ${fmtDateTime(r.last_activity || run.created_at) || "—"}</p>
        <dl class="kv">
          <dt>Requêtes</dt><dd class="num">${(run.queries || []).length}</dd>
          <dt>Hypothèses ouvertes</dt><dd class="num">${open.length}</dd>
          <dt>Dernier jalon</dt><dd>${r.last_milestone ? html`${r.last_milestone.id} — ${r.last_milestone.ok === true || r.last_milestone.status === "ok" ? "conforme" : r.last_milestone.ok === false ? "pas encore" : "incomplet"}` : "aucun vérifié"}</dd>
        </dl>
      </div>
      <div>
        <div class="label">Où vous en étiez</div>
        ${open.length ? html`<ul class="plain-list">${open.slice(0, 3).map((h) => html`<li><span class="tag tag--warn">ouverte</span> ${h.text_md}</li>`)}</ul>` : html`<p class="faint">Aucune hypothèse ouverte.</p>`}
        ${saved.length ? html`<div class="label" style="margin-top:12px">Requêtes sauvegardées</div><ul class="plain-list mono">${saved.map((q) => html`<li>${q.saved_as}</li>`)}</ul>` : ""}
      </div>
    </div>
  </section>`;
}

function SkillsSummary({ progress }) {
  if (!progress) return html`<${Empty} compact title="Progression indisponible" body="Le service de progression n'a pas répondu." />`;
  const skills = progress.skills || [];
  const proven = skills.filter((s) => (s.evidence || []).length);
  return html`<section class="panel panel--flat" aria-labelledby="skills-h">
    <div class="panel__head"><h2 id="skills-h">Compétences démontrées</h2><a href="#/progression">Carte complète</a></div>
    <div class="panel__body">
      <p class="home-stat"><span class="hero-number">${proven.length}<small>/ ${skills.length}</small></span><span class="muted">compétences ont au moins une preuve. Aucune n'est créditée sans preuve datée.</span></p>
      <ul class="skill-strip" aria-label="Compétences">
        ${skills.map((s) => { const ev = s.evidence || []; const auto = ev.some((e) => e.nature === "auto"); return html`<li class=${ev.length ? (auto ? "is-auto" : "is-self") : ""} title=${`${SKILLS[s.id] || s.label} : ${ev.length} preuve(s)`}><span>${SKILLS[s.id] || s.label}</span><b class="num">${ev.length || "—"}</b></li>`; })}
      </ul>
    </div>
  </section>`;
}

export function Home() {
  const st = useAsync(loadHome, []);
  if (st.loading) return html`<div class="page"><${Loading} lines=${6} /></div>`;
  if (st.error) return html`<div class="page"><${ErrorState} error=${st.error} retry=${st.reload} /></div>`;
  const { missions, progress, active } = st.data;
  const available = missions.filter((m) => m.status !== "locked");
  const first = available[0];
  const next = active
    ? { label: "Reprendre la mission", href: `#/missions/${active.mission.id}`, hint: "Vous retrouverez vos requêtes, hypothèses et brouillon." }
    : first ? { label: "Découvrir la mission", href: `#/missions/${first.id}`, hint: `${first.title} · ${fmtDuration(first.duration_estimate_min)}` } : null;
  const recs = progress?.recommendations || [];
  return html`<div class="page">
    <${PageHeader} crumbs=${[{ label: "Accueil" }]} eyebrow="Tableau de bord" title="Où en êtes-vous ?"
      why="Votre mission en cours, ce que vous avez réellement démontré, et la prochaine chose utile à faire." next=${next} />
    <div class="home-grid">
      <div class="home-main">
        ${active ? html`<${ResumePanel} active=${active} />`
          : html`<section class="panel"><div class="panel__body">
              <div class="eyebrow">Aucune mission en cours</div>
              <h2 class="home-invite">Une entreprise vous attend. Ses données sont imparfaites, ses interlocuteurs ne sont pas d'accord, et la plateforme connaît la vérité.</h2>
              ${first && html`<a class="btn btn--primary btn--lg" href=${`#/missions/${first.id}`}>Lire le briefing de « ${first.title} »</a>`}
            </div></section>`}
        <${SkillsSummary} progress=${progress} />
      </div>
      <aside class="home-side">
        <section class="panel" aria-labelledby="eclair-h">
          <div class="panel__head"><h2 id="eclair-h">15 minutes ? Une enquête éclair</h2></div>
          <div class="panel__body">
            <p class="muted" style="margin-top:0">Un KPI douteux, un goulot à trouver, une décision à prédire : une question précise, une réponse avec votre niveau de confiance, la correction tout de suite.</p>
            <a class="btn btn--primary" href="#/eclair">Choisir une enquête</a>
          </div>
        </section>
        <section class="panel panel--flat" aria-labelledby="recs-h">
          <div class="panel__head"><h2 id="recs-h">Recommandé ensuite</h2></div>
          <div class="panel__body">
            ${recs.length ? html`<ol class="recs">${recs.map((r) => html`<li><a href=${r.href || "#/"}>${r.title}</a><p>${r.why}</p></li>`)}</ol>` : html`<p class="faint">Les recommandations apparaissent après une première mission.</p>`}
          </div>
        </section>
        <section class="panel panel--flat" aria-labelledby="cat-h">
          <div class="panel__head"><h2 id="cat-h">Missions</h2><a href="#/missions">Catalogue</a></div>
          <div class="panel__body">
            <ul class="mini-missions">${missions.map((m) => html`<li class=${m.status === "locked" ? "locked" : ""}>
              <a href=${`#/missions/${m.id}`}>${m.title}</a>
              <span class="faint">${m.status === "locked" ? "verrouillée" : fmtDuration(m.duration_estimate_min)} · <${Difficulty} level=${m.difficulty} /></span></li>`)}</ul>
          </div>
        </section>
        <section class="panel panel--flat">
          <div class="panel__head"><h2>Comprendre</h2></div>
          <div class="panel__body"><p class="muted" style="margin:0">Le <a href="../docs/index.html">portail documentaire</a> explique comment la plateforme est construite, à trois niveaux de lecture.</p></div>
        </section>
      </aside>
    </div>
  </div>`;
}
