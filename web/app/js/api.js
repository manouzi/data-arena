import * as N from "./normalize.js";
// Accès à l'API (CONTRACTS §8). Si ?mock=1, ou si /api/health ne répond pas, on bascule sur la maquette locale
// (web/app/mock) : l'interface reste utilisable et testable sans le backend. Le mode est affiché à l'écran.
const params = new URLSearchParams(location.search);
let mode = params.get("mock") === "1" ? "mock" : "unknown";
let fallback = false;
let mockModule = null;
let healthInfo = null;

export class ApiError extends Error {
  constructor(status, detail) {
    super(N.errorMessage(detail));
    this.status = status;
    this.detail = detail;
  }
}

async function loadMock() {
  if (!mockModule) mockModule = await import("./mock-api.js");
  return mockModule;
}

export async function init() {
  if (mode === "mock") {
    healthInfo = await (await loadMock()).handle("GET", "/health");
    return { mode, fallback, health: healthInfo };
  }
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 2500);
    const r = await fetch("/api/health", { signal: ctrl.signal });
    clearTimeout(t);
    if (!r.ok) throw new Error("health " + r.status);
    healthInfo = await r.json();
    mode = "api";
  } catch {
    mode = "mock";
    fallback = true;
    healthInfo = await (await loadMock()).handle("GET", "/health");
  }
  return { mode, fallback, health: healthInfo };
}

export const isMock = () => mode === "mock";
export const isFallback = () => fallback;
export const health = () => healthInfo;

async function call(method, path, body) {
  if (mode === "unknown") await init();
  if (mode === "mock") {
    const m = await loadMock();
    try {
      return await m.handle(method, path, body);
    } catch (e) {
      if (e instanceof ApiError) throw e;
      throw new ApiError(e.status || 500, e.detail ?? e.message);
    }
  }
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["content-type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch("/api" + path, opts);
  } catch (e) {
    throw new ApiError(0, "Le serveur ne répond pas. Vérifiez que « bin/arena start » tourne.");
  }
  if (!r.ok) {
    let detail = r.statusText;
    // 422 de soumission : {detail, missing} au premier niveau → on garde l'objet entier
    try { const j = await r.json(); detail = Array.isArray(j.missing) ? { message: j.detail, missing: j.missing }
      // 409 de brouillon : {detail?, current_version, current_draft} → on garde la version concurrente
      : j.current_version != null || j.detail?.current_version != null ? { message: typeof j.detail === "string" ? j.detail : "Le brouillon a été modifié ailleurs.", ...(typeof j.detail === "object" ? j.detail : {}), ...j, detail: undefined }
      : j.detail ?? j; } catch {}
    throw new ApiError(r.status, detail);
  }
  const ct = r.headers.get("content-type") || "";
  if (r.status === 204) return null;
  return ct.includes("json") ? r.json() : r.text();
}

const q = (o) => {
  const s = new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null)).toString();
  return s ? "?" + s : "";
};
const list = (x, key) => (Array.isArray(x) ? x : (x && (x[key] || x.items)) || []);

// Personnes d'un univers (pour afficher les expéditeurs et destinataires par leur nom), mises en cache.
const peopleCache = {};
async function people(wid) {
  if (!wid) return {};
  if (!peopleCache[wid]) {
    peopleCache[wid] = call("GET", `/worlds/${wid}`).then((w) => Object.fromEntries((w.people || []).map((p) => [p.id, p]))).catch(() => ({}));
  }
  return peopleCache[wid];
}

