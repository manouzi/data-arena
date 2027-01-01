// Maquette de l'API (CONTRACTS §8) pour développer et tester l'interface sans backend.
// État conservé dans localStorage (clé da.mock.state). Les données viennent de web/app/mock/*.json (univers fictif « Belvent »).
const BASE = new URL("../mock/", import.meta.url);
const cache = new Map();
async function j(name) {
  if (!cache.has(name)) {
    cache.set(name, fetch(new URL(name, BASE)).then((r) => {
      if (!r.ok) throw Object.assign(new Error("Ressource de maquette introuvable : " + name), { status: 404 });
      return r.json();
    }));
  }
  return structuredClone(await cache.get(name));
}

const KEY = "da.mock.state";
const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || { runs: {}, seq: 1 }; } catch { return { runs: {}, seq: 1 }; } };
const save = (s) => localStorage.setItem(KEY, JSON.stringify(s));
const err = (status, detail) => Object.assign(new Error(typeof detail === "string" ? detail : detail.message || ""), { status, detail });
const now = () => new Date().toISOString().slice(0, 19);
const delay = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- Déclencheurs de la messagerie (CONTRACTS §5 + ajouts : after_question, after_document) ----------
function unlocked(trigger, run, unlockedMsgIds) {
  if (!trigger || trigger.at === "start") return true;
  if (trigger.after_queries != null) return run.queries.length >= trigger.after_queries;
  if (trigger.after_hypotheses != null) return run.hypotheses.length >= trigger.after_hypotheses;
  if (trigger.after_message) return unlockedMsgIds.has(trigger.after_message);
  if (trigger.after_question) return run.asked.includes(trigger.after_question);
  if (trigger.after_document) return run.read_docs.includes(trigger.after_document);
  if (trigger.day != null) return true;
  return false;
}

async function runView(run) {
  const inbox = await j("inbox.json");
  const ids = new Set();
  const messages = [];
  // deux passes pour résoudre les chaînes after_message
  for (let pass = 0; pass < 3; pass++) {
    for (const m of inbox.messages) if (!ids.has(m.id) && unlocked(m.trigger, run, ids)) { ids.add(m.id); messages.push(m); }
  }
  const questions = inbox.questions.filter((qq) => unlocked(qq.trigger, run, ids)).map((qq) => ({
    id: qq.id, to: qq.to, text: qq.text, asked: run.asked.includes(qq.id), answer_md: run.asked.includes(qq.id) ? qq.answer_md : undefined,
  }));
  const saved = run.queries.filter((x) => x.saved_as);
  const lastMilestone = Object.entries(run.milestones).sort((a, b) => (a[1].at < b[1].at ? 1 : -1))[0];
  return {
    run_id: run.run_id, mission_id: run.mission_id, status: run.status, mode: run.mode, profile: "maquette", engine_version: "maquette-0",
    created_at: run.created_at, submitted_at: run.submitted_at || null,
    inbox: messages.map(({ trigger, ...m }) => m), questions,
    hypotheses: run.hypotheses, notes: { text_md: run.notes }, hints_used: run.hints, queries: run.queries,
    documents_read: run.read_docs,
    milestones: run.milestones,
    // contrat (cycle 3) : prochaine action calculée par le serveur
    next_action: run.status === "submitted" ? { text: "Lire l'évaluation et le corrigé.", target: "evaluation" }
      : !run.queries.length ? { text: "Lancer une première requête dans l'explorateur SQL.", target: "sql", why: "Aucune requête au journal pour l'instant." }
      : { text: "Continuer le livrable, étape par étape.", target: "livrable", why: `${run.queries.length} requête(s) au journal.` },
    resume: {
      saved_queries: saved.slice(-3).map((x) => ({ query_id: x.query_id, saved_as: x.saved_as })),
      open_hypotheses: run.hypotheses.filter((h) => h.status === "ouverte").map((h) => ({ id: h.id, text_md: h.text_md })),
      last_milestone: lastMilestone ? { id: lastMilestone[0], ...lastMilestone[1] } : null,
      last_activity: run.last_activity,
    },
  };
}

// ---------- Moteur SQL de maquette : reconnaît quelques formes, génère des lignes déterministes ----------
function prng(seed) { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32); }
function hash(str) { let h = 2166136261; for (const c of str) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; }
const months = (() => { const out = []; for (let y = 2025; y <= 2026; y++) for (let m = 1; m <= 12; m++) { if (y === 2026 && m > 5) break; out.push(`${y}-${String(m).padStart(2, "0")}`); } return out; })();

