// Parties de l'espace de mission : messagerie, documents, dictionnaire de données, journal, hypothèses/notes, marge.
import { html } from "../lib/h.js";
import { useState, useEffect, useRef, useMemo } from "preact/hooks";
import { api } from "../api.js";
import { Markdown, Loading, ErrorState, Empty, useAsync, Async, toast, fmtDateTime, plural } from "../ui.js";
import { highlight } from "../lib/sql.js";
import { nextAction } from "../normalize.js";

// ---------------------------------------------------------------- Messagerie
export function Inbox({ run, runId, reloadRun }) {
  const msgs = run.inbox || [];
  const [sel, setSel] = useState(msgs[msgs.length - 1]?.id);
  const [asking, setAsking] = useState(null);
  const seenKey = `da.seen.${runId}`;
  const [seenLocal, setSeen] = useState(() => JSON.parse(localStorage.getItem(seenKey) || "[]"));
  const seen = [...seenLocal, ...msgs.filter((x) => x.read).map((x) => x.id)];
  useEffect(() => {
    if (!sel || seen.includes(sel)) return;
    const s = [...seenLocal, sel]; setSeen(s); localStorage.setItem(seenKey, JSON.stringify(s));
    // lecture signalée au serveur : certains messages se débloquent après la lecture d'un autre (after_message)
    if (run.status !== "submitted") api.readMessage(runId, sel).then((r) => { if (r?.newly_unlocked?.length) toast(`${r.newly_unlocked.length} nouveau(x) message(s).`); reloadRun(); }).catch(() => {});
  }, [sel]);
  const m = msgs.find((x) => x.id === sel);
  const ask = async (q) => {
    setAsking(q.id);
    try { await api.ask(runId, q.id); await reloadRun(); toast(`Question envoyée à ${q.to}.`); }
    catch (e) { toast(e.message, "bad"); }
    setAsking(null);
  };
  const qs = run.questions || [];
  return html`<div class="inbox">
    <ul class="inbox__list" role="listbox" aria-label="Messages reçus">
      ${msgs.length === 0 && html`<li class="faint" style="padding:12px">Aucun message pour l'instant.</li>`}
      ${[...msgs].reverse().map((x) => html`<li role="option" aria-selected=${x.id === sel} tabindex="0"
          class=${(x.id === sel ? "on " : "") + (seen.includes(x.id) ? "" : "unread")}
          onClick=${() => setSel(x.id)} onKeyDown=${(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), setSel(x.id))}>
        <div class="inbox__from">${x.from}${!seen.includes(x.id) && html`<span class="visually-hidden"> (non lu)</span>`}</div>
        <div class="inbox__subject">${x.subject}</div>
        <div class="faint inbox__role">${x.role}</div>
      </li>`)}
    </ul>
    <article class="inbox__read" aria-live="polite">
      ${m ? html`<header><div class="label">${m.role}${m.at ? " · " + fmtDateTime(m.at) : ""}</div><h2 class="inbox__title">${m.subject}</h2><div class="muted">De : ${m.from}</div></header>
        <${Markdown} src=${m.body_md} className="prose prose--sans" />` : html`<${Empty} compact title="Sélectionnez un message" />`}
      <div class="section-rule"><h2>Poser une question</h2></div>
      <p class="faint" style="font-size:var(--text-sm)">Les réponses reflètent le point de vue de chaque interlocuteur. De nouvelles questions deviennent possibles au fil de l'enquête.</p>
      ${qs.length === 0 ? html`<p class="faint">Aucune question disponible pour l'instant.</p>` : html`<ul class="questions">
        ${qs.map((q) => html`<li class=${q.asked ? "asked" : ""}>
          <div class="questions__q"><span class="label">À ${q.to}</span><p>${q.text}</p></div>
          ${q.asked ? html`<div class="questions__a"><${Markdown} src=${q.answer_md} className="prose prose--sans" /></div>`
            : html`<button class="btn btn--sm" disabled=${asking === q.id || run.status === "submitted"} onClick=${() => ask(q)}>${asking === q.id ? "Envoi…" : "Demander"}</button>`}
        </li>`)}
      </ul>`}
    </article>
  </div>`;
}

// ---------------------------------------------------------------- Documents
export function Documents({ mission, runId, reloadRun }) {
  const list = useAsync(() => api.documents(mission.world), [mission.world]);
  const [sel, setSel] = useState(null);
  const [doc, setDoc] = useState({ loading: false });
  const open = async (d) => {
    setSel(d.id); setDoc({ loading: true });
    try {
      const x = await api.document(mission.world, d.id, runId);
      setDoc({ loading: false, data: typeof x === "string" ? { ...d, body_md: x } : x });
      reloadRun();
    } catch (error) { setDoc({ loading: false, error }); }
  };
  return html`<${Async} state=${list}>${(docs) => html`<div class="docs">
    <ul class="docs__list">${docs.map((d) => html`<li><button class=${"docs__item" + (sel === d.id ? " on" : "")} aria-pressed=${sel === d.id} onClick=${() => open(d)}>
      <span class="label">${d.kind || "document"} · ${d.date || ""}</span><span class="docs__title">${d.title}</span><span class="faint">${d.author || ""}</span></button></li>`)}</ul>
    <article class="docs__read">
      ${!sel ? html`<${Empty} title="Choisissez un document" body="Notes de direction, procédures, comptes rendus : ils donnent le contexte que les données ne disent pas." />`
        : doc.loading ? html`<${Loading} />` : doc.error ? html`<${ErrorState} error=${doc.error} />`
        : html`<div class="label">${doc.data.kind || ""} · ${doc.data.author || ""} · ${doc.data.date || ""}</div><${Markdown} src=${doc.data.body_md || doc.data.content_md || doc.data.markdown || ""} />`}
    </article>
  </div>`}<//>`;
}

