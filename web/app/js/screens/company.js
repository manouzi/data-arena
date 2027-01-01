// Entreprise : présentation, organigramme, interlocuteurs, processus, documents, vue système par niveaux débloqués.
import { html } from "../lib/h.js";
import { useState, useEffect, useRef } from "preact/hooks";
import { api, currentRun } from "../api.js";
import { PageHeader, Async, useAsync, Markdown, Loading, ErrorState, Empty, plural } from "../ui.js";

const SECTIONS = [["presentation", "Présentation"], ["organisation", "Organisation"], ["processus", "Processus"], ["documents", "Documents"], ["systeme", "Vue système"]];

let widgetPromise = null;
function loadWidget() {
  if (window.DASystemMap) return Promise.resolve(window.DASystemMap);
  if (!widgetPromise) widgetPromise = new Promise((res, rej) => {
    const s = document.createElement("script");
    s.src = "../docs/assets/widgets/system-map.js";
    s.onload = () => (window.DASystemMap ? res(window.DASystemMap) : rej(new Error("widget absent")));
    s.onerror = () => { widgetPromise = null; rej(new Error("Le widget de vue système n'a pas pu être chargé (portail non construit ? lancez « bin/arena docs »).")); };
    document.head.appendChild(s);
  });
  return widgetPromise;
}

async function unlockedLevel(worldId) {
  const missions = (await api.missions()).filter((m) => m.world === worldId);
  let lvl = 0;
  for (const m of missions) {
    const runs = Array.isArray(m.runs) ? m.runs : [];
    if (m.submitted || runs.some((r) => r.status === "submitted")) return 2;
    if (m.active_run || runs.length || m.runs_count > 0 || currentRun.get(m.id)) lvl = 1;
  }
  return lvl;
}

function SystemView({ worldId }) {
  const ref = useRef(null);
  const [st, setSt] = useState({ loading: true });
  const [rule, setRule] = useState("");
  useEffect(() => {
    // seuil du niveau 1 annoncé par la mission (unlock.system_view_level_1), pour ne pas promettre un déblocage au démarrage
    api.missions().then(async (ms) => {
      const m = ms.find((x) => x.world === worldId);
      if (!m) return;
      const u = (await api.mission(m.id)).unlock?.system_view_level_1;
      if (!u) return;
      const q = u.queries ?? u.after_queries, h = u.hypotheses ?? u.after_hypotheses;
      setRule([q ? plural(q, "requête") : "", h ? plural(h, "hypothèse") : ""].filter(Boolean).join(" et "));
    }).catch(() => {});
  }, [worldId]);
  useEffect(() => {
    let map, alive = true;
    (async () => {
      try {
        // l'API plafonne le niveau demandé au niveau débloqué et le renvoie (unlocked_level) ; la maquette ne le fait pas
        const [W, data] = await Promise.all([loadWidget(), api.systemView(worldId, 2)]);
        const max = data.unlocked_level ?? (await unlockedLevel(worldId));
        if (!alive) return;
        setSt({ max });
        requestAnimationFrame(() => { if (ref.current) map = W.mount(ref.current, data, { level: max, maxLevel: max, title: "Vue système de l'entreprise" }); });
      } catch (error) { if (alive) setSt({ error }); }
    })();
    return () => { alive = false; map?.destroy(); };
  }, [worldId]);
  return html`<div>
    <p class="muted" style="max-width:72ch">Chaque niveau se débloque en progressant : <b>0</b> au départ, <b>1</b> quand votre enquête a pris forme (seuil fixé par la mission : ${rule || "un nombre de requêtes et d'hypothèses"}), <b>2</b> (boucles causales réelles) après soumission.${st.max != null ? html` Niveau débloqué : <b>${st.max}</b> sur 2.` : ""} Cliquez un élément : rôle, entrées, sorties, dépendances, et conséquences d'une modification.</p>
    ${st.loading && html`<${Loading} lines=${5} label="Chargement de la vue système" />`}
    ${st.error && html`<${ErrorState} error=${st.error} title="Vue système indisponible" />`}
    <div ref=${ref} class="company-map"></div>
  </div>`;
}