async function mockQuery(sql) {
  const clean = sql.replace(/--.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "").trim();
  if (!clean) throw err(400, "Requête vide.");
  if (!/^(select|with|describe|show|summarize|explain)\b/i.test(clean)) throw err(400, "Lecture seule : seules les requêtes SELECT, WITH, DESCRIBE et SUMMARIZE sont autorisées.");
  if (/\b(read_csv|read_parquet|copy|attach|install|load)\b/i.test(clean)) throw err(400, "Accès aux fichiers et aux extensions désactivé.");
  const schema = await j("schema.json");
  const tables = new Map();
  for (const s of schema.schemas) for (const t of s.tables) tables.set(`${s.name}.${t.name}`, t);
  const refs = [...clean.matchAll(/\b(?:from|join)\s+([a-z_][\w]*\.[a-z_][\w]*|[a-z_][\w]*)/gi)].map((m) => m[1].toLowerCase());
  const ctes = new Set([...clean.matchAll(/\b([a-z_]\w*)\s+as\s*\(/gi)].map((m) => m[1].toLowerCase()));
  for (const r of refs) {
    if (ctes.has(r)) continue;
    if (!tables.has(r)) throw err(400, `Catalog Error: Table with name ${r} does not exist!\nLes tables s'écrivent schéma.table, par exemple erp.orders.`);
  }
  const limitM = clean.match(/\blimit\s+(\d+)/i);
  const limit = limitM ? Math.min(+limitM[1], 10000) : null;
  const rnd = prng(hash(clean));
  const t0 = performance.now();
  let columns, types, rows;
  const grouped = /group\s+by/i.test(clean);
  const monthly = /date_trunc|strftime|month/i.test(clean);
  if (refs.includes("bi.kpi_returns_monthly")) {
    columns = ["month", "orders_delivered", "returns_declared", "return_rate"]; types = ["VARCHAR", "INTEGER", "INTEGER", "DOUBLE"];
    rows = months.map((m, i) => { const o = 68000 + Math.round(rnd() * 6000) + (i % 12 === 10 ? 12000 : 0); const rate = 0.061 + (i > 12 ? (i - 12) * 0.0058 : 0) + (rnd() - 0.5) * 0.004; return [m, o, Math.round(o * rate), +rate.toFixed(4)]; });
  } else if (grouped && monthly) {
    const alias = (clean.match(/count\s*\([^)]*\)\s+as\s+(\w+)/i) || [])[1] || "n";
    columns = ["mois", alias]; types = ["DATE", "BIGINT"];
    rows = months.map((m, i) => [m + "-01", Math.round(64000 + i * 350 + rnd() * 5000 + (i % 12 === 10 ? 11000 : 0))]);
  } else if (grouped) {
    columns = ["warehouse_id", "n", "part"]; types = ["VARCHAR", "BIGINT", "DOUBLE"];
    rows = [["WH-A", 512340], ["WH-B", 388120], ["WH-C", 241905]].map(([k, n]) => [k, n, +(n / 1142365).toFixed(3)]);
  } else {
    const t = tables.get(refs.find((r) => tables.has(r)));
    if (!t) { columns = ["valeur"]; types = ["INTEGER"]; rows = [[1]]; }
    else {
      const sel = clean.match(/^select\s+([\s\S]+?)\s+from/i);
      let cols = t.columns;
      if (sel && sel[1].trim() !== "*") {
        const names = sel[1].split(",").map((x) => x.trim().split(/\s+as\s+|\s+/i).pop().replace(/.*\./, "").toLowerCase());
        const picked = names.map((n) => t.columns.find((c) => c.name === n) || { name: n, type: "VARCHAR" });
        cols = picked;
      }
      columns = cols.map((c) => c.name); types = cols.map((c) => c.type);
      const n = limit ?? 480;
      rows = Array.from({ length: n }, (_, i) => cols.map((c) => fake(c, i, rnd)));
    }
  }
  if (limit != null) rows = rows.slice(0, limit);
  await delay(120 + Math.round(rnd() * 200));
  return { columns, types, rows, row_count: rows.length, truncated: false, elapsed_ms: Math.round(performance.now() - t0 + 18) };
}
function fake(c, i, rnd) {
  const n = c.name;
  if (/_id$/.test(n)) return `${n.slice(0, 3).toUpperCase()}-${String(100000 + i * 7 + Math.floor(rnd() * 5)).slice(1)}`;
  if (c.type === "DATE") { const d = new Date(Date.UTC(2025, 0, 1) + Math.floor(rnd() * 516) * 864e5); return d.toISOString().slice(0, 10); }
  if (c.type === "TIMESTAMP") return rnd() < 0.06 ? null : new Date(Date.UTC(2025, 0, 1) + Math.floor(rnd() * 516 * 864e5)).toISOString().slice(0, 19).replace("T", " ");
  if (c.type === "DOUBLE") return +(rnd() * 240 + 9).toFixed(2);
  if (c.type === "INTEGER" || c.type === "BIGINT") return Math.floor(rnd() * 900);
  if (c.type === "BOOLEAN") return rnd() > 0.3;
  if (n === "segment") return rnd() > 0.2 ? "B2C" : "B2B";
  if (n.startsWith("reason")) return n === "reason_checked" && rnd() < 0.2 ? null : ["Taille", "Abîmé", "Ne correspond pas", "Changement d'avis", "Erreur d'article"][Math.floor(rnd() * 5)];
  if (n === "name") return ["Entrepôt Ouest", "Entrepôt Centre", "Entrepôt Est"][i % 3];
  if (n === "month") return months[i % months.length];
  return `valeur ${i + 1}`;
}