// ---------------------------------------------------------------- Dictionnaire de données
export function DataDictionary({ setSql, sql, go }) {
  const st = useAsync(() => api.schema(), []);
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState(null);
  const insert = (s, t) => { setSql(`SELECT *\nFROM ${s}.${t}\nLIMIT 100;`); go("sql"); };
  return html`<${Async} state=${st}>${(schema) => {
    const f = filter.toLowerCase();
    const schemas = (schema.schemas || []).map((s) => ({ ...s, tables: s.tables.filter((t) => !f || `${s.name}.${t.name} ${t.comment || ""} ${t.columns.map((c) => c.name + " " + (c.comment || "")).join(" ")}`.toLowerCase().includes(f)) })).filter((s) => s.tables.length);
    return html`<div class="dict">
      <label class="field" style="max-width:420px;margin-bottom:16px"><span>Chercher une table ou une colonne</span><input class="input" type="search" value=${filter} onInput=${(e) => setFilter(e.currentTarget.value)} placeholder="ex. date, statut" /></label>
      ${schemas.length === 0 && html`<${Empty} compact title="Rien ne correspond" body="Essayez un autre mot : les commentaires des colonnes sont en français." />`}
      ${schemas.map((s) => html`<section class="dict__schema">
        <h2 class="dict__schema-name"><span class="mono">${s.name}</span> <span class="muted">${s.comment || ""}</span></h2>
        <ul class="dict__tables">${s.tables.map((t) => { const k = `${s.name}.${t.name}`; const isOpen = open === k || !!f; return html`<li>
          <div class="dict__table-head">
            <button class="dict__toggle" aria-expanded=${isOpen} onClick=${() => setOpen(open === k ? null : k)}><span class="mono">${k}</span><span class="muted">${t.comment || ""}</span><span class="faint mono">${t.kind === "view" ? "vue · " : ""}${t.columns.length} col.${t.estimated_rows != null ? " · ≈ " + Number(t.estimated_rows).toLocaleString("fr-FR") + " lignes" : ""}</span></button>
            <button class="btn btn--sm" onClick=${() => insert(s.name, t.name)}>Interroger</button>
          </div>
          ${isOpen && html`<table class="data-table dict__cols"><thead><tr><th>colonne</th><th>type</th><th>signification</th></tr></thead>
            <tbody>${t.columns.map((c) => html`<tr><td class="mono">${c.name}</td><td class="mono faint">${c.type}</td><td style="white-space:normal">${c.comment || html`<span class="faint">non documentée</span>`}</td></tr>`)}</tbody></table>`}
          ${isOpen && t.sql && html`<details class="dict__viewsql"><summary>Définition SQL de la vue</summary><pre class="sql-code" dangerouslySetInnerHTML=${{ __html: highlight(t.sql) }}></pre></details>`}
        </li>`; })}</ul>
      </section>`)}
    </div>`;
  }}<//>`;
}

