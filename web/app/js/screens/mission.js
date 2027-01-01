// Espace de mission : briefing avant de commencer, puis poste de travail (navigation de mission + contenu + marge).
import { html } from "../lib/h.js";
import { useState, useEffect, useCallback } from "preact/hooks";
import { api, currentRun } from "../api.js";
import { PageHeader, Loading, ErrorState, Markdown, Difficulty, SKILLS, fmtDuration, toast, useAsync, fmtDateTime } from "../ui.js";
import { SqlExplorer } from "./mission-sql.js";
import { Deliverable } from "./mission-deliverable.js";
import { Inbox, Documents, DataDictionary, Journal, Hypotheses, Margin, ResumeBanner } from "./mission-parts.js";

const TABS = [
  ["briefing", "Briefing"],
  ["messages", "Messagerie"],
  ["documents", "Documents"],
  ["donnees", "Sources de données"],
  ["sql", "Explorateur SQL"],
  ["journal", "Journal d'investigation"],
  ["hypotheses", "Hypothèses et notes"],
  ["livrable", "Livrable"],
];
const WHY = {
  briefing: "Le contexte, les objectifs et les contraintes. Revenez-y quand vous doutez de ce qu'on attend de vous.",
  messages: "Les interlocuteurs ont des intérêts divergents et des avis parfois faux. Leurs réponses sont des indices, pas des preuves.",
  documents: "Documents internes de l'entreprise. Leur lecture est tracée : certains déclenchent de nouveaux messages.",
  donnees: "Le dictionnaire des systèmes sources. Chaque table imite un système réel, défauts compris.",
  sql: "Vos requêtes sont consignées au journal : ce sont vos preuves. Lecture seule, 10 000 lignes au plus.",
  journal: "L'historique de votre enquête. Citez les identifiants de requêtes dans votre livrable.",
  hypotheses: "Formulez, confirmez ou écartez. Une piste écartée avec une preuve vaut aussi des points.",
  livrable: "Ce que vous soumettez à la direction. Le brouillon est enregistré automatiquement sur le serveur : vous le retrouvez depuis n'importe quel navigateur.",
};

