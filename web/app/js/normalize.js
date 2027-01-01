// Adaptation des réponses de l'API réelle (arena/api/README.md, Agent 3) au modèle interne des écrans.
// Chaque fonction est idempotente : elle accepte aussi bien la forme réelle que la forme de la maquette,
// ce qui garde le mode ?mock=1 utilisable sans dupliquer les écrans.

const STATUS = { en_cours: "in_progress", soumise: "submitted" };
export const runStatus = (s) => STATUS[s] || s;

/** Une requête du journal : {id, name, saved, ok, error_message…} → {query_id, saved_as, error…}. */
export function query(q) {
  if (!q || typeof q !== "object") return q;
  return {
    ...q,
    query_id: q.query_id ?? q.id,
    saved_as: q.saved_as !== undefined ? q.saved_as : q.saved ? q.name || q.id : null,
    error: q.error !== undefined ? q.error : q.ok === false ? q.error_message || q.error_kind || "erreur" : null,
  };
}

/** Les jalons de la mission : le moteur range M2 (« Baisse localisée ») dans la section causes ;
 *  l'interface lui réserve l'étape « localisation » du livrable. */
export function milestone(m) {
  const section = m.section || m.deliverable_section;
  const text = `${m.title || ""} ${m.label || ""}`;
  const step = m.step || (section === "causes" && /locali/i.test(text) ? "localisation" : section);
  return { ...m, title: m.title || m.label, section: step, deliverable_section: section };
}

export function mission(m) {
  if (!m || typeof m !== "object") return m;
  return {
    ...m,
    // tentative ouverte : donnée par la liste (current_run_id) ou déduite des tentatives du détail
    active_run: m.active_run ?? (Array.isArray(m.runs) ? ((r) => r && (r.id ?? r.run_id))(m.runs.find((r) => runStatus(r.status) === "in_progress" || r.status === "active")) ?? null : null) ?? m.current_run_id ?? null,
    // la liste des missions donne un nombre de tentatives, le détail une liste
    runs: Array.isArray(m.runs) ? m.runs.map((r) => ({ ...r, run_id: r.run_id ?? r.id, status: runStatus(r.status) })) : [],
    runs_count: Array.isArray(m.runs) ? m.runs.length : m.runs ?? 0,
    summary: m.summary ?? m.subtitle ?? m.objectives?.[0]?.text ?? "",
    milestones: Array.isArray(m.milestones) ? m.milestones.map(milestone) : m.milestones,
    decision_options: m.decision_options || [],
  };
}

/** État d'une tentative. `people` : {id: {name, role}} pour afficher les expéditeurs par leur nom. */
export function run(r, people = {}) {
  if (!r || typeof r !== "object") return r;
  const who = (id) => people[id]?.name || id;
  // questions : {available, asked} → liste unique
  let questions = r.questions;
  if (questions && !Array.isArray(questions)) {
    const asked = (questions.asked || []).map((q) => ({ ...q, to: who(q.to), to_id: q.to, asked: true }));
    const avail = (questions.available || []).filter((q) => !asked.some((a) => a.id === q.id)).map((q) => ({ ...q, to: who(q.to), to_id: q.to, asked: false }));
    questions = [...asked, ...avail];
  }
  // jalons : liste d'états → dictionnaire {id: {ok, at, attempts…}} (forme utilisée par le livrable et la reprise)
  let milestones = r.milestones;
  let milestoneList = r.milestone_list;
  if (Array.isArray(milestones)) {
    milestoneList = milestones;
    milestones = Object.fromEntries(milestones.filter((m) => m.last).map((m) => [m.id, { ok: m.last.ok, at: m.last.checked_at, attempts: m.attempts, max_attempts: m.max_attempts, done: m.done }]));
  }
  const res = r.resume || {};
  const lm = res.last_milestone;
  return {
    ...r,
    status: runStatus(r.status),
    inbox: (r.inbox || []).map((m) => ({ ...m, from_id: m.from_id ?? m.from, from: who(m.from), at: m.at ?? m.unlocked_at })),
    questions: questions || [],
    queries: (r.queries || []).map(query),
    milestones: milestones || {},
    milestone_list: milestoneList || [],
    resume: {
      ...res,
      last_activity: res.last_activity ?? res.last_activity_at,
      saved_queries: (res.saved_queries || []).map(query),
      last_milestone: lm ? { ...lm, at: lm.at ?? lm.checked_at } : null,
    },
  };
}

