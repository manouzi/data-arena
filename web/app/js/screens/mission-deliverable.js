// Livrable structuré (CONTRACTS §7), découpé en cinq jalons : indicateur → localisation → causes → décisions → mémo.
// Brouillon enregistré automatiquement côté serveur (GET/PUT /runs/{id}/draft, prioritaire) ; localStorage ne sert que
// de tampon hors ligne. La soumission envoie le brouillon stocké ({confirm_reveal: true}). Chaque jalon a son bouton « Vérifier ce jalon » :
// vérification serveur (POST /runs/{id}/milestones/{mid}/check → {ok, message_md}, sans révéler de cause) quand la mission
// définit un jalon pour cette étape, sinon contrôle de complétude local, signalé comme tel.
import { html } from "../lib/h.js";
import { useState, useEffect, useRef } from "preact/hooks";
import { api } from "../api.js";
import { missingLabel, draftChanged, foreignQueryIds } from "../normalize.js";
import { toast, download, Empty, Markdown, plural } from "../ui.js";

const SCOPE = [["warehouse", "Entrepôt"], ["carrier", "Transporteur"], ["region", "Région"], ["segment", "Segment client"], ["service_level", "Niveau de service"]];
const emptyCause = () => ({ category: "", scope: { warehouse: null, carrier: null, region: null, segment: null, service_level: null }, start_month: "", impact_pts: null, confidence: "moyenne", evidence_md: "", query_ids: [] });
const emptyScope = () => ({ warehouse: null, carrier: null, region: null, segment: null, service_level: null });
const emptyRejected = () => ({ category: "", scope: emptyScope(), reason_md: "", query_ids: [] });
const REJECT_MIN_WORDS = 15;
// Grille d'auto-évaluation du mémo : fournie par l'API seulement pour une tentative soumise (ses libellés viennent du
// corrigé). Avant la soumission, l'auto-évaluation se fait donc sur la page d'évaluation.
const criteria = (mission) => (mission.self_assessment_criteria || []).filter((c) => !c.section || c.section === "memo");

// Valeurs possibles des périmètres, tirées des données (dictionnaire + SELECT DISTINCT sur la plus petite table qui porte
// la colonne) : aucune liste écrite à la main, donc rien qui oriente l'enquête.
const SCOPE_COLUMNS = { warehouse: /^warehouse_id$/, carrier: /^carrier_id$/, region: /^region_id$/, segment: /^segment$/, service_level: /^service_level$/ };
const LABEL_COLUMNS = ["name", "label", "city", "region_name", "carrier_name", "warehouse_name"];
let scopeCache = null;
export function scopeValues() {
  if (scopeCache) return scopeCache;
  scopeCache = (async () => {
    const sc = await api.schema();
    const tables = (sc.schemas || []).flatMap((s) => (s.tables || []).map((t) => ({ ...t, schema: s.name })));
    const out = {};
    for (const [key, re] of Object.entries(SCOPE_COLUMNS)) {
      const cands = tables.filter((t) => t.kind !== "view" && (t.columns || []).some((c) => re.test(c.name)));
      if (!cands.length) continue;
      cands.sort((a, b) => (a.estimated_rows ?? 1e12) - (b.estimated_rows ?? 1e12));
      const t = cands[0];
      const col = t.columns.find((c) => re.test(c.name)).name;
      // libellé seulement pour une table de référence (la colonne est sa clé, en première position)
      const lab = t.columns[0]?.name === col ? (t.columns || []).map((c) => c.name).find((n) => LABEL_COLUMNS.includes(n) && n !== col) : null;
      try {
        const r = await api.query(`SELECT DISTINCT ${col} AS v${lab ? `, ${lab} AS l` : ""} FROM ${t.schema}.${t.name} WHERE ${col} IS NOT NULL ORDER BY 1 LIMIT 60`);
        const rows = r.rows || [];
        const cols = (r.columns || []).map((c) => (typeof c === "string" ? c : c.name));
        const vi = cols.indexOf("v"), li = cols.indexOf("l");
        out[key] = rows.map((row) => (Array.isArray(row) ? { v: String(row[vi]), l: li >= 0 ? row[li] : null } : { v: String(row.v), l: row.l ?? null }));
      } catch { /* colonne illisible : champ libre */ }
    }
    return out;
  })().catch(() => ({}));
  return scopeCache;
}

// Mois proposés : les 24 mois qui précèdent la date de la mission, libellés en français (le champ natif « month »
// suit la langue du navigateur).
function monthsFor(mission) {
  const end = /^\d{4}-\d{2}/.test(mission.today || "") ? mission.today.slice(0, 7) : new Date().toISOString().slice(0, 7);
  let [y, m] = end.split("-").map(Number);
  const out = [];
  for (let i = 0; i < 24; i++) {
    const v = `${y}-${String(m).padStart(2, "0")}`;
    out.push([v, new Date(y, m - 1, 1).toLocaleDateString("fr-FR", { month: "long", year: "numeric" })]);
    if (--m === 0) { m = 12; y--; }
  }
  return out;
}
function MonthSelect({ mission, value, onChange, id }) {
  const ms = monthsFor(mission);
  return html`<select class="select" id=${id} value=${value || ""} onChange=${(e) => onChange(e.currentTarget.value)}>
    <option value="">— mois —</option>
    ${value && !ms.some(([v]) => v === value) && html`<option value=${value}>${value}</option>`}
    ${ms.map(([v, l]) => html`<option value=${v}>${l}</option>`)}
  </select>`;
}

// Périmètre : mêmes listes déroulantes pour les causes et les pistes écartées (valeurs lues dans les données).
function ScopeFields({ scope, scopes, onChange, idp }) {
  return html`<div class="scope"><span class="label">Périmètre (laisser vide = tous)</span><div class="grid-5">${SCOPE.map(([k, l]) => html`<label class="field"><span>${l}</span>${scopes[k]?.length
    ? html`<select class="select mono" data-scope=${idp + k} value=${scope[k] || ""} onChange=${(e) => onChange(k, e.currentTarget.value || null)}>
        <option value="">— tous —</option>
        ${scope[k] && !scopes[k].some((x) => x.v === scope[k]) && html`<option value=${scope[k]}>${scope[k]}</option>`}
        ${scopes[k].map((x) => html`<option value=${x.v}>${x.l && x.l !== x.v ? `${x.v} · ${x.l}` : x.v}</option>`)}
      </select>`
    : html`<input class="input mono" data-scope=${idp + k} value=${scope[k] || ""} onInput=${(e) => onChange(k, e.currentTarget.value)} />`}</label>`)}</div>
  <p class="faint" style="margin:0;font-size:var(--text-xs)">Valeurs lues dans les données (tables de référence).</p></div>`;
}