// Prérequis du briefing : une page citée entre guillemets (« Construire un KPI ») devient un lien vers le portail.
// Les titres viennent de l'index de recherche du portail (aucune URL écrite à la main).
const DOCS = "../docs/";
let portalIndex = null;
function portalPages() {
  if (!portalIndex) {
    portalIndex = fetch(DOCS + "assets/search-index.js").then((r) => (r.ok ? r.text() : ""))
      .then((t) => { const i = t.indexOf("["); return i >= 0 ? JSON.parse(t.slice(i, t.lastIndexOf("]") + 1)) : []; })
      .catch(() => []);
  }
  return portalIndex;
}
const norm = (x) => (x || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
export function prereqLink(text, pages) {
  const m = /«\s*([^»]+?)\s*»/.exec(text || "");
  if (!m) return null;
  const q = norm(m[1]);
  const hit = (pages || []).find((p) => !String(p.u || "").includes("#") && (norm(p.t) === q || norm(p.t).startsWith(q + " ")));
  return hit ? { quote: m[0], title: m[1], href: DOCS + hit.u } : null;
}
function Prerequisites({ items }) {
  const [pages, setPages] = useState([]);
  useEffect(() => { let live = true; portalPages().then((p) => live && setPages(p)); return () => { live = false; }; }, []);
  if (!items?.length) return null;
  return html`<div class="prereq" data-testid="prerequisites"><div class="label" style="margin-top:20px">Prérequis</div>
    <ul class="prereq__list">${items.map((t) => { const l = prereqLink(t, pages); if (!l) return html`<li>${t}</li>`;
      const [a, b] = [t.slice(0, t.indexOf(l.quote)), t.slice(t.indexOf(l.quote) + l.quote.length)];
      return html`<li>${a}« <a href=${l.href} target="_blank" rel="noopener">${l.title}</a> »${b}</li>`; })}</ul></div>`;
}

function Briefing({ mission, run, onStart, starting }) {
  return html`<div class="briefing">
    <div class="briefing__text">
      <${Markdown} src=${mission.briefing_md} />
      <div class="section-rule"><h2>Objectifs</h2></div>
      <ol class="objectives">${(mission.objectives || []).map((o) => html`<li>${typeof o === "string" ? o : o.text}</li>`)}</ol>
      <div class="section-rule"><h2>Contraintes</h2></div>
      <ul class="constraints">${(mission.constraints || []).map((c) => html`<li>${typeof c === "string" ? c : c.text}</li>`)}</ul>
    </div>
    <aside class="briefing__facts">
      <dl class="kv">
        <dt>Secteur</dt><dd>${mission.sector}</dd>
        <dt>Durée estimée</dt><dd>${fmtDuration(mission.duration_estimate_min)}, en plusieurs séances</dd>
        <dt>Difficulté</dt><dd><${Difficulty} level=${mission.difficulty} /></dd>
        <dt>Enveloppe</dt><dd>${mission.budget_envelope_eur_month ? mission.budget_envelope_eur_month.toLocaleString("fr-FR") + " € / mois" : "—"}</dd>
        <dt>Outils</dt><dd>${(mission.technologies || []).join(", ")}</dd>
      </dl>
      <div class="label" style="margin-top:20px">Compétences mobilisées</div>
      <div class="tag-row">${(mission.skills || []).map((s) => html`<span class="tag">${SKILLS[s] || s}</span>`)}</div>
      <${Prerequisites} items=${mission.prerequisites} />
      ${!run && html`<div class="start-box">
        <button class="btn btn--primary btn--lg" onClick=${onStart} disabled=${starting}>${starting ? "Ouverture…" : "Commencer la mission"}</button>
        <p class="faint">Votre première soumission est <b>évaluée</b> et alimente votre progression. Les suivantes sont des <b>entraînements</b> : évaluées, mais sans effet sur la carte des compétences.</p>
      </div>`}
    </aside>
  </div>`;
}

const unread = (run) => {
  let local = [];
  try { local = JSON.parse(localStorage.getItem(`da.seen.${run.run_id}`) || "[]"); } catch {}
  return (run.inbox || []).filter((m) => !m.read && !local.includes(m.id)).length;
};

export function Mission({ id, tab }) {
  const [runId, setRunId] = useState(() => currentRun.get(id));
  // la mission est relue avec run_id : les options de décision dépendent de la progression de la tentative
  const ms = useAsync(() => api.mission(id, runId || undefined), [id, runId]);
  const [run, setRun] = useState(null);
  const [runErr, setRunErr] = useState(null);
  const [starting, setStarting] = useState(false);
  const [startErr, setStartErr] = useState(null); // refus du serveur (409 : tentative évaluée pas encore soumise…)
  const [sql, setSqlState] = useState("");

  const reloadRun = useCallback(async () => {
    if (!runId) { setRun(null); return; }
    try {
      const r = await api.run(runId);
      setRun(r);
      setRunErr(null);
    } catch (e) {
      if (e.status === 404) { currentRun.clear(id); setRunId(null); setRun(null); }
      else setRunErr(e);
    }
  }, [runId, id]);
  useEffect(() => { reloadRun(); }, [reloadRun]);
  // tentative en cours signalée par le serveur (démarrée ailleurs, ou mémoire locale effacée)
  // (une tentative ouverte sur le serveur l'emporte sur une tentative soumise mémorisée localement)
  useEffect(() => {
    const srv = ms.data?.active_run;
    if (srv && srv !== runId && (!runId || run?.status === "submitted")) { currentRun.set(id, srv); setRunId(srv); }
  }, [ms.data, runId, id, run]);
  useEffect(() => { if (runId) setSqlState(localStorage.getItem(`da.sql.${runId}`) ?? "-- Écrivez votre requête, puis Ctrl+Entrée\nSELECT *\nFROM erp.orders\nLIMIT 100;"); }, [runId]);
  const setSql = (v) => { setSqlState(v); if (runId) localStorage.setItem(`da.sql.${runId}`, v); };

  // fresh : nouvelle tentative d'entraînement demandée explicitement ({new: true}) ; sinon le serveur rouvre la tentative en cours
  const start = async (fresh = false) => {
    setStarting(true);
    setStartErr(null);
    try {
      const priorSubmitted = (ms.data?.runs || []).some((x) => x.status === "submitted");
      const r = await api.startRun(id, { new: fresh === true || (priorSubmitted && !ms.data?.active_run) });
      currentRun.set(id, r.run_id);
      setRunId(r.run_id);
      setRun(null);
      toast(r.resumed ? "Tentative en cours reprise." : r.mode === "training" || priorSubmitted ? "Tentative d'entraînement ouverte." : "Mission commencée. Bonne enquête.");
      ms.reload?.();
      location.hash = `#/missions/${id}/${r.resumed && tab ? tab : "messages"}`;
    } catch (e) {
      // le message du serveur explique le refus (ex. la tentative évaluée doit d'abord être soumise) : on l'affiche tel quel
      if (e.status === 409) setStartErr(e.message || "Le serveur refuse d'ouvrir une nouvelle tentative pour l'instant.");
      else toast("Impossible de démarrer : " + e.message, "bad");
    }
    setStarting(false);
  };

  if (ms.loading && !ms.data) return html`<div class="page"><${Loading} lines=${6} /></div>`;
  // lien direct vers une sous-page : attendre l'adoption de la tentative ouverte plutôt que d'afficher le briefing
  if (!runId && ms.data?.active_run) return html`<div class="page"><${Loading} lines=${6} /></div>`;
  if (ms.error) return html`<div class="page"><${ErrorState} error=${ms.error} retry=${ms.reload} title="Mission introuvable" /></div>`;
  const mission = ms.data;
  const crumbs = [{ label: "Accueil", href: "#/" }, { label: "Missions", href: "#/missions" }, { label: mission.title, href: `#/missions/${id}` }];

  // Avant de commencer : briefing seul, avec l'action « Commencer ».
  if (!runId || (run && run.status === "submitted" && !tab)) {
    const submitted = run && run.status === "submitted";
    const past = (mission.runs || []).find((x) => x.status === "submitted");
    return html`<div class="page">
      <${PageHeader} crumbs=${crumbs} eyebrow=${mission.sector + " · briefing"} title=${mission.title}
        why="Lisez le briefing : il dit ce que la direction attend, avec quelles contraintes. Vous pourrez y revenir à tout moment."
        next=${submitted ? { label: "Voir l'évaluation", href: `#/evaluation/${runId}` } : { label: "Commencer la mission", onClick: start, hint: "Ouvre votre poste de travail : messagerie, données, SQL, livrable." }} />
      ${submitted && html`<div class="callout callout-retenir" data-title="Tentative soumise" style="margin-bottom:24px">Votre tentative ${runId} a été soumise. <a href=${`#/evaluation/${runId}`}>Voir l'évaluation</a> ou <button class="btn btn--sm" onClick=${() => start(true)} disabled=${starting}>ouvrir une tentative d'entraînement</button></div>`}
      ${startErr && html`<div class="callout callout-attention" data-title="Nouvelle tentative refusée" role="alert" data-testid="start-refused" style="margin-bottom:24px">${startErr}</div>`}
      ${!submitted && past && html`<div class="callout callout-retenir" data-title="Déjà soumise" style="margin-bottom:24px">Vous avez déjà soumis cette mission (${past.run_id}). <a href=${`#/evaluation/${past.run_id}`}>Relire l'évaluation</a>. Une nouvelle tentative sera un entraînement : évaluée, sans effet sur la carte des compétences.</div>`}
      <${Briefing} mission=${mission} run=${submitted ? run : null} onStart=${start} starting=${starting} />
    </div>`;
  }
  if (runErr) return html`<div class="page"><${ErrorState} error=${runErr} retry=${reloadRun} title="Impossible de charger votre tentative" /></div>`;
  if (!run) return html`<div class="page"><${Loading} lines=${6} /></div>`;

  const current = TABS.find(([k]) => k === tab) ? tab : "briefing";
  const label = TABS.find(([k]) => k === current)[1];
  const go = (t) => { location.hash = `#/missions/${id}/${t}`; };
  // mode de la tentative : l'API le donne à la soumission ; avant, on le déduit des tentatives déjà soumises
  const training = (mission.runs || []).some((x) => (x.id || x.run_id) !== runId && x.status === "submitted");
  if (!run.mode) run.mode = training ? "training" : "evaluated";
  const ctx = { mission, run, runId, reloadRun, go, sql, setSql };
  const counts = {
    // non lus : ni marqués lus par le serveur, ni ouverts sur cet appareil
    messages: unread(run),
    documents: (run.documents_read || []).length ? `${run.documents_read.length} lu${run.documents_read.length > 1 ? "s" : ""}` : "",
    journal: (run.queries || []).length,
    hypotheses: (run.hypotheses || []).length,
  };
  const locked = run.status === "submitted";
  return html`<div class="page page--wide">
    <${PageHeader} crumbs=${[...crumbs, { label }]} eyebrow=${`Mission · ${run.mode === "training" ? "entraînement" : "tentative évaluée"} · ${run.run_id}`} title=${label} why=${WHY[current]} />
    ${locked && html`<div class="callout callout-retenir" data-title="Tentative soumise" style="margin-bottom:16px">Cette tentative est soumise : l'espace est en lecture. <a href=${`#/evaluation/${runId}`}>Voir l'évaluation</a>.</div>`}
    <${ResumeBanner} run=${run} go=${go} />
    <div class=${"workspace" + (["sql", "donnees", "livrable", "journal", "messages", "documents", "hypotheses"].includes(current) ? " workspace--focus" : "")}>
      <nav class="workspace__nav" aria-label="Espace de mission">
        <ul>${TABS.map(([k, l]) => html`<li><a href=${`#/missions/${id}/${k}`} aria-current=${k === current ? "page" : undefined}>
          <span>${l}</span>${counts[k] ? html`<span class="count">${counts[k]}</span>` : ""}</a></li>`)}</ul>
      </nav>
      <section class="workspace__main" aria-label=${label}>
        ${current === "briefing" && html`<${Briefing} mission=${mission} run=${run} />`}
        ${current === "messages" && html`<${Inbox} ...${ctx} />`}
        ${current === "documents" && html`<${Documents} ...${ctx} />`}
        ${current === "donnees" && html`<${DataDictionary} ...${ctx} />`}
        ${current === "sql" && html`<${SqlExplorer} ...${ctx} />`}
        ${current === "journal" && html`<${Journal} ...${ctx} />`}
        ${current === "hypotheses" && html`<${Hypotheses} ...${ctx} />`}
        ${current === "livrable" && html`<${Deliverable} ...${ctx} />`}
      </section>
      <${Margin} ...${ctx} tab=${current} />
    </div>
  </div>`;
}