/** Progression : skills[].skill → id ; preuves : source auto|self → nature. */
export function progress(p) {
  if (!p || typeof p !== "object") return p;
  return {
    ...p,
    skills: (p.skills || []).map((s) => ({
      ...s,
      id: s.id ?? s.skill,
      evidence: (s.evidence || []).map((e) => ({
        ...e,
        nature: e.nature ?? e.source,
        date: e.date ?? (e.created_at || e.submitted_at || "").slice(0, 10),
        label: e.label ?? e.evidence_md ?? e.section ?? "",
      })),
    })),
    recommendations: (p.recommendations || []).map(recommendation),
    // seules les tentatives soumises ont une évaluation (les autres renverraient 409)
    history: (p.history || []).filter((h) => !h.status || runStatus(h.status) === "submitted").map((h) => ({ ...h, date: h.date ?? (h.submitted_at || h.created_at || "").slice(0, 10), auto_score: h.auto_score ?? h.score?.auto ?? null })),
  };
}

/** Recommandation réelle {skill, label, reason, action, doc, lab_model, mission} → {title, why, href}. */
export function recommendation(r) {
  if (r.title) return r;
  const href = r.mission ? `#/missions/${r.mission}` : r.lab_model ? "#/labo" : r.doc || "#/";
  return { ...r, title: r.label ? `${r.label} : ${r.action || ""}`.trim() : r.action, why: r.reason ? `Compétence ${r.reason}.` : "", href, external: !r.mission && !r.lab_model && !!r.doc };
}

/** Message d'erreur lisible, y compris pour les erreurs SQL du joueur (400 {error: {kind, message, hint}}). */
/** Libellé lisible d'un élément manquant du livrable (réponse 422 {missing: [...]} de la soumission). */
const MISSING = {
  kpi: "l'indicateur", "kpi.definition_id": "le nom de votre définition", "kpi.definition_md": "la définition de l'indicateur",
  "kpi.official_value_check": "le recalcul de la valeur publiée", "kpi.corrected_value": "la valeur selon votre définition", "kpi.month": "le mois de référence",
  causes: "au moins une cause", rejected: "les pistes écartées", decisions: "les décisions", "decisions.selected": "au moins une décision",
  "decisions.justification_md": "la justification des décisions", memo: "le mémo", memo_md: "le mémo", self_assessment: "l'auto-évaluation du mémo", brouillon: "un brouillon enregistré",
};
export function missingLabel(m) {
  const k = typeof m === "string" ? m : m?.field || m?.id || m?.path || "";
  const label = typeof m === "object" && m?.label;
  // message du serveur en priorité : il porte les seuils exacts (nombre de causes, de mots…)
  return label || (typeof m === "object" && m?.message) || MISSING[k] || MISSING[k.replace(/\.\d+\./, ".").split(".")[0]] || k;
}

export function errorMessage(detail) {
  if (typeof detail === "string") return detail;
  if (detail?.error?.message) return detail.error.message + (detail.error.hint ? `\nPiste : ${detail.error.hint}` : "");
  if (Array.isArray(detail)) return detail.map((d) => d.msg || JSON.stringify(d)).join(" ; ");
  if (detail && Array.isArray(detail.missing)) return (detail.message || "Livrable incomplet") + " : " + detail.missing.map(missingLabel).join(", ") + ".";
  if (detail?.message) return detail.message;
  return JSON.stringify(detail);
}