// Sélecteur de preuves : les requêtes du journal (les plus récentes d'abord), cochées par identifiant (query_ids).
// Une requête que la plateforme juge non recevable comme preuve (aucune table métier lue, rien d'agrégé) est signalée.
const sqlLine = (q) => (q.sql || "").replace(/--[^\n]*/g, " ").replace(/\s+/g, " ").trim();
function QueryPicker({ queries, ids, onChange, missionId, testid }) {
  const [filter, setFilter] = useState("");
  const ok = queries.filter((q) => !q.error).slice().reverse();
  // identifiants cités absents du journal de cette tentative (copiés d'une autre tentative, par exemple)
  const known = new Set(queries.map((q) => q.query_id));
  const foreign = ids.filter((x) => !known.has(x));
  const foreignRows = foreign.length > 0 && html`<ul class="qpick__list qpick__list--foreign" data-testid=${testid + "-foreign"}>${foreign.map((qid) => html`<li class="qpick__item is-on is-foreign"><label>
      <input type="checkbox" checked onChange=${() => onChange(ids.filter((x) => x !== qid))} />
      <span class="qpick__id mono">${qid}</span><span class="qpick__sql">Pas dans le journal de cette tentative : ne compte pas comme preuve. Décochez-la et citez une requête relancée ici.</span>
    </label></li>`)}</ul>`;
  if (!ok.length) return foreign.length ? html`<div class="qpick">${foreignRows}</div>` :  html`<p class="faint qpick__empty" data-testid=${testid + "-empty"}>Aucune requête réussie au journal pour l'instant. Interrogez les données dans l'<a href=${`#/missions/${missionId}/sql`}>explorateur SQL</a> : chaque requête exécutée apparaît ici et peut être citée comme preuve (inutile de la sauvegarder).</p>`;
  const f = filter.trim().toLowerCase();
  const shown = ok.filter((q) => ids.includes(q.query_id) || !f || `${q.query_id} ${q.saved_as || ""} ${q.sql || ""}`.toLowerCase().includes(f));
  const toggle = (qid, on) => onChange(on ? [...ids, qid] : ids.filter((x) => x !== qid));
  return html`<div class="qpick" data-testid=${testid}>
    ${foreignRows}
    ${ok.length > 6 && html`<input class="input qpick__filter" type="search" placeholder="Filtrer par identifiant, nom ou texte SQL" value=${filter} onInput=${(e) => setFilter(e.currentTarget.value)} aria-label="Filtrer les requêtes" />`}
    <ul class="qpick__list">${shown.map((q) => html`<li class=${"qpick__item" + (ids.includes(q.query_id) ? " is-on" : "") + (q.evidence === false ? " is-weak" : "")}><label>
      <input type="checkbox" value=${q.query_id} checked=${ids.includes(q.query_id)} onChange=${(e) => toggle(q.query_id, e.currentTarget.checked)} />
      <span class="qpick__id mono">${q.query_id}</span>${q.saved_as && html`<b class="qpick__name">${q.saved_as}</b>`}
      <span class="qpick__sql mono" title=${q.sql}>${sqlLine(q).slice(0, 110)}${sqlLine(q).length > 110 ? "…" : ""}</span>
      ${q.row_count != null && html`<span class="faint qpick__rows">${q.row_count} ligne${q.row_count > 1 ? "s" : ""}</span>`}
      ${q.evidence === false && html`<span class="tag tag--warn" title="Une preuve doit lire les tables des systèmes sources et agréger ou renvoyer plusieurs lignes.">preuve faible</span>`}
    </label></li>`)}</ul>
    <p class="faint" style="margin:0;font-size:var(--text-xs)">${ids.length ? `${ids.length} requête${ids.length > 1 ? "s" : ""} citée${ids.length > 1 ? "s" : ""}.` : "Aucune requête citée."}</p>
  </div>`;
}

// Résumé d'une étape, pour comparer deux versions du brouillon section par section.
function stepSummary(step, d) {
  if (step === "kpi") return [d.kpi.definition_id, d.kpi.month, d.kpi.official_value_check, d.kpi.corrected_value].filter(filled).join(" · ") || "vide";
  if (step === "localisation") { const n = d.causes.filter((c) => Object.values(c.scope).some(filled) || c.start_month).length; return n ? `${plural(n, "dégradation localisée", "dégradations localisées")}` : "vide"; }
  if (step === "causes") { const n = d.causes.filter((c) => c.category).length; return `${plural(n, "cause")}, ${plural(d.rejected.length, "piste écartée", "pistes écartées")}`; }
  if (step === "decisions") return `${plural(d.decisions.selected.length, "décision")} · justification de ${plural(words(d.decisions.justification_md), "mot")}`;
  const w = words(d.memo_md);
  return w ? `${plural(w, "mot")} : « ${d.memo_md.trim().slice(0, 70)}${d.memo_md.trim().length > 70 ? "…" : ""} »` : "vide";
}

export const STEPS = [
  ["kpi", "Indicateur", "Recalculez la valeur publiée, puis donnez votre définition et la valeur qu'elle produit."],
  ["localisation", "Localisation", "Où et depuis quand ? Pour chaque dégradation repérée : le périmètre (entrepôt, transporteur, région, segment, niveau de service) et le mois de début."],
  ["causes", "Causes", "Pour chaque dégradation localisée : la catégorie de cause, l'impact chiffré, la confiance et les preuves. Ajoutez les pistes écartées. Une cause affirmée sans fondement est pénalisée."],
  ["decisions", "Décisions", "Elles seront rejouées dans le simulateur et comparées à « ne rien faire » et à l'enveloppe budgétaire."],
  ["memo", "Mémo", "300 mots au plus pour la direction, puis votre auto-évaluation guidée."],
];