// Chiffres clés : liste [{label, value}] (maquette) ou objet (format réel), mis en forme pour l'affichage.
const FIG = {
  revenue_meur_2025: ["Chiffre d'affaires 2025", (v) => `${v.toLocaleString("fr-FR")} M€`],
  operating_margin_pct_2025: ["Marge opérationnelle 2025", (v) => `${v.toLocaleString("fr-FR")} %`],
  operating_margin_target_pct: ["Objectif de marge", (v) => `${v.toLocaleString("fr-FR")} %`],
  employees: ["Salariés", (v) => v.toLocaleString("fr-FR")],
  interim_fte_average_2025: ["Intérim moyen (ETP)", (v) => v.toLocaleString("fr-FR")],
  warehouses: ["Entrepôts", String],
  orders_per_day_avg_2025: ["Commandes par jour (moyenne)", (v) => v.toLocaleString("fr-FR")],
  orders_per_day_peak_2025: ["Commandes par jour (pic)", (v) => v.toLocaleString("fr-FR")],
  active_b2b_clients: ["Clients professionnels actifs", String],
  key_accounts: ["Grands comptes", String],
  carriers: ["Transporteurs", String],
  warehouse_surface_m2_total: ["Surface d'entrepôts", (v) => `${v.toLocaleString("fr-FR")} m²`],
  b2c_orders_share_pct: ["Part des commandes aux particuliers", (v) => `${v.toLocaleString("fr-FR")} %`],
  transport_spend_meur_2025: ["Dépenses de transport 2025", (v) => `${v.toLocaleString("fr-FR")} M€`],
  transport_spend_share_of_costs_pct: ["Part du transport dans les coûts", (v) => `${v.toLocaleString("fr-FR")} %`],
  contractual_penalties_keur_2025: ["Pénalités contractuelles 2025", (v) => `${v.toLocaleString("fr-FR")} k€`],
};
// repli pour une clé inconnue : unités reconnues dans le nom, libellé en minuscules (jamais de code brut en capitales)
const unitOf = (k) => (/_pct(_|$)/.test(k) ? " %" : /_meur(_|$)/.test(k) ? " M€" : /_keur(_|$)/.test(k) ? " k€" : /_m2(_|$)/.test(k) ? " m²" : "");
const humanKey = (k) => { const t = k.replace(/_(pct|meur|keur|m2|eur)(?=_|$)/g, "").replace(/_/g, " ").trim(); return t.charAt(0).toUpperCase() + t.slice(1); };
function figures(kf) {
  if (!kf) return [];
  if (Array.isArray(kf)) return kf;
  return Object.entries(kf).filter(([k, v]) => typeof v === "number").slice(0, 16).map(([k, v]) => (FIG[k] ? { label: FIG[k][0], value: FIG[k][1](v) } : { label: humanKey(k), value: v.toLocaleString("fr-FR") + unitOf(k) }));
}

function OrgChart({ departments, people = [] }) {
  const byId = Object.fromEntries(people.map((p) => [p.id, p]));
  const hasParents = departments.some((d) => d.parent);
  // sans champ parent (format réel) : la direction dont le responsable ne rend compte à personne est la racine
  const root = hasParents ? departments.find((d) => !d.parent) : departments.find((d) => byId[d.head] && !byId[d.head].reports_to) || departments[0];
  const kids = hasParents ? departments.filter((d) => d.parent === root?.id) : departments.filter((d) => d !== root);
  const headName = (d) => byId[d.head] ? `${byId[d.head].name} · ${byId[d.head].role}` : d.head;
  if (!root) return html`<${Empty} compact title="Organigramme non renseigné" />`;
  const Box = ({ d, top }) => html`<div class=${"org__box" + (top ? " org__box--top" : "")}>
    <div class="org__name">${d.name}</div>
    <div class="org__head">${headName(d)}</div>
    ${d.headcount && html`<div class="faint mono org__count">${d.headcount} pers.</div>`}
  </div>`;
  return html`<div class="org" role="tree" aria-label="Organigramme">
    <div role="treeitem" aria-expanded="true"><${Box} d=${root} top />
      <div class="org__children" role="group">${kids.map((k) => html`<div role="treeitem" class="org__child"><${Box} d=${k} /><p class="org__mission">${k.mission}</p>${(k.kpis || []).length > 0 && html`<p class="faint org__kpis">Suivi : ${k.kpis.join(" · ")}</p>`}</div>`)}</div>
    </div>
  </div>`;
}

function Documents({ worldId }) {
  const list = useAsync(() => api.documents(worldId), [worldId]);
  const [sel, setSel] = useState(null);
  const doc = useAsync(async () => (sel ? api.document(worldId, sel) : null), [sel]);
  return html`<${Async} state=${list}>${(docs) => html`<div class="docs">
    <ul class="docs__list">${docs.map((d) => html`<li><button class=${"docs__item" + (sel === d.id ? " on" : "")} aria-pressed=${sel === d.id} onClick=${() => setSel(d.id)}><span class="label">${d.kind} · ${d.date}</span><span class="docs__title">${d.title}</span><span class="faint">${d.author}</span></button></li>`)}</ul>
    <article class="docs__read">${!sel ? html`<${Empty} title="Choisissez un document" body="Dans une mission, leur lecture est tracée et peut débloquer des messages." />` : doc.loading ? html`<${Loading} />` : doc.error ? html`<${ErrorState} error=${doc.error} />` : html`<${Markdown} src=${doc.data?.body_md || (typeof doc.data === "string" ? doc.data : "")} />`}</article>
  </div>`}<//>`;
}