// ---------------------------------------------------------------- Laboratoire
// Indicateurs proposés quand le modèle n'en déclare pas (API réelle : les séries sont nommées par le moteur).
export const LAB_INDICATORS = [
  { id: "otd_true", label: "Livraison à temps (réelle)", unit: "%" },
  { id: "otd_official", label: "Livraison à temps (indicateur officiel)", unit: "%" },
  { id: "backlog_eod.WH-A", label: "Commandes en attente le soir (entrepôt WH-A)", unit: "cmd" },
  { id: "overtime_hours", label: "Heures supplémentaires", unit: "h/j" },
  { id: "cost_total", label: "Coût total", unit: "€/j" },
];
const ENUM_LABELS = { service_first: "Service d'abord", earliest_due: "Échéance la plus proche", fifo: "Premier arrivé" };
const encode = (v) => (typeof v === "string" ? v : JSON.stringify(v));
const enumLabel = (v, unit) => (Array.isArray(v) ? v.map((x) => `${x}${unit === "h" ? " h" : ""}`).join(", ") : ENUM_LABELS[v] || String(v));

/** Modèle du labo : options d'énumération → {value (texte), label} ; indicateurs par défaut ; état verrouillé. */
// Les leviers du modèle école désignent les entrepôts par une lettre (« (A) », « à A »), comme les scénarios A, B… :
// on écrit l'entrepôt en toutes lettres pour lever l'ambiguïté.
export function leverLabel(l) {
  const label = l.label || l.id;
  const wh = (l.id.match(/WH-[A-Z0-9]+/) || [])[0];
  let out = label.replace(/\s*\(([A-Z])\)/g, (_, x) => ` (entrepôt WH-${x})`).replace(/\s+à\s+([A-Z])$/, (_, x) => ` — entrepôt WH-${x}`);
  if (wh && !out.includes(wh)) out += ` — entrepôt ${wh}`;
  return out;
}

export function labModel(m) {
  const levers = (m.levers || []).map((l0) => {
    const l = { ...l0, label: leverLabel(l0) };
    if (l.type !== "enum") return l;
    const opts = (l.options || []).map((o) => (o && typeof o === "object" && !Array.isArray(o) ? o : { value: encode(o), label: enumLabel(o, l.unit), raw: o }));
    return { ...l, options: opts, default: encode(l.default), encoded: true };
  });
  return {
    ...m,
    levers,
    indicators: m.indicators || LAB_INDICATORS,
    assumptions_md: m.assumptions_md || (m.description ? `${m.description}\n\nLes mécanismes et paramètres du modèle sont décrits dans le portail (espace 10, Laboratoire).` : ""),
  };
}

/** Surcharges envoyées à l'API : décodage des options d'énumération, seuls les leviers modifiés. */
export function labOverrides(model, overrides) {
  const out = {};
  for (const l of model.levers) {
    const v = overrides[l.id];
    if (v === undefined || v === l.default) continue;
    if (l.encoded) { const o = l.options.find((x) => x.value === v); out[l.id] = o ? o.raw ?? o.value : v; }
    else out[l.id] = v;
  }
  return out;
}

const quantile = (xs, q) => {
  const s = xs.filter((x) => x != null && Number.isFinite(x)).sort((a, b) => a - b);
  if (!s.length) return null;
  const pos = (s.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos);
  return +(s[lo] + (s[hi] - s[lo]) * (pos - lo)).toFixed(4);
};

/** Agrège plusieurs réponses de POST /lab/compare (une par graine) : médiane et bande p10–p90 par scénario. */
export function labAggregate(runs, model) {
  const first = runs[0];
  const ids = model.indicators.map((i) => i.id);
  const dates = first.results[0].series?.dates || [];
  const scenarios = first.results.map((r0, k) => {
    const per = runs.map((x) => x.results[k]);
    const series = {}, bands = {}, summary = {};
    for (const id of ids) {
      const arrs = per.map((r) => r.series?.values?.[id]).filter(Array.isArray);
      if (!arrs.length) continue;
      series[id] = dates.map((_, t) => quantile(arrs.map((a) => a[t]), 0.5));
      if (arrs.length > 1) bands[id] = { p10: dates.map((_, t) => quantile(arrs.map((a) => a[t]), 0.1)), p90: dates.map((_, t) => quantile(arrs.map((a) => a[t]), 0.9)) };
      summary[id] = quantile(per.map((r) => r.summary?.[id]), 0.5);
    }
    return { label: r0.label, overrides: r0.overrides, series, bands: Object.keys(bands).length ? bands : undefined, summary };
  });
  return { dates, seed: first.seed, seeds: runs.length, scenarios };
}