// ---------- Laboratoire : petit modèle de file d'attente (maquette, non calibré) ----------
function simulateLab(over, seed = 7) {
  const p = { staff: 40, demand: 1, overtime: false, priority: "fifo", ...over };
  const rnd = prng(seed);
  const days = 120, dates = [], backlog = [], error_rate = [], cost = [];
  let queue = 0;
  for (let d = 0; d < days; d++) {
    const date = new Date(Date.UTC(2026, 5, 1) + d * 864e5);
    dates.push(date.toISOString().slice(0, 10));
    const dow = date.getUTCDay();
    const base = 2300 * p.demand * (dow === 1 ? 1.25 : dow === 0 ? 0.55 : dow === 6 ? 0.7 : 1) * (1 + 0.15 * Math.sin(d / 19));
    const arrivals = base * (0.9 + rnd() * 0.2);
    const cap = p.staff * 60 * (p.overtime ? 1.15 : 1);
    const work = queue + arrivals;
    const done = Math.min(work, cap);
    queue = work - done;
    const util = work / cap;
    const err = 1.5 + 6 * Math.max(0, util - 0.85) ** 1.5 + (p.priority === "express" ? 0.4 : 0) + (p.overtime ? 0.3 : 0);
    backlog.push(Math.round(queue));
    error_rate.push(+Math.min(err, 12).toFixed(2));
    cost.push(+((p.staff * 0.19 + (p.overtime ? p.staff * 0.05 : 0) + done * 0.0006) * 1).toFixed(2));
  }
  const avg = (a) => +(a.reduce((x, y) => x + y, 0) / a.length).toFixed(2);
  return { dates, series: { backlog, error_rate, cost }, summary: { backlog: avg(backlog), error_rate: avg(error_rate), cost: avg(cost) }, overrides: p, seed };
}

const HINTS = [
  { id: "h1", tier: 1, text_md: "Avant de chercher une cause, vérifiez ce que mesure exactement l'indicateur publié." },
  { id: "h2", tier: 2, text_md: "Le motif saisi par le client et le motif contrôlé ne racontent pas la même histoire." },
  { id: "h3", tier: 3, text_md: "Croisez le motif contrôlé avec l'entrepôt expéditeur, mois par mois." },
];

// ---------- Routeur ----------
// Section du livrable contrôlée par chaque jalon de la maquette (M1, M2 : indicateur ; M3 : dates de début).
function mockSectionFp(mid, d) {
  if (mid === "M1") return JSON.stringify(d.kpi?.official_value_check ?? null);
  if (mid === "M2") return JSON.stringify([d.kpi?.definition_md ?? null, d.kpi?.corrected_value ?? null]);
  return JSON.stringify((d.causes || []).map((c) => c.start_month || null));
}
function draftView(run) {
  const dr = run.draft || { deliverable: {}, self_assessment: {}, updated_at: null, version: 0 };
  const milestones = Object.keys(run.checked_fp || {}).map((mid) => ({ milestone_id: mid, changed_since_check: mockSectionFp(mid, dr.deliverable || {}) !== run.checked_fp[mid] }));
  const known = new Set(run.queries.map((q) => q.query_id));
  const d = dr.deliverable || {};
  const foreign_query_ids = [...new Set([...(d.causes || []), ...(d.rejected || [])].flatMap((x) => x.query_ids || []).filter((q) => !known.has(q)))];
  return { ...dr, foreign_query_ids, foreign_query_message: foreign_query_ids.length ? "Ces requêtes citées ne viennent pas du journal de cette tentative (maquette) : elles ne comptent pas comme preuves." : null, version: dr.version || 0, checked_state: { milestones, differs_from_last_checked: milestones.some((x) => x.changed_since_check) } };
}