export const api = {
  health: () => call("GET", "/health"),
  worlds: async () => list(await call("GET", "/worlds"), "worlds"),
  world: (id) => call("GET", `/worlds/${id}`),
  documents: async (wid) => list(await call("GET", `/worlds/${wid}/documents`), "documents"),
  document: (wid, did, runId) => call("GET", `/worlds/${wid}/documents/${did}${q({ run_id: runId })}`),
  systemView: (wid, level, runId) => call("GET", `/worlds/${wid}/system-view${q({ level, run_id: runId })}`),
  missions: async () => list(await call("GET", "/missions"), "missions").map(N.mission),
  mission: async (id, runId) => N.mission(await call("GET", `/missions/${id}${q({ run_id: runId })}`)),
  // contrat : renvoie la tentative ouverte si elle existe ({resumed: true}) ; {new: true} ouvre une tentative d'entraînement
  startRun: (id, opts = {}) => call("POST", `/missions/${id}/runs`, opts.new ? { new: true } : {}),
  runs: async () => list(await call("GET", "/runs"), "runs").map((r) => ({ ...r, run_id: r.run_id ?? r.id, status: N.runStatus(r.status) })),
  run: async (rid) => {
    const r = await call("GET", `/runs/${rid}`);
    return N.run(r, await people(r.world_id));
  },
  ask: (rid, qid) => call("POST", `/runs/${rid}/questions/${qid}`, {}),
  readMessage: (rid, mid) => (mode === "mock" ? Promise.resolve(null) : call("POST", `/runs/${rid}/messages/${mid}/read`, {})),
  hypotheses: async (rid) => list(await call("GET", `/runs/${rid}/hypotheses`), "hypotheses"),
  addHypothesis: (rid, h) => call("POST", `/runs/${rid}/hypotheses`, h),
  patchHypothesis: (rid, hid, h) => call("PATCH", `/runs/${rid}/hypotheses/${hid}`, h),
  deleteHypothesis: (rid, hid) => call("DELETE", `/runs/${rid}/hypotheses/${hid}`),
  notes: (rid) => call("GET", `/runs/${rid}/notes`),
  saveNotes: (rid, text_md) => call("PUT", `/runs/${rid}/notes`, { text_md }),
  hint: (rid) => call("POST", `/runs/${rid}/hints`, {}),
  // API réelle : corps {answer} ; pour un jalon « grid », answer est un livrable partiel au format §7.
  checkMilestone: (rid, mid, answer) => call("POST", `/runs/${rid}/milestones/${mid}/check`, mode === "mock" ? answer : { answer }),
  schema: () => call("GET", "/sql/schema"),
  query: async (sql, runId, saveAs) => N.query(await call("POST", "/sql/query", { sql, run_id: runId, save_as: saveAs || undefined })),
  queries: async (rid) => list(await call("GET", `/runs/${rid}/queries`), "queries").map(N.query),
  // brouillon côté serveur {deliverable, self_assessment, updated_at} ; null si le serveur ne le gère pas (404/405)
  draft: async (rid) => { try { return await call("GET", `/runs/${rid}/draft`); } catch (e) { if (e.status === 404 || e.status === 405) return null; throw e; } },
  // auto-évaluation du mémo après soumission (la grille n'est montrée qu'à ce moment)
  saveSelfAssessment: (rid, self_assessment) => call("PUT", `/runs/${rid}/self-assessment`, { self_assessment }),
  // base_version : version du brouillon sur laquelle repose la modification ; le serveur répond 409
  // {current_version, current_draft} si une autre page a enregistré entre-temps (jamais d'écrasement silencieux)
  saveDraft: (rid, deliverable, self_assessment, base_version) => call("PUT", `/runs/${rid}/draft`, base_version == null ? { deliverable, self_assessment } : { deliverable, self_assessment, base_version }),
  /** Soumission du brouillon stocké côté serveur (contrat : {confirm_reveal: true}, 422 {missing} si incomplet).
   *  Repli pour un serveur qui attend encore le livrable dans le corps de la requête. */
  submit: async (rid, deliverable, { serverDraft = false } = {}) => {
    if (serverDraft) return call("POST", `/runs/${rid}/submit`, { confirm_reveal: true });
    return call("POST", `/runs/${rid}/submit`, mode === "mock" ? deliverable : { confirm_reveal: true, deliverable });
  },
  evaluation: async (rid) => N.evaluation(await call("GET", `/runs/${rid}/evaluation`)),
  progress: async () => N.progress(await call("GET", "/progress")),
  /** Progression dont l'historique est complété : titre de mission, score vérifié et mode de la première évaluation. */
  progressFull: async () => {
    const [p, ms] = await Promise.all([api.progress(), api.missions().catch(() => [])]);
    const title = Object.fromEntries(ms.map((m) => [m.id, m.title]));
    const history = await Promise.all((p.history || []).map(async (h) => {
      const out = { ...h, title: h.title || title[h.mission_id] };
      if (out.auto_score == null || !out.mode) {
        try {
          const ev = await api.evaluation(h.run_id);
          out.auto_score = out.auto_score ?? ev.summary?.auto_score ?? null;
          out.mode = out.mode || ev.history?.[0]?.mode || ev.mode;
          out.attempts = (ev.history || []).length;
          out.date = out.date || (ev.submitted_at || "").slice(0, 10);
        } catch { /* évaluation indisponible */ }
      }
      return out;
    }));
    return { ...p, history };
  },
  labModels: async () => list(await call("GET", "/lab/models"), "models").map(N.labModel),
  /** Comparaison à conditions identiques, répétée sur plusieurs graines pour obtenir médiane et p10–p90.
   *  La maquette agrège elle-même ; l'API réelle renvoie un tirage par appel. */
  labCompareSeeds: async (model, scenarios, seed, nSeeds = 5, onProgress) => {
    if (mode === "mock") return call("POST", "/lab/compare", { model: model.id, seed, scenarios });
    const body = (sd) => ({ model: model.id, seed: sd, include_baseline: false, scenarios: scenarios.map((x) => ({ label: x.label, overrides: N.labOverrides(model, x.overrides) })) });
    const runs = [];
    for (let i = 0; i < nSeeds; i++) {
      onProgress?.(i, nSeeds);
      runs.push(await call("POST", "/lab/compare", body(seed + i)));
    }
    return N.labAggregate(runs, model);
  },
  labRun: (body) => call("POST", "/lab/run", body),
  labCompare: (body) => call("POST", "/lab/compare", body),
  // enquêtes éclair (épisodes générés côté serveur ; absents de la maquette)
  episodeTypes: async () => (await call("GET", "/episodes")).types,
  newEpisode: (type) => call("POST", `/episodes/${type}/new`, {}),
  episode: (id) => call("GET", `/episodes/instances/${id}`),
  episodeSql: async (id, sql) => N.query(await call("POST", `/episodes/instances/${id}/sql`, { sql })),
  answerEpisode: (id, value, confidence) => call("POST", `/episodes/instances/${id}/answer`, { value, confidence }),
  episodeHistory: () => call("GET", "/episodes/history"),
  episodeCalibration: () => call("GET", "/episodes/calibration"),
  reportUrl: (rid) => (mode === "mock" ? null : `/api/runs/${rid}/report.html`),
};

// Tentative en cours par mission (mémorisée localement pour reprendre là où l'on s'était arrêté).
export const currentRun = {
  get: (mid) => localStorage.getItem(`da.run.${mode}.${mid}`),
  set: (mid, rid) => localStorage.setItem(`da.run.${mode}.${mid}`, rid),
  clear: (mid) => localStorage.removeItem(`da.run.${mode}.${mid}`),
  all: () => Object.keys(localStorage).filter((k) => k.startsWith(`da.run.${mode}.`)).map((k) => ({ mission_id: k.split(".").slice(3).join("."), run_id: localStorage.getItem(k) })),
};