// ---------------------------------------------------------------- Évaluation
const SIM_IND = [
  ["otd_true", "Livraison à temps (définition recommandée)", "%", "higher"],
  ["otd_official", "Livraison à temps (indicateur officiel)", "%", "higher"],
  ["budget_cost_eur_month", "Surcoût mensuel (budget)", "€", "lower"],
  ["penalties_eur_month", "Pénalités contractuelles", "€/mois", "lower"],
  ["overtime_hours_month", "Heures supplémentaires", "h/mois", "lower"],
];
const stripFrontMatter = (md) => (md || "").replace(/^---\n[\s\S]*?\n---\n+/, "");

/** GET /runs/{id}/evaluation ou réponse de soumission (forme réelle) → forme interne de l'écran d'évaluation. */
/** Écart entre le livrable soumis et le dernier état vérifié par les jalons (contrat d, nom du champ libre côté API) :
 *  renvoie null, ou {sections: [libellés…], note}. Accepte un booléen, une liste de jalons/sections ou un objet. */
const DRIFT_KEYS = ["verification_drift", "differs_from_verified", "changed_since_verification", "unverified_changes", "stale_milestones", "draft_vs_verified"];
const SECTION_LABEL = { kpi: "Indicateur", causes: "Causes", localisation: "Localisation", rejected: "Pistes écartées", decisions: "Décisions", memo: "Mémo" };
export function verificationDrift(ev) {
  // format de l'API (Agent 3) : checked_state {milestones: [{milestone_id, changed_since_check}], differs_from_last_checked}
  const cs = ev.checked_state;
  if (cs && typeof cs === "object") {
    if (!cs.differs_from_last_checked) return null;
    return { sections: (cs.milestones || []).filter((x) => x.changed_since_check).map((x) => x.label || x.milestone_id), note: null };
  }
  const k = DRIFT_KEYS.find((x) => ev[x] != null && ev[x] !== false);
  if (!k) return null;
  let v = ev[k];
  if (v === true) return { sections: [], note: null };
  if (v && typeof v === "object" && !Array.isArray(v)) {
    if (v.differs === false || v.changed === false) return null;
    const list = v.sections || v.milestones || v.changed || v.items || [];
    return { sections: (Array.isArray(list) ? list : []).map((x) => SECTION_LABEL[x?.section ?? x] || x?.label || x?.title || x?.id || String(x)), note: v.message_md || v.note || null };
  }
  if (Array.isArray(v)) return v.length ? { sections: v.map((x) => SECTION_LABEL[x?.section ?? x] || x?.label || x?.title || x?.id || String(x)), note: null } : null;
  return null;
}