// ---------------------------------------------------------------- Journal
export function Journal({ run, setSql, go }) {
  const qs = [...(run.queries || [])].sort((x, y) => String(y.created_at || "").localeCompare(String(x.created_at || "")));
  const [only, setOnly] = useState(false);
  const shown = only ? qs.filter((q) => q.saved_as) : qs;
  if (!qs.length) return html`<${Empty} title="Votre journal est vide" body="Chaque requête exécutée dans l'explorateur apparaît ici, avec son identifiant : c'est ce que vous citerez comme preuve." action=${{ label: "Ouvrir l'explorateur SQL", onClick: () => go("sql") }} />`;
  return html`<div class="journal">
    <div class="journal__bar"><label><input type="checkbox" checked=${only} onChange=${(e) => setOnly(e.currentTarget.checked)} /> Requêtes sauvegardées seulement</label><span class="faint">${qs.length} requête${qs.length > 1 ? "s" : ""}</span></div>
    <ol class="journal__list">${shown.map((q) => html`<li>
      <div class="journal__meta"><span class="mono tag">${q.query_id}</span>${q.saved_as && html`<b>${q.saved_as}</b>`}<span class="faint">${fmtDateTime(q.created_at)} · ${q.row_count != null ? plural(q.row_count, "ligne") : "? lignes"} · ${q.elapsed_ms ?? "?"} ms</span>${q.error && html`<span class="tag tag--bad">erreur</span>`}</div>
      <pre class="journal__sql"><code dangerouslySetInnerHTML=${{ __html: highlight(q.sql || "") }}></code></pre>
      <button class="btn btn--sm btn--ghost" onClick=${() => { setSql(q.sql); go("sql"); }}>Rouvrir dans l'éditeur</button>
    </li>`)}</ol>
  </div>`;
}

// ---------------------------------------------------------------- Hypothèses et notes
const STATUSES = [["ouverte", "Ouverte", "warn"], ["confirmée", "Confirmée", "good"], ["écartée", "Écartée", ""]];
export function Hypotheses({ run, runId, reloadRun }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const locked = run.status === "submitted";
  const add = async (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    try { await api.addHypothesis(runId, { text_md: text.trim(), status: "ouverte", evidence_md: "" }); setText(""); await reloadRun(); }
    catch (err) { toast(err.message, "bad"); }
    setBusy(false);
  };
  const patch = async (h, changes) => { try { await api.patchHypothesis(runId, h.id, changes); await reloadRun(); } catch (err) { toast(err.message, "bad"); } };
  const del = async (h) => { if (!confirm("Supprimer cette hypothèse ?")) return; try { await api.deleteHypothesis(runId, h.id); await reloadRun(); } catch (err) { toast(err.message, "bad"); } };
  const hs = run.hypotheses || [];
  return html`<div class="hyp-layout">
    <div>
      ${!locked && html`<form class="hyp-add" onSubmit=${add}>
        <label class="field"><span>Nouvelle hypothèse</span><input class="input" value=${text} onInput=${(e) => setText(e.currentTarget.value)} placeholder="Une explication testable : quoi, où, depuis quand" /></label>
        <button class="btn btn--primary" disabled=${busy || !text.trim()}>Ajouter</button>
      </form>`}
      ${hs.length === 0 ? html`<${Empty} compact title="Aucune hypothèse" body="Une hypothèse est une explication testable. Écrivez-la avant de chercher à la confirmer : cela évite de ne voir que ce qui l'arrange." />`
        : html`<ul class="hyp-list">${hs.map((h) => html`<li class=${"hyp hyp--" + (h.status === "confirmée" ? "good" : h.status === "écartée" ? "off" : "open")}>
          <div class="hyp__head">
            <p class="hyp__text">${h.text_md}</p>
            <div class="hyp__status" role="group" aria-label="Statut">
              ${STATUSES.map(([v, l]) => html`<button class="chip" aria-pressed=${h.status === v} disabled=${locked} onClick=${() => patch(h, { status: v })}>${l}</button>`)}
            </div>
          </div>
          <${EvidenceField} h=${h} onSave=${(ev) => patch(h, { evidence_md: ev })} locked=${locked} />
          ${!locked && html`<button class="btn btn--ghost btn--sm btn--danger" onClick=${() => del(h)}>Supprimer</button>`}
        </li>`)}</ul>`}
    </div>
    <${Notes} runId=${runId} run=${run} locked=${locked} />
  </div>`;
}
function EvidenceField({ h, onSave, locked }) {
  const [v, setV] = useState(h.evidence_md || "");
  useEffect(() => setV(h.evidence_md || ""), [h.evidence_md]);
  return html`<label class="field hyp__evidence"><span>Preuves ou raisons <span class="hint">(citez les requêtes : q-003…)</span></span>
    <textarea class="textarea" rows="2" value=${v} disabled=${locked} onInput=${(e) => setV(e.currentTarget.value)} onBlur=${() => v !== (h.evidence_md || "") && onSave(v)}></textarea></label>`;
}
function Notes({ runId, run, locked }) {
  const [v, setV] = useState(run.notes?.text_md ?? "");
  const [status, setStatus] = useState("");
  const t = useRef(null);
  const onInput = (e) => {
    const val = e.currentTarget.value;
    setV(val); setStatus("modifié");
    clearTimeout(t.current);
    t.current = setTimeout(async () => { try { await api.saveNotes(runId, val); setStatus("enregistré " + new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })); } catch (err) { setStatus("échec de l'enregistrement"); } }, 700);
  };
  return html`<section class="notes">
    <div class="notes__head"><h2 class="label">Notes libres</h2><span class="faint" aria-live="polite" style="font-size:var(--text-xs)">${status}</span></div>
    <textarea class="textarea notes__area" aria-label="Notes libres" value=${v} onInput=${onInput} disabled=${locked} placeholder="Carnet de terrain : ce que vous remarquez, ce qu'il faudra vérifier…"></textarea>
  </section>`;
}