export function emptyDraft(mission) {
  const crit = criteria(mission);
  return {
    kpi: { definition_id: "", definition_md: "", official_value_check: null, corrected_value: null, month: "" },
    causes: [emptyCause()],
    rejected: [],
    decisions: { selected: [], justification_md: "", free_text_md: "" },
    memo_md: "",
    self_assessment: Object.fromEntries(crit.map((c) => [c.id, null])),
  };
}

const catOptions = (mission) => (mission.cause_categories || []).map((x) => (typeof x === "string" ? html`<option>${x}</option>` : html`<option value=${x.id}>${x.label}</option>`));
const costLabel = (o) => o.cost_hint || (o.cost_eur_month != null ? `≈ ${Number(o.cost_eur_month).toLocaleString("fr-FR")} € / mois` : o.cost_note || "");
const words = (s) => (s || "").trim().split(/\s+/).filter(Boolean).length;
const num = (v) => (v === "" || v == null ? null : Number(String(v).replace(",", ".")));
const filled = (v) => v !== null && v !== undefined && String(v).trim() !== "";

/** Livrable au format §7 (nombres convertis, lignes vides retirées). */
export function payloadOf(d) {
  return {
    ...d,
    kpi: { ...d.kpi, official_value_check: num(d.kpi.official_value_check), corrected_value: num(d.kpi.corrected_value) },
    causes: d.causes.filter((c) => c.category || Object.values(c.scope).some(filled)).map((c) => ({ ...c, impact_pts: num(c.impact_pts), scope: Object.fromEntries(Object.entries(c.scope).map(([k, v]) => [k, v || null])) })),
    rejected: d.rejected.filter((r) => r.category).map((r) => ({ ...r, scope: Object.fromEntries(Object.entries(r.scope || {}).map(([k, v]) => [k, v || null])), query_ids: r.query_ids || [] })),
  };
}
/** Contenu propre à une étape (sert d'empreinte pour savoir si elle a changé depuis sa vérification). */
function stepContent(step, d) {
  if (step === "kpi") return d.kpi;
  if (step === "localisation") return d.causes.map((c) => [c.scope, c.start_month]);
  if (step === "causes") return [d.causes.map((c) => [c.category, c.impact_pts, c.confidence, c.evidence_md, c.query_ids]), d.rejected];
  if (step === "decisions") return d.decisions;
  return [d.memo_md];
}

/** État de chaque jalon : "vide" | "en cours" | "complet". */
export function stepState(d) {
  const k = d.kpi;
  const kpiN = [k.definition_md, k.official_value_check, k.corrected_value, k.month].filter(filled).length;
  const locN = d.causes.filter((c) => Object.values(c.scope).some(filled) && c.start_month).length;
  const locAny = d.causes.some((c) => Object.values(c.scope).some(filled) || c.start_month);
  const cauOk = d.causes.some((c) => c.category && filled(c.impact_pts) && c.evidence_md);
  const cauAny = d.causes.some((c) => c.category || c.evidence_md) || d.rejected.length > 0;
  const decOk = (d.decisions.selected.length > 0 || filled(d.decisions.free_text_md)) && filled(d.decisions.justification_md);
  const decAny = d.decisions.selected.length > 0 || filled(d.decisions.justification_md) || filled(d.decisions.free_text_md);
  const memoOk = words(d.memo_md) >= 30 && words(d.memo_md) <= 300;
  const memoAny = words(d.memo_md) > 0;
  const st = (ok, any) => (ok ? "complet" : any ? "en cours" : "vide");
  return { kpi: st(kpiN === 4, kpiN > 0), localisation: st(locN > 0, locAny), causes: st(cauOk, cauAny), decisions: st(decOk, decAny), memo: st(memoOk, memoAny) };
}

function localCheck(step, d) {
  const s = stepState(d)[step];
  if (s === "complet") return { ok: null, local: true, message_md: "Étape complète (contrôle de forme local : la plateforme ne vérifie pas le fond de cette étape avant la soumission)." };
  const missing = {
    kpi: "Renseignez la définition, le mois, le recalcul et la valeur corrigée.",
    localisation: "Indiquez au moins un périmètre et un mois de début.",
    causes: "Il faut au moins une cause avec catégorie, impact chiffré et preuves.",
    decisions: "Choisissez au moins une décision (ou une décision libre) et justifiez-la.",
    memo: "Le mémo doit compter entre 30 et 300 mots.",
  }[step];
  return { ok: false, local: true, message_md: missing };
}