export function evaluation(raw) {
  if (!raw) return raw;
  if (raw.summary) return { ...raw, contradictions: contradictions(raw), foreign_query_ids: foreignQueryIds(raw.foreign_query_ids) }; // déjà au format interne (maquette)
  const ev = raw.latest || raw;
  const sections = (ev.sections || []).map((s) => {
    const max = s.weight != null ? Math.round(s.weight * 100) : null;
    const items = [
      ...(s.found || []).map((t) => ({ label: t, status: "found" })),
      ...(s.missed || []).map((t) => ({ label: t, status: "missed" })),
      ...(s.notes || []).map((t) => ({ label: t, status: "note" })),
    ];
    return {
      id: s.id, title: s.label, nature: s.nature, available: s.available,
      score: s.available && s.score != null && max != null ? Math.round(s.score * max * 10) / 10 : null,
      max: s.available && s.score != null ? max : null,
      items, explanation_md: s.explanation_md,
    };
  });
  let decisions_sim = null;
  const dsec = (ev.sections || []).find((s) => s.id === "decisions");
  const m = dsec?.details?.metrics;
  if (m && m.baseline && m.scenario) {
    const indicators = SIM_IND.filter(([k]) => m.baseline[k]?.median != null && m.scenario[k]?.median != null)
      .map(([id, label, unit, better]) => ({ id, label, unit, better, baseline: m.baseline[id], selected: m.scenario[id] }));
    const w = dsec.details.window || {};
    decisions_sim = { months: [w.start?.slice(0, 7), w.end?.slice(0, 7)].filter(Boolean), seeds: Array.isArray(m.seeds) ? m.seeds.length : m.seeds, indicators, selected: dsec.details.selected };
  }
  const sc = ev.score || {};
  return {
    ...ev,
    sections,
    decisions_sim,
    drift: verificationDrift(ev),
    contradictions: contradictions(ev),
    foreign_query_ids: foreignQueryIds(ev.foreign_query_ids ?? raw.foreign_query_ids ?? ev.submission?.foreign_query_ids),
    summary: {
      auto_score: sc.auto ?? null, auto_max: 100,
      headline_md: [sc.self != null ? `Auto-évaluation : **${sc.self} / 100** (affichée à part, jamais additionnée).` : "", ev.mode_note || ""].filter(Boolean).join("\n\n"),
    },
    debrief_md: stripFrontMatter(raw.debrief_md ?? ev.debrief_md),
    history: raw.history || [],
    hints_all: raw.hints_all || [],
  };
}

// ---------------------------------------------------------------- Brouillon : signal « modifié depuis la vérification »
/** Signal par étape du livrable, lu dans GET /runs/{id}/draft : {étape: true (modifiée) | false (inchangée)}.
 *  Une étape jamais vérifiée n'apparaît pas. Formats acceptés : checked_state.milestones[{milestone_id,
 *  changed_since_check}] (comme l'évaluation), sections {kpi: {changed_since_check}} ou [{section, changed_since_check}],
 *  changed_since_check {kpi: bool|null}, checked {section: {changed_since_check, milestones: {id: bool}}}. Renvoie null si le serveur n'expose pas le signal. */
export function draftChanged(srv, milestones = []) {
  if (!srv || typeof srv !== "object") return null;
  const out = {};
  const put = (step, v) => { if (!step || v == null) return; out[step] = !!(out[step] || v); };
  const stepOfMs = (id) => milestones.find((m) => m.id === id)?.section;
  const flag = (x) => (x == null ? null : typeof x === "boolean" ? x : x.checked === false || x.never_checked ? null : x.changed_since_check ?? x.changed ?? null);
  const cs = srv.checked_state || srv.check_state;
  let seen = false;
  if (cs && Array.isArray(cs.milestones)) {
    seen = true;
    for (const x of cs.milestones) put(x.step || stepOfMs(x.milestone_id) || x.section, flag(x));
  }
  // format de l'API (Agent 3) : checked {causes: {changed_since_check, milestones: {M2: bool, M3: bool}}} ;
  // le détail par jalon sert à séparer les étapes « localisation » et « causes » (même section du livrable)
  if (srv.checked && typeof srv.checked === "object" && !Array.isArray(srv.checked)) {
    for (const [sec, x] of Object.entries(srv.checked)) {
      const per = x && typeof x === "object" && x.milestones && typeof x.milestones === "object" ? Object.entries(x.milestones) : [];
      if (per.length) for (const [mid, ch] of per) put(stepOfMs(mid) || sec, ch);
      else put(sec, flag(x));
    }
    return out;
  }
  const secs = srv.sections_changed || srv.sections || srv.changed_since_check;
  if (secs && typeof secs === "object") {
    seen = true;
    const entries = Array.isArray(secs) ? secs.map((x) => [x.step || x.section || stepOfMs(x.milestone_id), x]) : Object.entries(secs);
    for (const [k, x] of entries) put(stepOfMs(k) || k, flag(x));
  }
  return seen ? out : null;
}

