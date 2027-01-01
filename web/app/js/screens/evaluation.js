// Évaluation : résultats par section, nature auto / self clairement distinguée, trouvé / manqué, décisions rejouées
// (médiane et p10–p90 sur plusieurs tirages, comparées à « ne rien faire »), corrigé, indices utilisés, ressources.
import { html } from "../lib/h.js";
import { useState } from "preact/hooks";
import { api } from "../api.js";
import { PageHeader, Async, useAsync, Markdown, NatureTag, fmtDateTime, toast } from "../ui.js";
import { RangeCompare } from "../lib/charts.js";

const STATUS = {
  found: ["trouvé", "good"], missed: ["manqué", "bad"], partial: ["partiel", "warn"],
  false_positive: ["affirmé sans correspondance", "bad"], credited: ["écarté à juste titre", "good"],
  not_credited: ["écarté sans preuve", "warn"], self: ["auto-évaluation", "self"], note: ["détail", ""],
};

function Section({ s }) {
  const pct = s.max ? Math.round((s.score / s.max) * 100) : null;
  return html`<section class="eval-sec" aria-labelledby=${"es-" + s.id}>
    <header class="eval-sec__head">
      <h2 id=${"es-" + s.id}>${s.title}</h2>
      <${NatureTag} nature=${s.nature} />
      <span class="eval-sec__score num">${s.max ? html`<b>${s.score}</b> / ${s.max}` : html`<span class="faint">${s.nature === "self" ? "non renseigné" : "non noté"}</span>`}</span>
    </header>
    ${pct != null && html`<div class="meter" role="img" aria-label=${`${pct} %`}><span style=${{ width: pct + "%", background: s.nature === "self" ? "var(--self)" : "var(--auto)" }}></span></div>`}
    <ul class="eval-items">${(s.items || []).map((it) => { const [l, k] = STATUS[it.status] || [it.status, ""]; return html`<li>
      <span class=${"tag tag--" + k}>${l}</span>
      <div><div class="eval-items__label">${it.label}</div>${it.detail_md && html`<${Markdown} src=${it.detail_md} className="prose prose--sans eval-items__detail" />`}</div>
    </li>`; })}</ul>
  </section>`;
}

// Auto-évaluation du mémo, après soumission : la grille (libellés issus du corrigé) n'est montrée qu'ici.
function SelfAssessment({ ev, runId, reload }) {
  const ms = useAsync(() => api.mission(ev.mission_id, runId), [ev.mission_id, runId]);
  const key = `da.self.${runId}`;
  const [sa, setSa] = useState(() => { try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; } });
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const crit = (ms.data?.self_assessment_criteria || []).filter((c) => !c.section || c.section === "memo");
  if (!crit.length) return null;
  const set = (id, v) => { const n = { ...sa, [id]: v }; setSa(n); localStorage.setItem(key, JSON.stringify(n)); };
  const save = async () => {
    setBusy(true); setMsg("");
    try { await api.saveSelfAssessment(runId, sa); toast("Auto-évaluation enregistrée."); reload(); }
    catch (e) { setMsg(e.status === 404 || e.status === 405 ? "Ce serveur n'enregistre pas encore l'auto-évaluation après soumission : vos notes sont gardées sur cet appareil." : e.message); }
    setBusy(false);
  };
  return html`<section class="eval-sec" aria-labelledby="sa-h" data-testid="selfassess-form">
    <header class="eval-sec__head"><h2 id="sa-h">Évaluer votre mémo</h2><${NatureTag} nature="self" /></header>
    <p class="muted" style="margin:0 0 12px">Relisez votre mémo à la lumière du corrigé, puis notez-le critère par critère. Ce jugement reste le vôtre : il est affiché à part et n'entre pas dans le score vérifié.</p>
    <div class="selfassess">${crit.map((c) => html`<fieldset class="selfassess__row"><legend>${c.label}</legend>
      <div class="chips">${Array.from({ length: (c.max ?? 3) + 1 }, (_, v) => v).map((v) => html`<label class="chip"><input type="radio" name=${"esa-" + c.id} checked=${sa[c.id] === v} onChange=${() => set(c.id, v)} /> ${v}</label>`)}</div></fieldset>`)}</div>
    <div class="milestone"><button class="btn btn--primary" onClick=${save} disabled=${busy || !crit.every((c) => sa[c.id] != null)}>${busy ? "Enregistrement…" : "Enregistrer mon auto-évaluation"}</button>
      <span class="faint">0 = pas du tout · ${crit[0]?.max ?? 3} = pleinement</span></div>
    ${msg && html`<p class="faint" role="status">${msg}</p>`}
  </section>`;
}