export async function handle(method, path, body) {
  const [p, qs] = path.split("?");
  const query = new URLSearchParams(qs || "");
  const st = load();
  const m = (re) => p.match(re);
  let r;
  const touch = (run) => { run.last_activity = now(); };

  if (p === "/health") return j("health.json");
  if (p === "/worlds") return j("worlds.json");
  if ((r = m(/^\/worlds\/([\w-]+)$/))) return j(`world-${r[1]}.json`);
  if ((r = m(/^\/worlds\/([\w-]+)\/documents$/))) return j("documents.json");
  if ((r = m(/^\/worlds\/([\w-]+)\/documents\/([\w-]+)$/))) {
    const rid = query.get("run_id");
    if (rid && st.runs[rid] && !st.runs[rid].read_docs.includes(r[2])) { st.runs[rid].read_docs.push(r[2]); touch(st.runs[rid]); save(st); }
    return j(`documents/${r[2]}.json`);
  }
  if ((r = m(/^\/worlds\/([\w-]+)\/system-view$/))) {
    const level = +(query.get("level") ?? 0);
    const sv = await j("system-view.json");
    return { nodes: sv.nodes.filter((n) => n.level <= level), edges: sv.edges.filter((e) => e.level <= level), max_level: 2, level };
  }
  if (p === "/missions") {
    const ms = await j("missions.json");
    return ms.map((mi) => {
      const runs = Object.values(st.runs).filter((x) => x.mission_id === mi.id);
      const active = runs.find((x) => x.status === "active");
      return { ...mi, runs: runs.map((x) => ({ run_id: x.run_id, status: x.status, mode: x.mode, created_at: x.created_at })), active_run: active?.run_id ?? null };
    });
  }
  if ((r = m(/^\/missions\/([\w-]+)$/))) return j(`mission-${r[1]}.json`);
  if ((r = m(/^\/missions\/([\w-]+)\/runs$/)) && method === "POST") {
    const prior = Object.values(st.runs).filter((x) => x.mission_id === r[1] && x.status === "submitted").length;
    // contrat : la tentative ouverte est renvoyée (resumed) ; {"new": true} ouvre une tentative d'entraînement
    const open = Object.values(st.runs).find((x) => x.mission_id === r[1] && x.status === "active");
    if (open && !(body && body.new)) return { run_id: open.run_id, mode: open.mode, resumed: true };
    // contrat : pas de tentative d'entraînement tant que la tentative évaluée n'est pas soumise
    if (open && open.mode === "evaluated") throw err(409, "Soumettez d'abord votre tentative évaluée : une tentative d'entraînement ne peut pas être ouverte avant.");
    const run_id = `r-${String(st.seq++).padStart(4, "0")}`;
    st.runs[run_id] = { run_id, mission_id: r[1], status: "active", mode: prior ? "training" : "evaluated", created_at: now(), last_activity: now(), asked: [], read_docs: [], queries: [], hypotheses: [], notes: "", hints: [], milestones: {} };
    save(st);
    return { run_id, mode: st.runs[run_id].mode };
  }
  if ((r = m(/^\/runs\/([\w-]+)/))) {
    const run = st.runs[r[1]];
    if (!run) throw err(404, "Tentative inconnue.");
    const rest = p.slice(r[0].length);
    if (rest === "" && method === "GET") return runView(run);
    if ((r = rest.match(/^\/questions\/([\w-]+)$/))) {
      const inbox = await j("inbox.json");
      const qq = inbox.questions.find((x) => x.id === r[1]);
      if (!qq) throw err(404, "Question inconnue.");
      if (!run.asked.includes(qq.id)) run.asked.push(qq.id);
      touch(run); save(st); await delay(250);
      return { id: qq.id, to: qq.to, answer_md: qq.answer_md };
    }
    if (rest === "/hypotheses") {
      if (method === "GET") return run.hypotheses;
      const h = { id: `h-${Date.now().toString(36)}`, text_md: body.text_md || "", status: body.status || "ouverte", evidence_md: body.evidence_md || "", created_at: now() };
      run.hypotheses.push(h); touch(run); save(st); return h;
    }
    if ((r = rest.match(/^\/hypotheses\/([\w-]+)$/))) {
      const i = run.hypotheses.findIndex((h) => h.id === r[1]);
      if (i < 0) throw err(404, "Hypothèse inconnue.");
      if (method === "DELETE") { run.hypotheses.splice(i, 1); touch(run); save(st); return null; }
      Object.assign(run.hypotheses[i], body); touch(run); save(st); return run.hypotheses[i];
    }
    if (rest === "/notes") {
      if (method === "GET") return { text_md: run.notes };
      run.notes = body.text_md ?? ""; touch(run); save(st); return { text_md: run.notes };
    }
    if (rest === "/hints") {
      const next = HINTS[run.hints.length];
      if (!next) throw err(409, "Tous les indices ont été révélés.");
      run.hints.push({ id: next.id, tier: next.tier, text_md: next.text_md, at: now() }); touch(run); save(st);
      return { hint: next, remaining: HINTS.length - run.hints.length };
    }
    if ((r = rest.match(/^\/milestones\/([\w-]+)\/check$/))) {
      // Réponse { ok: true|false|null, message_md } : vérification partielle, jamais la cause.
      const kpi = body?.kpi || {};
      let result;
      if (r[1] === "M1") {
        const v = Number(kpi.official_value_check);
        result = kpi.official_value_check == null ? { ok: null, message_md: "Renseignez votre recalcul du taux publié." }
          : Math.abs(v - 8.4) <= 0.1 ? { ok: true, message_md: "Votre recalcul correspond au taux publié, à la tolérance près." }
          : { ok: false, message_md: "Votre recalcul ne correspond pas au taux publié. Vérifiez le périmètre et le mois." };
      } else if (r[1] === "M2") {
        result = !kpi.definition_md || kpi.corrected_value == null ? { ok: null, message_md: "Décrivez votre définition et donnez la valeur corrigée." }
          : { ok: true, message_md: "La valeur corrigée est cohérente avec la définition déclarée (contrôle de cohérence, pas de la cause)." };
      } else {
        const months = (body?.causes || []).map((c) => c.start_month).filter(Boolean);
        result = !months.length ? { ok: null, message_md: "Aucune date de début renseignée." }
          : months.every((x) => x >= "2025-01" && x <= "2026-05") ? { ok: true, message_md: "Les dates de début sont dans la période observable." }
          : { ok: false, message_md: "Une date de début sort de la période des données (2025-01 → 2026-05)." };
      }
      run.milestones[r[1]] = { ...result, at: now() };
      // contenu vérifié, pour le signal « modifié depuis la vérification » du brouillon
      run.checked_fp = { ...(run.checked_fp || {}), [r[1]]: mockSectionFp(r[1], body || {}) };
      touch(run); save(st);
      return { id: r[1], ...result };
    }
    if (rest === "/queries") return run.queries;
    if (rest === "/draft" && method === "GET") return draftView(run);
    if (rest === "/draft" && method === "PUT") {
      if (run.status === "submitted") throw err(409, "Cette tentative est déjà soumise.");
      const cur = run.draft?.version || 0;
      // contrat : base_version ≠ version courante → 409 {current_version, current_draft}, rien n'est écrasé
      if (body.base_version != null && body.base_version !== cur) throw err(409, { message: "Le brouillon a été modifié ailleurs.", current_version: cur, current_draft: draftView(run) });
      run.draft = { deliverable: body.deliverable ?? null, self_assessment: body.self_assessment ?? null, updated_at: now(), version: cur + 1 }; save(st);
      return draftView(run);
    }
    if (rest === "/submit" && method === "POST") {
      if (run.status === "submitted") throw err(409, "Cette tentative est déjà soumise.");
      const d = body && body.deliverable ? body.deliverable : body && body.confirm_reveal ? run.draft?.deliverable : body;
      if (!d) throw err(422, { missing: ["brouillon"] });
      const missing = [];
      if (!d.kpi || d.kpi.corrected_value == null) missing.push("kpi.corrected_value");
      if (!(d.memo_md || "").trim()) missing.push("memo_md");
      if (missing.length) throw err(422, { message: "Livrable incomplet.", missing });
      run.status = "submitted"; run.submitted_at = now(); run.deliverable = { ...d, self_assessment: run.draft?.self_assessment ?? d.self_assessment }; touch(run); save(st);
      return { status: "submitted", mode: run.mode, evaluation_url: `/api/runs/${run.run_id}/evaluation` };
    }
    if (rest === "/evaluation") {
      if (run.status !== "submitted") throw err(403, "L'évaluation n'est disponible qu'après la soumission.");
      const ev = await j("evaluation.json");
      ev.run_id = run.run_id; ev.mode = run.mode; ev.submitted_at = run.submitted_at;
      ev.hints_used = run.hints.map(({ id, tier }) => ({ id, tier }));
      ev.deliverable = run.deliverable;
      // contrat (cycle 3) : catégorie à la fois affirmée et écartée
      const dv = run.deliverable || {};
      const cats = new Set((dv.causes || []).map((c) => c.category).filter(Boolean));
      ev.contradictions = (dv.rejected || []).filter((r) => cats.has(r.category)).map((r) => ({ category: r.category, message_md: "Cette catégorie figure à la fois dans vos causes et dans vos pistes écartées." }));
      const known = new Set(run.queries.map((q) => q.query_id));
      ev.foreign_query_ids = [...(dv.causes || []), ...(dv.rejected || [])].flatMap((x) => x.query_ids || []).filter((q) => !known.has(q));
      return ev;
    }
  }
  if (p === "/sql/schema") return j("schema.json");
  if (p === "/sql/query" && method === "POST") {
    const res = await mockQuery(body.sql || "");
    const run = body.run_id && st.runs[body.run_id];
    const query_id = `q-${String((run ? run.queries.length : 0) + 1).padStart(3, "0")}`;
    if (run) {
      run.queries.push({ query_id, sql: body.sql, saved_as: body.save_as || null, row_count: res.row_count, elapsed_ms: res.elapsed_ms, created_at: now() });
      touch(run); save(st);
    }
    return { ...res, query_id };
  }
  if (p === "/progress") {
    const full = await j("progress.json");
    const evaluated = Object.values(st.runs).some((x) => x.status === "submitted" && x.mode === "evaluated");
    if (!evaluated) return { skills: full.skills.map((s) => ({ ...s, evidence: [] })), history: [], recommendations: [{ title: "Commencer la mission de démonstration", why: "Aucune compétence n'est créditée sans preuve : une première mission soumise en apporte.", href: "#/missions/demo-retours" }] };
    full.history = Object.values(st.runs).filter((x) => x.status === "submitted").map((x) => ({ date: x.submitted_at.slice(0, 10), run_id: x.run_id, mission_id: x.mission_id, title: "Pourquoi les retours augmentent-ils ?", mode: x.mode, auto_score: 62 }));
    return full;
  }
  if (p === "/lab/models") return j("lab-models.json");
  if (p === "/lab/run" && method === "POST") { await delay(150); return simulateLab(body.overrides || {}, body.seed); }
  if (p === "/lab/compare" && method === "POST") {
    // Plusieurs tirages par scénario (mêmes graines pour tous) → médiane et bande p10–p90 par jour.
    await delay(200);
    const seed0 = body.seed ?? 7, SEEDS = 9;
    const q = (arr, p) => { const s = [...arr].sort((a, b) => a - b); const i = (s.length - 1) * p; const lo = Math.floor(i); return +(s[lo] + (s[Math.ceil(i)] - s[lo]) * (i - lo)).toFixed(2); };
    const scenarios = body.scenarios.map((sc) => {
      const runs = Array.from({ length: SEEDS }, (_, k) => simulateLab(sc.overrides || {}, seed0 + k * 101));
      const series = {}, bands = {}, summary = {};
      for (const key of Object.keys(runs[0].series)) {
        const n = runs[0].series[key].length;
        series[key] = []; bands[key] = { p10: [], p90: [] };
        for (let i = 0; i < n; i++) { const col = runs.map((r) => r.series[key][i]); series[key].push(q(col, 0.5)); bands[key].p10.push(q(col, 0.1)); bands[key].p90.push(q(col, 0.9)); }
        summary[key] = +(series[key].reduce((a, b) => a + b, 0) / n).toFixed(2);
      }
      return { label: sc.label, overrides: runs[0].overrides, series, bands, summary };
    });
    return { dates: simulateLab({}, seed0).dates, seed: seed0, seeds: SEEDS, scenarios };
  }
  throw err(404, `Route de maquette inconnue : ${method} ${path}`);
}

export function resetMock() { localStorage.removeItem(KEY); }