// Fusionne un brouillon enregistré avec la forme attendue (grille d'auto-évaluation de la mission comprise).
function hydrate(mission, saved, sa) {
  const base = emptyDraft(mission);
  if (!saved || typeof saved !== "object") return base;
  const out = { ...base, ...saved, kpi: { ...base.kpi, ...(saved.kpi || {}) }, decisions: { ...base.decisions, ...(saved.decisions || {}) } };
  out.causes = (saved.causes?.length ? saved.causes : base.causes).map((c) => ({ ...emptyCause(), ...c, scope: { ...emptyCause().scope, ...(c.scope || {}) }, query_ids: c.query_ids || [] }));
  out.rejected = (saved.rejected || []).map((r) => ({ ...emptyRejected(), ...r, scope: { ...emptyScope(), ...(r.scope || {}) }, query_ids: r.query_ids || [] }));
  // nombres du livrable stocké → saisie à la française (virgule décimale)
  const fr = (v) => (typeof v === "number" ? String(v).replace(".", ",") : v);
  out.kpi.official_value_check = fr(out.kpi.official_value_check);
  out.kpi.corrected_value = fr(out.kpi.corrected_value);
  out.causes = out.causes.map((c) => ({ ...c, impact_pts: fr(c.impact_pts) }));
  const prev = { ...(saved.self_assessment || {}), ...(sa || {}) };
  out.self_assessment = Object.fromEntries(Object.keys(base.self_assessment).map((k) => [k, prev[k] ?? null]));
  return out;
}
const fp = (o) => JSON.stringify(o);
const hhmmss = (iso) => new Date(iso).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function Deliverable({ mission, run, runId, reloadRun }) {
  const key = `da.draft.${runId}`;
  const [d, setD] = useState(() => { try { return hydrate(mission, JSON.parse(localStorage.getItem(key))); } catch { return emptyDraft(mission); } });
  const [savedAt, setSavedAt] = useState(() => localStorage.getItem(key + ".at"));
  // enregistrement : "inconnu" | "serveur" | "local" (le serveur ne gère pas les brouillons) | "appareil" (serveur injoignable)
  const [store, setStore] = useState("inconnu");
  const [scopes, setScopes] = useState({});
  const [confirmed, setConfirmed] = useState(false);
  const [missing, setMissing] = useState(null);
  const [verifiedFp, setVerifiedFp] = useState(() => { try { return JSON.parse(localStorage.getItem(key + ".vfp")) || {}; } catch { return {}; } });
  const [step, setStep] = useState(() => localStorage.getItem(key + ".step") || "kpi");
  const [checks, setChecks] = useState(() => ({ ...(run.milestones || {}) }));
  const [checking, setChecking] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const dlg = useRef(null);
  const locked = run.status === "submitted";
  const first = useRef(true);
  const dirty = useRef(false); // modifié localement depuis le dernier envoi au serveur
  const baseVersion = useRef(null); // version du brouillon serveur sur laquelle reposent nos modifications
  const [conflict, setConflict] = useState(null); // 409 : {version, draft} enregistrés ailleurs entre-temps
  const [showDiff, setShowDiff] = useState(false);
  const [srvChanged, setSrvChanged] = useState(null); // signal serveur par étape {kpi: true|false…}, null si absent
  const [srvForeign, setSrvForeign] = useState(null); // foreign_query_ids renvoyés par GET/PUT draft
  const [srvForeignMsg, setSrvForeignMsg] = useState(null); // foreign_query_message (texte du serveur)
  const milestonesN = mission.milestones || [];
  const takeSignal = (srv) => {
    if (srv && "foreign_query_ids" in srv) { setSrvForeign(srv.foreign_query_ids); setSrvForeignMsg(srv.foreign_query_message || null); }
    const c = draftChanged(srv, milestonesN); if (c) setSrvChanged(c); return !!c;
  };
  // Chargement : le brouillon serveur est prioritaire, sauf s'il est plus ancien qu'une modification locale non envoyée.
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const srv = await api.draft(runId);
        if (!live) return;
        if (!srv) { setStore("local"); return; }
        setStore("serveur");
        if (srv.version != null) baseVersion.current = srv.version;
        takeSignal(srv);
        const localAt = localStorage.getItem(key + ".at");
        const pending = localStorage.getItem(key + ".pending") === "1";
        if (srv.deliverable && !(pending && localAt && (!srv.updated_at || localAt > srv.updated_at))) {
          first.current = true;
          setD(hydrate(mission, srv.deliverable, srv.self_assessment));
          if (srv.updated_at) setSavedAt(srv.updated_at);
        } else if (pending && !locked) { dirty.current = true; pushDraft(); }
      } catch { if (live) setStore("appareil"); }
    })();
    scopeValues().then((v) => live && setScopes(v));
    return () => { live = false; };
  }, [runId]);
  const refreshSignal = async () => { try { const srv = await api.draft(runId); if (srv) takeSignal(srv); } catch { /* signal indisponible */ } };
  const conflictRef = useRef(null);
  conflictRef.current = conflict;
  // Envoi du brouillon avec sa version de base. Renvoie true, false, ou "conflit" (409 : une autre page a enregistré).
  const pushDraft = async (draft, { force = false } = {}) => {
    const cur = draft || dRef.current;
    if (conflictRef.current && !force) return "conflit"; // rien n'est envoyé tant que le conflit n'est pas tranché
    try {
      const r = await api.saveDraft(runId, payloadOf(cur), cur.self_assessment, baseVersion.current);
      dirty.current = false;
      if (r?.version != null) baseVersion.current = r.version;
      localStorage.removeItem(key + ".pending");
      setStore("serveur");
      setSavedAt(r?.updated_at || new Date().toISOString());
      if (!takeSignal(r) && (srvChanged || milestonesN.length)) refreshSignal();
      return true;
    } catch (e) {
      const det = e.detail && typeof e.detail === "object" ? e.detail : {};
      if (e.status === 409 && det.current_version != null) {
        const cd = det.current_draft || {};
        setConflict({ version: det.current_version, draft: cd.deliverable !== undefined ? cd : { deliverable: cd }, at: cd.updated_at || null });
        setShowDiff(false);
        return "conflit";
      }
      if (e.status === 409) return false; // tentative soumise : lecture seule
      setStore(e.status === 404 || e.status === 405 ? "local" : "appareil");
      return false;
    }
  };
  const dRef = useRef(d);
  dRef.current = d;
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (locked) return;
    dirty.current = true;
    const t = setTimeout(() => {
      localStorage.setItem(key, JSON.stringify(d));
      localStorage.setItem(key + ".pending", "1");
      const at = new Date().toISOString();
      localStorage.setItem(key + ".at", at);
      if (store !== "serveur") setSavedAt(at);
    }, 400);
    const t2 = store === "local" ? null : setTimeout(() => pushDraft(d), 1200);
    return () => { clearTimeout(t); if (t2) clearTimeout(t2); };
  }, [d]);
  useEffect(() => { localStorage.setItem(key + ".step", step); }, [step]);
  const up = (path, value) => setD((prev) => {
    const next = structuredClone(prev);
    let o = next; const ks = path.split(".");
    ks.slice(0, -1).forEach((k) => (o = o[k]));
    o[ks[ks.length - 1]] = value;
    return next;
  });
  // Conflit de brouillon : garder ma version (réécrit par-dessus la version la plus récente, en connaissance de cause)
  // ou reprendre la version la plus récente (mes modifications non enregistrées sont abandonnées).
  const theirs = conflict ? hydrate(mission, conflict.draft.deliverable, conflict.draft.self_assessment) : null;
  const keepMine = async () => {
    baseVersion.current = conflict.version;
    conflictRef.current = null;
    setConflict(null);
    const r = await pushDraft(dRef.current, { force: true });
    if (r === true) toast("Votre version est enregistrée : elle remplace la version la plus récente.");
  };
  const takeTheirs = () => {
    baseVersion.current = conflict.version;
    first.current = true; // pas de réenvoi : c'est déjà la version du serveur
    setD(theirs);
    localStorage.setItem(key, JSON.stringify(theirs));
    localStorage.removeItem(key + ".pending");
    if (conflict.at) setSavedAt(conflict.at);
    takeSignal(conflict.draft);
    conflictRef.current = null;
    setConflict(null);
    toast("Version la plus récente reprise.");
  };
  const queries = run.queries || [];
  const foreign = foreignQueryIds(srvForeign, d, queries);
  const foreignNote = foreign.length > 0 && html`<div class="callout callout-attention" data-title="Requêtes d'une autre tentative" data-testid="foreign-queries">
    ${srvForeignMsg ? html`${srvForeignMsg} <span class="mono">(${foreign.join(", ")})</span>` : html`${plural(foreign.length, "requête citée n'appartient", "requêtes citées n'appartiennent")} pas à cette tentative : <span class="mono">${foreign.join(", ")}</span>. Chaque tentative a son propre journal : ces identifiants ne comptent pas comme preuves. Relancez les requêtes ici, puis citez les nouveaux identifiants.`}</div>`;
  const states = stepState(d);
  const doneCount = Object.values(states).filter((s) => s === "complet").length;
  const milestones = mission.milestones || [];
  const options = (run.decision_options || []).length ? run.decision_options : mission.decision_options || [];
  const payload = () => payloadOf(d);

  // Vérification d'un jalon : serveur pour les jalons déclarés par la mission, local sinon.
  // Livrable partiel envoyé au serveur pour un jalon « grid » : seulement la section concernée.
  const partial = (section, draft = d) => {
    const full = payloadOf(draft);
    if (section === "kpi") return { kpi: full.kpi };
    if (section === "causes") return { causes: full.causes, rejected: full.rejected };
    if (section === "decisions") return { decisions: full.decisions };
    if (section === "memo") return { memo_md: full.memo_md };
    return full;
  };
  const verify = async () => {
    setChecking(true);
    const ms = milestones.filter((m) => m.section === step);
    const results = [];
    if (!ms.length) results.push({ id: step, title: "Complétude", ...localCheck(step, d) });
    for (const m of ms) {
      try {
        const r = await api.checkMilestone(runId, m.id, m.check_kind && m.check_kind !== "grid" ? null : partial(m.deliverable_section || m.section));
        const ok = r.ok ?? (r.status === "ok" ? true : r.status === "ecart" ? false : null);
        results.push({ id: m.id, title: m.title, ok, partial: r.partial, message_md: r.message_md, incomplete: r.status === "incomplet", attempts: r.attempts, max_attempts: r.max_attempts });
      } catch (e) {
        const msg = e.status === 404 ? "Vérification indisponible sur ce serveur." : e.status === 409 ? "Nombre maximal de vérifications atteint pour ce jalon : la réponse sera évaluée à la soumission." : e.message;
        results.push({ id: m.id, title: m.title, ok: null, message_md: msg, error: true });
      }
    }
    setChecks((c) => ({ ...c, ["step:" + step]: { results, at: new Date().toISOString() } }));
    // empreinte du contenu vérifié : la soumission signale ce qui a changé depuis
    const vf = { ...verifiedFp, [step]: fp(stepContent(step, d)) };
    setVerifiedFp(vf);
    localStorage.setItem(key + ".vfp", JSON.stringify(vf));
    setChecking(false);
    reloadRun();
    if (store === "serveur") { if (dirty.current) await pushDraft(); await refreshSignal(); }
  };
  // Ouverture de la boîte de soumission : dernier état envoyé, puis signal « modifié » relu sur le serveur.
  const openSubmit = async () => {
    if (store === "serveur" && !conflict) { await pushDraft(); await refreshSignal(); }
    dlg.current?.showModal();
  };
  const submit = async () => {
    setSubmitting(true);
    setMissing(null);
    try {
      let res;
      // le serveur soumet ce qu'il a stocké : on lui envoie d'abord le dernier état
      const pushed = store === "serveur" ? await pushDraft(d) : false;
      if (pushed === "conflit") { dlg.current?.close(); toast("Le brouillon a été modifié ailleurs : choisissez d'abord la version à garder.", "bad"); setSubmitting(false); return; }
      const serverDraft = pushed === true;
      try {
        res = await api.submit(runId, payload(), { serverDraft });
      } catch (e) {
        // serveur sans brouillon stocké : repli sur l'envoi du livrable complet
        if (serverDraft && e.status === 422 && !Array.isArray(e.detail?.missing)) res = await api.submit(runId, payload());
        else throw e;
      }
      localStorage.removeItem(key + ".pending");
      dlg.current?.close();
      toast(res?.foreign_query_ids?.length ? "Livrable soumis. " + (res.foreign_query_message || `Requêtes d'une autre tentative : ${res.foreign_query_ids.join(", ")}.`) : "Livrable soumis.", res?.foreign_query_ids?.length ? "bad" : undefined);
      await reloadRun();
      location.hash = `#/evaluation/${runId}`;
    } catch (e) {
      if (e.status === 422 && Array.isArray(e.detail?.missing)) setMissing(e.detail.missing);
      else toast("Soumission impossible : " + e.message, "bad");
    }
    setSubmitting(false);
  };
  // « Modifié depuis la vérification » : signal du serveur par étape quand il l'expose, sinon empreinte locale.
  // Une étape jamais vérifiée n'est jamais signalée.
  const changedStep = (k) => (srvChanged ? srvChanged[k] === true : !!verifiedFp[k] && verifiedFp[k] !== fp(stepContent(k, d)));
  const changedSinceCheck = STEPS.filter(([k]) => changedStep(k)).map(([, l]) => l);
  const idx = STEPS.findIndex(([k]) => k === step);
  const [, title, intro] = STEPS[idx];
  const checked = checks["step:" + step];
  const verdict = (r) => (r.ok === true ? ["conforme", "good"] : r.partial ? ["partiel", "warn"] : r.ok === false ? [r.local ? "incomplet" : "pas encore", r.local ? "warn" : "bad"] : r.error ? ["indisponible", ""] : r.incomplete ? ["incomplet", "warn"] : ["complet", "good"]);
  const stepVerified = (k) => { const c = checks["step:" + k]; return c && c.results.every((r) => r.ok !== false && !r.error); };

  return html`<form class="deliverable" onSubmit=${(e) => e.preventDefault()}>
    <div class="deliverable__status">
      <div><span class="label">Jalons complets</span> <span class="num">${doneCount}/${STEPS.length}</span></div>
      <span class="faint" aria-live="polite" data-testid="draft-status">${locked ? "Tentative soumise : lecture seule" : conflict ? "Enregistrement suspendu : choisissez la version à garder" : !savedAt ? "Brouillon non modifié" : store === "serveur" ? `Brouillon enregistré sur le serveur à ${hhmmss(savedAt)}` : `Brouillon enregistré sur cet appareil à ${hhmmss(savedAt)}${store === "appareil" ? " (serveur injoignable : nouvel essai à la prochaine modification)" : store === "local" ? " (ce serveur ne conserve pas encore les brouillons)" : ""}`}</span>
      <button type="button" class="btn btn--sm btn--ghost" onClick=${() => download(`livrable-${runId}.json`, JSON.stringify(payload(), null, 2), "application/json")}>Exporter le brouillon</button>
    </div>

    <ol class="stepper" aria-label="Jalons du livrable">
      ${STEPS.map(([k, l], i) => html`<li class=${"stepper__item is-" + states[k].replace(" ", "-") + (k === step ? " is-current" : "")}>
        <button type="button" onClick=${() => setStep(k)} aria-current=${k === step ? "step" : undefined}>
          <span class="stepper__n mono">${i + 1}</span>
          <span class="stepper__label">${l}</span>
          <span class="stepper__state">${states[k]}${changedStep(k) ? html` · <span class="stepper__changed" data-testid=${"changed-" + k}>modifié</span>` : stepVerified(k) ? " · vérifié" : ""}</span>
        </button>
      </li>`)}
    </ol>

    <fieldset disabled=${locked} class="deliverable__fields">
    ${conflict && html`<div class="callout callout-attention draft-conflict" data-title="Brouillon modifié ailleurs" role="alert" data-testid="draft-conflict">
      <p style="margin:0">Une autre page (autre onglet ou autre navigateur) a enregistré ce brouillon${conflict.at ? ` à ${hhmmss(conflict.at)}` : ""}. Rien n'a été écrasé : l'enregistrement automatique est suspendu jusqu'à votre choix.</p>
      <div class="draft-conflict__actions">
        <button type="button" class="btn btn--primary btn--sm" data-testid="conflict-keep" onClick=${keepMine}>Garder ma version</button>
        <button type="button" class="btn btn--sm" data-testid="conflict-take" onClick=${takeTheirs}>Reprendre la version la plus récente</button>
        <button type="button" class="btn btn--ghost btn--sm" data-testid="conflict-diff" aria-expanded=${showDiff} onClick=${() => setShowDiff(!showDiff)}>${showDiff ? "Masquer" : "Voir"} la différence par section</button>
      </div>
      ${showDiff && html`<div class="table-wrap"><table class="data-table draft-conflict__diff" data-testid="conflict-table"><thead><tr><th>étape</th><th>ma version (cette page)</th><th>version la plus récente</th><th></th></tr></thead>
        <tbody>${STEPS.map(([k, l]) => { const same = fp(stepContent(k, d)) === fp(stepContent(k, theirs)); return html`<tr class=${same ? "" : "is-diff"}>
          <td>${l}</td><td>${stepSummary(k, d)}</td><td>${stepSummary(k, theirs)}</td><td>${same ? html`<span class="faint">identique</span>` : html`<span class="tag tag--warn">différente</span>`}</td></tr>`; })}</tbody></table></div>`}
    </div>`}
    <section class="dsec" aria-labelledby="dsec-title">
      <header><span class="dsec__n mono">${idx + 1}</span><div><h2 id="dsec-title">${title}</h2><p class="muted">${intro}</p></div></header>

      ${step === "kpi" && html`
        <div class="grid-2">
          <label class="field"><span>Nom court de votre définition</span><input class="input" value=${d.kpi.definition_id} onInput=${(e) => up("kpi.definition_id", e.currentTarget.value)} placeholder="ex. taux_corrige_v1" /></label>
          <label class="field"><span>Mois de référence</span><${MonthSelect} mission=${mission} value=${d.kpi.month} onChange=${(v) => up("kpi.month", v)} /></label>
          <label class="field"><span>Recalcul de la valeur publiée</span><input class="input mono" inputmode="decimal" value=${d.kpi.official_value_check ?? ""} onInput=${(e) => up("kpi.official_value_check", e.currentTarget.value)} placeholder="même unité que le tableau de bord" /></label>
          <label class="field"><span>Valeur selon votre définition</span><input class="input mono" inputmode="decimal" value=${d.kpi.corrected_value ?? ""} onInput=${(e) => up("kpi.corrected_value", e.currentTarget.value)} /></label>
        </div>
        <label class="field"><span>Définition <span class="hint">(numérateur, dénominateur, date de référence, cas exclus)</span></span><textarea class="textarea" value=${d.kpi.definition_md} onInput=${(e) => up("kpi.definition_md", e.currentTarget.value)}></textarea></label>`}

      ${step === "localisation" && html`
        ${d.causes.map((c, i) => html`<div class="cause">
          <div class="cause__head"><b>Dégradation ${i + 1}</b>${d.causes.length > 1 && html`<button type="button" class="btn btn--ghost btn--sm btn--danger" onClick=${() => setD((p) => ({ ...p, causes: p.causes.filter((_, k) => k !== i) }))}>Retirer</button>`}</div>
          <${ScopeFields} scope=${c.scope} scopes=${scopes} idp=${`c${i}.`} onChange=${(k, v) => up(`causes.${i}.scope.${k}`, v)} />
          <label class="field" style="max-width:240px"><span>Début (mois)</span><${MonthSelect} mission=${mission} value=${c.start_month} onChange=${(v) => up(`causes.${i}.start_month`, v)} /></label>
        </div>`)}
        <button type="button" class="btn" onClick=${() => setD((p) => ({ ...p, causes: [...p.causes, emptyCause()] }))}>Ajouter une dégradation localisée</button>`}

      ${step === "causes" && html`
        ${foreignNote}
        ${d.causes.map((c, i) => html`<div class="cause">
          <div class="cause__head"><b>Dégradation ${i + 1}</b><span class="faint mono">${Object.entries(c.scope).filter(([, v]) => filled(v)).map(([k, v]) => `${k}=${v}`).join(" · ") || "périmètre non localisé"}${c.start_month ? " · depuis " + c.start_month : ""}</span></div>
          <div class="grid-4">
            <label class="field"><span>Catégorie de cause</span><select class="select" value=${c.category} onChange=${(e) => up(`causes.${i}.category`, e.currentTarget.value)}><option value="">— choisir —</option>${catOptions(mission)}</select></label>
            <label class="field"><span>Impact (points)</span><input class="input mono" inputmode="decimal" value=${c.impact_pts ?? ""} onInput=${(e) => up(`causes.${i}.impact_pts`, e.currentTarget.value)} /></label>
            <label class="field"><span>Confiance</span><select class="select" value=${c.confidence} onChange=${(e) => up(`causes.${i}.confidence`, e.currentTarget.value)}>${["haute", "moyenne", "faible"].map((x) => html`<option>${x}</option>`)}</select></label>
          </div>
          <label class="field"><span>Preuves <span class="hint">(ce que montrent vos requêtes)</span></span><textarea class="textarea" rows="3" value=${c.evidence_md} onInput=${(e) => up(`causes.${i}.evidence_md`, e.currentTarget.value)}></textarea></label>
          <div class="field"><span>Requêtes qui appuient cette cause</span>
            <p class="evidence-rule" data-testid="evidence-rule">Une affirmation sans requête qui l'appuie vaut moins : cochez les requêtes du journal qui la démontrent.</p>
            <${QueryPicker} queries=${queries} ids=${c.query_ids} missionId=${mission.id} testid=${"qpick-cause-" + i} onChange=${(v) => up(`causes.${i}.query_ids`, v)} />
          </div>
        </div>`)}
        <div class="section-rule"><h3>Pistes écartées</h3></div>
        <p class="faint" style="margin:0" data-testid="rejected-rule">Une piste écartée à juste titre est créditée si elle précise son <b>périmètre</b>, cite au moins une <b>requête</b> qui l'appuie et donne une raison d'au moins ${REJECT_MIN_WORDS} mots.</p>
        ${d.rejected.map((r, i) => html`<div class="cause rejected" data-testid=${"rejected-" + i}>
          <div class="cause__head"><b>Piste écartée ${i + 1}</b><button type="button" class="btn btn--ghost btn--sm btn--danger" onClick=${() => setD((p) => ({ ...p, rejected: p.rejected.filter((_, k) => k !== i) }))}>Retirer</button></div>
          <label class="field" style="max-width:360px"><span>Catégorie</span><select class="select" value=${r.category} onChange=${(e) => up(`rejected.${i}.category`, e.currentTarget.value)}><option value="">— choisir —</option>${catOptions(mission)}</select></label>
          <${ScopeFields} scope=${r.scope || emptyScope()} scopes=${scopes} idp=${`r${i}.`} onChange=${(k, v) => up(`rejected.${i}.scope.${k}`, v)} />
          <label class="field"><span>Pourquoi l'écarter</span><textarea class="textarea" rows="2" value=${r.reason_md} onInput=${(e) => up(`rejected.${i}.reason_md`, e.currentTarget.value)}></textarea></label>
          <p class=${"wordcount mono" + (words(r.reason_md) && words(r.reason_md) < REJECT_MIN_WORDS ? " over" : "")}>${plural(words(r.reason_md), "mot")} sur ${REJECT_MIN_WORDS} au moins</p>
          <div class="field"><span>Requêtes qui appuient ce rejet</span>
            <${QueryPicker} queries=${queries} ids=${r.query_ids || []} missionId=${mission.id} testid=${"qpick-rejected-" + i} onChange=${(v) => up(`rejected.${i}.query_ids`, v)} />
          </div>
        </div>`)}
        <button type="button" class="btn" onClick=${() => setD((p) => ({ ...p, rejected: [...p.rejected, emptyRejected()] }))}>Ajouter une piste écartée</button>`}

      ${step === "decisions" && html`
        ${options.length === 0
          ? html`<${Empty} compact title="Options de décision pas encore débloquées" body=${(mission.unlock?.decision_options?.note || "Elles apparaissent quand votre diagnostic a assez avancé (jalons précédents).") + (mission.decision_options_count ? ` ${mission.decision_options_count} options vous attendent.` : "") + " En attendant, vous pouvez décrire une décision libre ci-dessous."} />`
          : html`<ul class="decisions">${options.map((o) => html`<li><label>
              <input type="checkbox" checked=${d.decisions.selected.includes(o.id)} onChange=${(e) => up("decisions.selected", e.currentTarget.checked ? [...d.decisions.selected, o.id] : d.decisions.selected.filter((x) => x !== o.id))} />
              <span class="decisions__body"><b class="decisions__title"><code class="decisions__id">${o.id}</code> ${o.label}</b><span class="muted">${o.description || o.description_md || o.summary || ""}</span><span class="faint mono">${costLabel(o)}</span></span></label></li>`)}</ul>`}
        ${mission.budget_envelope_eur_month && html`<p class="faint" style="margin:0">Enveloppe : ${mission.budget_envelope_eur_month.toLocaleString("fr-FR")} € / mois.</p>`}
        <label class="field"><span>Justification</span><textarea class="textarea" value=${d.decisions.justification_md} onInput=${(e) => up("decisions.justification_md", e.currentTarget.value)}></textarea></label>
        <label class="field"><span>Décision libre, hors liste <span class="hint">(facultatif ; auto-évaluée, non rejouée par le simulateur)</span></span><textarea class="textarea" rows="2" value=${d.decisions.free_text_md} onInput=${(e) => up("decisions.free_text_md", e.currentTarget.value)}></textarea></label>`}

      ${step === "memo" && html`
        <label class="field"><span>Mémo à la direction <span class="hint">(ce que vous avez trouvé, ce qu'il faut faire, avec quelle confiance, ce que vous ne savez pas)</span></span><textarea class="textarea memo" rows="10" value=${d.memo_md} onInput=${(e) => up("memo_md", e.currentTarget.value)}></textarea></label>
        <p class=${"wordcount mono" + (words(d.memo_md) > 300 ? " over" : "")}>${plural(words(d.memo_md), "mot")} sur 300${words(d.memo_md) > 300 ? " — trop long" : ""}</p>
        <div class="section-rule"><h3>Auto-évaluation guidée</h3></div>
        ${!criteria(mission).length ? html`<p class="muted" style="margin:0" data-testid="selfassess-later">Vous évaluerez votre mémo <b>après la soumission</b>, sur la page d'évaluation : la grille s'appuie sur le corrigé et orienterait l'enquête si elle était montrée avant.</p>` : html`
        <p class="faint" style="margin:0">Jugement humain : la plateforme ne vérifie pas ces critères et l'affichera comme tel.</p>
        <div class="selfassess">${criteria(mission).map((c) => html`<fieldset class="selfassess__row"><legend>${c.label}</legend>
          <div class="chips">${Array.from({ length: (c.max ?? 3) + 1 }, (_, v) => v).map((v) => html`<label class="chip"><input type="radio" name=${"sa-" + c.id} checked=${d.self_assessment[c.id] === v} onChange=${() => up(`self_assessment.${c.id}`, v)} /> ${v}</label>`)}</div></fieldset>`)}
          <p class="faint" style="font-size:var(--text-xs)">0 = pas du tout · ${criteria(mission)[0]?.max ?? 3} = pleinement.</p>
        </div>`}`}

      <div class="milestone">
        <button type="button" class="btn" onClick=${verify} disabled=${locked || checking}>${checking ? "Vérification…" : "Vérifier ce jalon"}</button>
        <span class="faint">${milestones.some((m) => m.section === step) ? "Vérification par la plateforme, sans révéler de cause." : "Contrôle de complétude local."}</span>
      </div>
      ${checked && html`<ul class="milestone__results" aria-live="polite">${checked.results.map((r) => { const [l, k] = verdict(r); return html`<li><span class=${"tag" + (k ? " tag--" + k : "")}>${l}</span> <b>${r.title}</b>${r.max_attempts ? html` <span class="faint mono">essai ${r.attempts}/${r.max_attempts}</span>` : ""} — <span class="milestone__msg"><${Markdown} src=${r.message_md || ""} className="prose prose--sans prose--inline" /></span></li>`; })}</ul>`}
    </section>
    </fieldset>

    <nav class="stepper__nav" aria-label="Navigation entre jalons">
      ${idx > 0 ? html`<button type="button" class="btn" onClick=${() => setStep(STEPS[idx - 1][0])}>← ${STEPS[idx - 1][1]}</button>` : html`<span></span>`}
      ${idx < STEPS.length - 1 ? html`<button type="button" class="btn btn--primary" onClick=${() => setStep(STEPS[idx + 1][0])}>${STEPS[idx + 1][1]} →</button>`
        : !locked && html`<button type="button" class="btn btn--primary btn--lg" onClick=${openSubmit}>Soumettre le livrable…</button>`}
    </nav>
    ${!locked && idx === STEPS.length - 1 && html`<p class="muted" style="max-width:70ch">${run.mode === "training" ? "Tentative d'entraînement : évaluée, sans effet sur la carte des compétences." : "Première soumission : elle sera évaluée et alimentera votre progression. Vous ne pourrez plus la modifier."}</p>`}

    <dialog ref=${dlg} class="dialog" aria-labelledby="dlg-t">
      <h2 id="dlg-t">Soumettre le livrable ?</h2>
      <p>Jalons complets : <b>${doneCount}/${STEPS.length}</b>. ${doneCount < STEPS.length ? "Les jalons incomplets seront évalués tels quels." : ""}</p>
      ${changedSinceCheck.length > 0 && html`<div class="callout callout-attention" data-title="Modifié depuis la vérification" data-testid="changed-since-check">Ces étapes ont changé depuis leur dernière vérification : <b>${changedSinceCheck.join(", ")}</b>. C'est le contenu actuel qui sera soumis.</div>`}
      ${foreignNote}
      ${missing && html`<div class="callout callout-attention" data-title="Livrable incomplet" data-testid="submit-missing" role="alert">Le serveur refuse la soumission. Il manque :<ul>${missing.map((m) => html`<li>${missingLabel(m)}</li>`)}</ul></div>`}
      <p class="muted">${store === "serveur" ? "Le serveur soumet le brouillon qu'il a enregistré, identique à ce que vous voyez." : "Le livrable affiché est envoyé tel quel."} Après soumission, l'espace passe en lecture seule.</p>
      <label class="confirm"><input type="checkbox" checked=${confirmed} onChange=${(e) => setConfirmed(e.currentTarget.checked)} data-testid="confirm-reveal" />
        <span><b>Soumettre révèle le corrigé : votre tentative ${run.mode === "training" ? "d'entraînement sera close" : "évaluée est définitive"}.</b> ${run.mode === "training" ? "" : "Les tentatives suivantes seront des entraînements, sans effet sur la carte des compétences."}</span></label>
      ${submitting && html`<p class="mono" aria-live="polite">Évaluation en cours : vos décisions sont rejouées dans le simulateur sur plusieurs tirages (jusqu'à une minute)…</p>`}
      <div class="dialog__actions"><button type="button" class="btn" onClick=${() => dlg.current?.close()}>Continuer à travailler</button><button type="button" class="btn btn--primary" onClick=${submit} disabled=${submitting || !confirmed}>${submitting ? "Évaluation…" : "Soumettre"}</button></div>
    </dialog>
  </form>`;
}