// ---------------------------------------------------------------- Livraison 2, cycle 3 : champs calculés par le serveur
const TAB_ALIASES = { messages: "messages", inbox: "messages", messagerie: "messages", documents: "documents", docs: "documents",
  donnees: "donnees", data: "donnees", dictionary: "donnees", schema: "donnees", sql: "sql", explorer: "sql", journal: "journal",
  queries: "journal", hypotheses: "hypotheses", notes: "hypotheses", livrable: "livrable", deliverable: "livrable", draft: "livrable",
  submit: "livrable", milestones: "livrable", briefing: "briefing" };
/** Prochaine action calculée par le serveur (run.next_action, chaîne ou objet) → {text, tab?, href?, why?} ; null si absente. */
export function nextAction(raw, runId) {
  if (!raw) return null;
  if (typeof raw === "string") return { text: raw };
  const text = raw.text_md ?? raw.text ?? raw.label ?? raw.title ?? raw.message ?? raw.action;
  if (!text) return null;
  const target = String(raw.tab ?? raw.target ?? raw.section ?? raw.screen ?? raw.where ?? raw.kind ?? "").toLowerCase();
  const out = { text, why: raw.why_md ?? raw.why ?? raw.reason ?? raw.detail_md ?? null };
  if (raw.href) out.href = raw.href;
  else if (/evaluation|corrige/.test(target)) out.href = `#/evaluation/${runId}`;
  else if (TAB_ALIASES[target]) out.tab = TAB_ALIASES[target];
  return out;
}

/** Requêtes citées qui n'appartiennent pas à la tentative : foreign_query_ids du serveur (liste, ou objet par élément),
 *  complété par le contrôle local (identifiants absents du journal de la tentative). */
export function foreignQueryIds(serverVal, deliverable, runQueries) {
  const ids = new Set();
  const add = (v) => { if (typeof v === "string") ids.add(v); else if (Array.isArray(v)) v.forEach(add); else if (v && typeof v === "object") Object.values(v).forEach(add); };
  add(serverVal);
  if (Array.isArray(runQueries) && deliverable) {
    const known = new Set(runQueries.map((q) => q.query_id ?? q.id));
    for (const it of [...(deliverable.causes || []), ...(deliverable.rejected || [])]) for (const q of it.query_ids || []) if (!known.has(q)) ids.add(q);
  }
  return [...ids];
}

/** Contradictions « affirmée et écartée » de l'évaluation : liste de {label, message} ; formats tolérés. */
export function contradictions(ev) {
  if (!ev) return [];
  // format de l'API (Agent 3) : section « causes », details.contradictions = nombre ; le détail est dans missed
  const cs = (ev.sections || []).find((x) => (x.id ?? x.section) === "causes" && typeof x.details?.contradictions === "number");
  if (cs) {
    const n = cs.details.contradictions;
    if (!n) return [];
    const msgs = (cs.missed || []).map((m) => (typeof m === "string" ? m : m?.text_md || m?.text || "")).filter((m) => /contradiction/i.test(m));
    const list = msgs.map((m) => { const k = m.indexOf(" — "); return k > 0 ? { label: m.slice(0, k), message: m.slice(k + 3) } : { label: "", message: m }; });
    return list.length ? list : [{ label: `${n} cause${n > 1 ? "s" : ""}`, message: "affirmée(s) et écartée(s) à la fois : crédit annulé." }];
  }
  const raw = ev.contradictions ?? ev.contradiction ?? ev.asserted_and_rejected
    ?? (ev.sections || []).flatMap((s) => s.contradictions || s.details?.contradictions || []);
  const list = Array.isArray(raw) ? raw : raw ? [raw] : [];
  return list.map((x) => (typeof x === "string" ? { label: x, message: null } : {
    label: x.label ?? x.category_label ?? x.category ?? x.cause ?? x.id ?? "",
    scope: x.scope && typeof x.scope === "object" ? Object.entries(x.scope).filter(([, v]) => v).map(([k, v]) => `${k}=${v}`).join(" · ") : x.scope || "",
    message: x.message_md ?? x.message ?? x.detail_md ?? x.explanation ?? null,
    penalty: x.penalty_pts ?? x.penalty ?? null,
  })).filter((x) => x.label || x.message);
}