export function Company({ id }) {
  const worlds = useAsync(() => api.worlds(), []);
  const [section, setSection] = useState("presentation");
  const wid = id || worlds.data?.[0]?.id;
  const world = useAsync(async () => (wid ? api.world(wid) : null), [wid]);
  if (worlds.loading || (wid && world.loading)) return html`<div class="page"><${Loading} lines=${6} /></div>`;
  if (worlds.error) return html`<div class="page"><${ErrorState} error=${worlds.error} retry=${worlds.reload} /></div>`;
  if (!wid) return html`<div class="page"><${Empty} title="Aucune entreprise disponible" /></div>`;
  if (world.error) return html`<div class="page"><${ErrorState} error=${world.error} retry=${world.reload} /></div>`;
  const w = world.data;
  if (!w) return html`<div class="page"><${Loading} lines=${6} /></div>`;
  return html`<div class="page page--wide">
    <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Entreprise" }, { label: w.name }]} eyebrow="Entreprise simulée" title=${w.name}
      why="Comprendre l'entreprise avant ses données : qui décide, qui fait quoi, comment circulent les commandes, l'argent et l'information." />
    ${worlds.data.length > 1 && html`<nav class="chips" aria-label="Entreprises">${worlds.data.map((x) => html`<a class="chip" aria-current=${x.id === wid ? "page" : undefined} href=${`#/entreprise/${x.id}`}>${x.name}</a>`)}</nav>`}
    <div class="tabs company-tabs" role="tablist">${SECTIONS.map(([k, l]) => html`<button class="tab" role="tab" aria-selected=${section === k} onClick=${() => setSection(k)}>${l}</button>`)}</div>
    <div class="company-body" role="tabpanel">
      ${section === "presentation" && html`<div class="company-intro">
        <div><p class="company-tagline">${w.tagline}</p>
          ${w.fictional_notice && html`<p class="faint" style="font-size:var(--text-sm)">${w.fictional_notice}</p>`}
          <${Markdown} src=${w.summary_md || w.presentation_md || w.business_model_md || ""} /></div>
        <div><dl class="figures">${figures(w.key_figures).map((f) => html`<div><dt>${f.label}</dt><dd>${f.value}</dd></div>`)}</dl>
          ${(w.key_figures?.notes || w.key_figures?.as_of) && html`<p class="faint" style="font-size:var(--text-xs)">${w.key_figures.as_of ? `Au ${new Date(w.key_figures.as_of).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" })}. ` : ""}${w.key_figures.notes || ""}</p>`}</div>
        ${(w.sites || []).length > 0 && html`<section class="timeline-wrap"><div class="section-rule"><h2>Sites</h2></div>
          <div class="table-wrap"><table class="data-table"><thead><tr><th>site</th><th>ville</th><th class="n">surface</th><th class="n">permanents</th><th>rôle</th></tr></thead>
          <tbody>${w.sites.map((x) => html`<tr><td class="mono">${x.id}</td><td>${x.name}</td><td class="n">${x.surface_m2 ? x.surface_m2.toLocaleString("fr-FR") + " m²" : ""}</td><td class="n">${x.staff_permanent ?? ""}</td><td style="white-space:normal;min-width:280px">${x.role || ""}</td></tr>`)}</tbody></table></div></section>`}
        ${(w.systems || []).length > 0 && html`<section class="timeline-wrap"><div class="section-rule"><h2>Systèmes d'information</h2></div>
          <ul class="people">${w.systems.map((x) => html`<li><div class="people__name">${x.name} ${x.schema && html`<span class="tag mono">${x.schema}</span>`}</div><${Markdown} src=${x.knows_md || ""} className="prose prose--sans" />${x.does_not_know_md && html`<p class="faint" style="font-size:var(--text-sm)"><b>Ne sait pas :</b> ${x.does_not_know_md}</p>`}</li>`)}</ul></section>`}
        ${(w.history || []).length > 0 && html`<section class="timeline-wrap"><div class="section-rule"><h2>Historique</h2></div>
          <ol class="timeline">${w.history.map((h) => html`<li><span class="mono">${h.date ?? h.year}</span><span>${h.event}</span></li>`)}</ol></section>`}
      </div>`}
      ${section === "organisation" && html`<div>
        <${OrgChart} departments=${w.departments || []} people=${w.people || []} />
        <div class="section-rule"><h2>Interlocuteurs</h2></div>
        <ul class="people">${(w.people || []).map((p) => html`<li><div class="people__name">${p.name}</div><div class="faint">${p.role}${p.interlocutor ? " · interlocuteur de mission" : ""}</div>${p.profile_md ? html`<${Markdown} src=${p.profile_md} className="prose prose--sans" />` : html`<p>${p.stance || ""}</p>`}</li>`)}</ul>
      </div>`}
      ${section === "processus" && html`<div class="processes">${(w.processes || []).map((p) => html`<section class="process">
        <h2 class="process__name">${p.name}</h2>
        ${p.steps_md ? html`<${Markdown} src=${p.steps_md} />${(p.systems || []).length > 0 && html`<p class="faint">Systèmes : ${p.systems.join(", ")}</p>`}`
          : html`<ol class="process__steps">${(p.steps || []).map((s, i) => html`<li><span class="mono faint">${String(i + 1).padStart(2, "0")}</span>${typeof s === "string" ? s : s.label || s.name}</li>`)}</ol>`}
      </section>`)}${!(w.processes || []).length && html`<${Empty} compact title="Processus non renseignés" />`}</div>`}
      ${section === "documents" && html`<${Documents} worldId=${wid} />`}
      ${section === "systeme" && html`<${SystemView} worldId=${wid} />`}
    </div>
  </div>`;
}