// ---------------------------------------------------------------- Marge (colonne de droite)
// Messages non lus : état serveur (read) complété par la mémoire locale des messages ouverts.
function unreadCount(run) {
  let local = [];
  try { local = JSON.parse(localStorage.getItem(`da.seen.${run.run_id}`) || "[]"); } catch {}
  if (!Array.isArray(local)) local = [];
  return (run.inbox || []).filter((m) => !m.read && !local.includes(m.id)).length;
}
// Prochaine action : celle que calcule le serveur (run.next_action) en priorité ; sinon déduction locale.
function nextStep(run, tab) {
  const srv = nextAction(run.next_action ?? run.resume?.next_action, run.run_id);
  if (srv) return { ...srv, server: true };
  const q = (run.queries || []).length, h = (run.hypotheses || []).length;
  if (run.status === "submitted") return { text: "Lire l'évaluation et le corrigé.", href: `#/evaluation/${run.run_id}` };
  if (unreadCount(run) > 0) return { text: "Lire les messages de vos interlocuteurs.", tab: "messages" };
  if (q === 0) return { text: "Parcourir le dictionnaire, puis lancer une première requête.", tab: "donnees" };
  if (h === 0) return { text: "Écrire une première hypothèse testable.", tab: "hypotheses" };
  if (q < 5) return { text: "Tester vos hypothèses en SQL ; sauvegardez les requêtes probantes.", tab: "sql" };
  const ml = run.milestone_list || [];
  const done = ml.filter((m) => m.done).length;
  if (ml.length && done === ml.length) return { text: "Tous les jalons sont vérifiés : relisez, puis soumettez le livrable.", tab: "livrable" };
  if (done > 0) return { text: `Continuer le livrable : ${done} jalon${done > 1 ? "s" : ""} sur ${ml.length} vérifié${done > 1 ? "s" : ""}.`, tab: "livrable" };
  return { text: "Commencer à remplir le livrable, section par section.", tab: "livrable" };
}
export function Margin({ run, runId, reloadRun, go, tab, mission }) {
  const [quick, setQuick] = useState("");
  const [busy, setBusy] = useState(false);
  const step = nextStep(run, tab);
  const hints = run.hints_used || [];
  const open = (run.hypotheses || []).filter((x) => x.status === "ouverte");
  const addQuick = async (e) => { e.preventDefault(); if (!quick.trim()) return; await api.addHypothesis(runId, { text_md: quick.trim(), status: "ouverte", evidence_md: "" }); setQuick(""); reloadRun(); toast("Hypothèse ajoutée."); };
  const hint = async () => {
    if (!confirm("Révéler l'indice suivant ? Son usage est tracé et visible dans l'évaluation.")) return;
    setBusy(true);
    try { await api.hint(runId); await reloadRun(); } catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return html`<aside class="workspace__margin" aria-label="Marge de travail">
    <section>
      <h2 class="label">Prochaine action</h2>
      <p class="margin__next" data-testid="next-action">${step.text}</p>
      ${step.why && html`<p class="faint" style="font-size:var(--text-xs);margin:0 0 8px">${step.why}</p>`}
      ${step.tab && step.tab !== tab && html`<button class="btn btn--sm" onClick=${() => go(step.tab)}>Y aller</button>`}
      ${step.href && html`<a class="btn btn--sm" href=${step.href}>Y aller</a>`}
    </section>
    <section>
      <h2 class="label">Hypothèses ouvertes <span class="num">${open.length}</span></h2>
      ${open.length ? html`<ul class="margin__hyps">${open.slice(0, 4).map((x) => html`<li>${x.text_md}</li>`)}</ul>` : html`<p class="faint">Aucune.</p>`}
      ${run.status !== "submitted" && html`<form onSubmit=${addQuick} class="margin__quick"><label class="visually-hidden" for="quick-h">Hypothèse rapide</label><input id="quick-h" class="input" placeholder="Noter une hypothèse…" value=${quick} onInput=${(e) => setQuick(e.currentTarget.value)} /></form>`}
    </section>
    <section>
      <h2 class="label">Indices</h2>
      ${hints.length ? html`<ol class="margin__hints">${hints.map((x) => html`<li><span class="tag">niveau ${x.tier}</span> <${Markdown} src=${x.text_md || ""} className="prose prose--inline" /></li>`)}</ol>` : html`<p class="faint">Aucun indice utilisé.</p>`}
      ${run.status !== "submitted" && html`<button class="btn btn--sm btn--ghost" onClick=${hint} disabled=${busy}>Demander un indice</button>`}
      <p class="faint" style="font-size:var(--text-xs)">Les indices sont tracés dans l'évaluation${run.hints_remaining != null ? ` · ${run.hints_remaining} restant${run.hints_remaining > 1 ? "s" : ""}` : ""}.</p>
    </section>
  </aside>`;
}

// ---------------------------------------------------------------- Bandeau « Où j'en étais » (GET /runs/{id} → resume)
const msLabel = (m) => (m.ok === true || m.status === "ok" ? "conforme" : m.ok === false || m.status === "ecart" ? "pas encore" : "incomplet");
export function ResumeBanner({ run, go, setSql }) {
  const key = `da.resume.hidden.${run.run_id}`;
  const [hidden, setHidden] = useState(() => sessionStorage.getItem(key) === "1");
  const r = run.resume;
  if (!r || hidden || run.status === "submitted") return null;
  const saved = r.saved_queries || [];
  const open = r.open_hypotheses || [];
  if (!saved.length && !open.length && !r.last_milestone) return null;
  const hide = () => { sessionStorage.setItem(key, "1"); setHidden(true); };
  return html`<section class="resume-banner" aria-label="Où j'en étais">
    <div class="resume-banner__title"><span class="label">Où j'en étais</span>${r.last_activity && html`<span class="faint"> · dernière activité ${fmtDateTime(r.last_activity)}</span>`}</div>
    <div class="resume-banner__cols">
      ${open.length > 0 && html`<div><b>${open.length} hypothèse${open.length > 1 ? "s" : ""} ouverte${open.length > 1 ? "s" : ""}</b><ul>${open.slice(0, 2).map((h) => html`<li>${h.text_md}</li>`)}</ul><button class="linkish" onClick=${() => go("hypotheses")}>Les reprendre</button></div>`}
      ${saved.length > 0 && html`<div><b>Dernières requêtes sauvegardées</b><ul>${saved.map((q) => html`<li><span class="mono faint">${q.query_id}</span> ${q.saved_as}</li>`)}</ul><button class="linkish" onClick=${() => go("journal")}>Ouvrir le journal</button></div>`}
      ${r.last_milestone && html`<div><b>Dernier jalon vérifié</b><p style="margin:4px 0">${r.last_milestone.id} — ${msLabel(r.last_milestone)}</p><button class="linkish" onClick=${() => go("livrable")}>Continuer le livrable</button></div>`}
    </div>
    <button class="btn btn--ghost btn--sm resume-banner__close" onClick=${hide} aria-label="Masquer le bandeau « Où j'en étais »">Masquer</button>
  </section>`;
}