export function Evaluation({ runId }) {
  const st = useAsync(() => api.evaluation(runId), [runId]);
  return html`<div class="page">
    <${Async} state=${st} errorTitle="Évaluation indisponible">${(ev) => {
      const sim = ev.decisions_sim;
      const autoSecs = ev.sections.filter((s) => s.nature !== "self");
      const selfSecs = ev.sections.filter((s) => s.nature === "self");
      return html`
        <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Missions", href: "#/missions" }, { label: "Mission", href: `#/missions/${ev.mission_id}` }, { label: "Évaluation" }]}
          eyebrow=${`Évaluation · ${ev.mode === "training" ? "entraînement (hors carte des compétences)" : "tentative évaluée"} · ${ev.run_id}`}
          title="Ce que votre enquête a trouvé"
          why="La plateforme compare votre livrable à la vérité de la simulation. Ce qui est vérifié automatiquement et ce qui relève de votre jugement sont séparés."
          next=${{ label: "Voir ma progression", href: "#/progression" }} />
        ${(ev.contradictions || []).length > 0 && html`<div class="callout callout-attention" data-title="Affirmé et écarté à la fois" data-testid="eval-contradiction" style="margin-bottom:24px">
          <p style="margin:0">Votre livrable affirme une cause et l'écarte aussi dans les pistes écartées. Une direction ne peut pas agir sur un diagnostic qui se contredit : choisissez, preuves à l'appui.</p>
          <ul>${ev.contradictions.map((c) => html`<li><b>${c.label}</b>${c.scope ? html` <span class="faint mono">${c.scope}</span>` : ""}${c.penalty != null ? html` <span class="tag tag--warn">${c.penalty} pts</span>` : ""}${c.message ? html` : <${Markdown} src=${c.message} className="prose prose--sans prose--inline" />` : ""}</li>`)}</ul></div>`}
        ${(ev.foreign_query_ids || []).length > 0 && html`<div class="callout callout-attention" data-title="Requêtes d'une autre tentative" data-testid="eval-foreign" style="margin-bottom:24px">Ces requêtes citées ne viennent pas de cette tentative : <span class="mono">${ev.foreign_query_ids.join(", ")}</span>. Elles ne comptent pas comme preuves : chaque tentative a son propre journal. Relancez les requêtes dans la tentative, puis citez les nouveaux identifiants.</div>`}
        ${ev.drift && html`<div class="callout callout-attention" data-title="Livrable différent du dernier état vérifié" data-testid="eval-drift" style="margin-bottom:24px">Le livrable soumis ne correspond pas exactement à ce que les jalons avaient vérifié${ev.drift.sections.length ? html` (<b>${ev.drift.sections.join(", ")}</b>)` : ""}. L'évaluation porte sur le contenu soumis.${ev.drift.note ? html`<${Markdown} src=${ev.drift.note} className="prose prose--sans" />` : ""}</div>`}
        <div class="eval-top">
          <div class="eval-score">
            <div class="label">Score vérifié par la plateforme</div>
            <div class="hero-number">${ev.summary?.auto_score ?? "—"}<small>/ ${ev.summary?.auto_max ?? 100}</small></div>
            <${Markdown} src=${ev.summary?.headline_md} className="prose prose--sans" />
          </div>
          <dl class="kv eval-meta">
            <dt>Soumis</dt><dd>${fmtDateTime(ev.submitted_at)}</dd>
            <dt>Mode</dt><dd>${ev.mode === "training" ? "entraînement" : "évaluée"}</dd>
            <dt>Indices utilisés</dt><dd>${(ev.hints_used || []).length ? ev.hints_used.map((h) => `niveau ${h.tier}`).join(", ") : "aucun"}</dd>
            <dt>Profil · moteur</dt><dd class="mono">${ev.profile || "?"} · ${ev.engine_version || "?"}</dd>
          </dl>
          <div class="eval-legend">
            <p><span class="tag tag--auto">vérifié</span> calculé par la plateforme à partir de la vérité de simulation.</p>
            <p><span class="tag tag--self">auto-évaluation</span> votre propre jugement, guidé par des critères ; la plateforme ne le vérifie pas.</p>
          </div>
        </div>

        <div class="section-rule"><h2>Vérifié automatiquement</h2></div>
        ${autoSecs.map((s) => html`<${Section} s=${s} />`)}

        ${sim && html`<section class="eval-sim">
          <div class="section-rule"><h2>Vos décisions, rejouées dans le simulateur</h2></div>
          <p class="muted" style="max-width:70ch">Chaque décision est rejouée sur ${sim.months?.[0]} → ${sim.months?.[sim.months.length - 1]} avec ${sim.seeds || "plusieurs"} tirages aléatoires, et comparée à la référence « ne rien faire » sur les <b>mêmes tirages</b>. Le point est la médiane ; le trait couvre 80 % des tirages (p10–p90). C'est une simulation, pas une prédiction du réel.</p>
          <${RangeCompare} rows=${sim.indicators} />
          ${sim.budget_envelope_eur_month && html`<p class="faint">Enveloppe budgétaire : ${sim.budget_envelope_eur_month.toLocaleString("fr-FR")} € / mois.</p>`}
        </section>`}

        <div class="section-rule"><h2>Jugement humain</h2></div>
        ${selfSecs.map((s) => html`<${Section} s=${s} />`)}
        <${SelfAssessment} ev=${ev} runId=${runId} reload=${st.reload} />

        ${(ev.history || []).length > 1 && html`<div class="section-rule"><h2>Vos soumissions</h2></div>
          <div class="table-wrap"><table class="data-table"><thead><tr><th>soumission</th><th>date</th><th>mode</th><th class="n">score vérifié</th></tr></thead>
          <tbody>${ev.history.map((h) => html`<tr><td class="mono">${h.attempt}</td><td>${fmtDateTime(h.submitted_at)}</td><td>${h.mode === "training" ? html`<span class="tag">entraînement</span>` : html`<span class="tag tag--accent">évaluée</span>`}</td><td class="n">${h.score?.auto ?? "—"}</td></tr>`)}</tbody></table></div>`}

        <div class="section-rule"><h2>Corrigé</h2></div>
        <details class="eval-debrief-wrap"><summary class="btn">Lire le corrigé complet</summary><div class="eval-debrief"><${Markdown} src=${ev.debrief_md} /></div></details>

        ${(ev.resources || []).length > 0 && html`<div class="section-rule"><h2>Pour aller plus loin</h2></div>
          <ul class="plain-list">${ev.resources.map((r) => html`<li><a href=${r.href}>${r.title}</a></li>`)}</ul>`}
        <p style="margin-top:32px"><a class="btn" href="#/entreprise">Voir la vue système complète de l'entreprise</a> <a class="btn btn--ghost" href="#/portfolio">Ajouter au portfolio</a></p>
      `;
    }}<//>
  </div>`;
}
