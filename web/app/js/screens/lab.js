// Laboratoire : (1) composer 2 à 4 scénarios avec les leviers, (2) ÉCRIRE SA PRÉDICTION (sens et ordre de grandeur de
// l'effet sur 1 ou 2 indicateurs), (3) lancer à conditions initiales identiques, (4) confronter prédiction et résultat.
// Graphiques alignés (petits multiples), médiane et bande p10–p90 sur plusieurs tirages.
import { html } from "../lib/h.js";
import { useState, useRef, useEffect } from "preact/hooks";
import { api } from "../api.js";
import { PageHeader, Async, useAsync, Markdown, useLocal, Loading, ErrorState, Empty } from "../ui.js";
import { SmallMultiples, SERIES, fmtNum } from "../lib/charts.js";

// scénarios numérotés S1, S2… (les lettres A, B désignent déjà des entrepôts dans les leviers)
const LETTERS = ["S1", "S2", "S3", "S4"];
// Agrège des séries journalières longues en moyennes hebdomadaires (médiane et bornes comprises).
function weekly(d) {
  if (!d.dates || d.dates.length <= 70) return { ...d, aggregated: false };
  const groups = [];
  for (let i = 0; i < d.dates.length; i += 7) groups.push([i, Math.min(d.dates.length, i + 7)]);
  const avg = (arr) => groups.map(([a, b]) => { const sl = arr.slice(a, b).filter((v) => v != null); return sl.length ? +(sl.reduce((x, y) => x + y, 0) / sl.length).toFixed(2) : null; });
  return {
    aggregated: true, dates: groups.map(([a]) => d.dates[a]),
    scenarios: d.scenarios.map((s) => ({ ...s, series: Object.fromEntries(Object.entries(s.series).map(([k, v]) => [k, avg(v)])), bands: s.bands ? Object.fromEntries(Object.entries(s.bands).map(([k, b]) => [k, { p10: avg(b.p10), p90: avg(b.p90) }])) : undefined })),
  };
}
const DIRS = [["hausse", "Hausse"], ["baisse", "Baisse"], ["stable", "Quasi stable"]];
// Ordre de grandeur : variation RELATIVE par rapport à S1 (un indicateur déjà en % bouge aussi en points : on affiche les deux).
const MAGS = [["faible", "< 5 % relatif"], ["moyen", "5 à 20 % relatif"], ["fort", "> 20 % relatif"]];
const isPct = (unit) => /^%/.test((unit || "").trim());
/** Écart lisible : « −5,7 pts (−6,1 % relatif) » pour un indicateur en %, « +10,2 % relatif » sinon. */
export function deltaLabel(v, r, unit) {
  if (v == null || r == null || !r) return "";
  const rel = ((v - r) / Math.abs(r)) * 100;
  const sg = (x) => (x > 0 ? "+" : x < 0 ? "−" : "");
  const relTxt = `${sg(rel)}${fmtNum(Math.abs(rel), 1)} % relatif`;
  return isPct(unit) ? `${sg(v - r)}${fmtNum(Math.abs(v - r), 1)} pts (${relTxt})` : relTxt;
}
/** Sens prédit confronté à l'effet observé (Δ en %) : « juste », « proche » (écart trop faible pour trancher, ou de même
 *  signe à la frontière du seuil de 2 %), « contraire » (effet net dans l'autre sens). */
export function dirVerdict(dir, delta) {
  const a = Math.abs(delta);
  const obs = a < 2 ? "stable" : delta > 0 ? "hausse" : "baisse";
  if (dir === obs) return "juste";
  if (obs === "stable") return (dir === "hausse" && delta >= 0) || (dir === "baisse" && delta <= 0) ? "proche" : a < 1 ? "proche" : "contraire";
  if (dir === "stable") return a < 5 ? "proche" : "contraire";
  return "contraire";
}
const VERDICT = { juste: ["juste", "good"], proche: ["proche", "warn"], contraire: ["contraire", "bad"] };
const defaults = (model) => Object.fromEntries(model.levers.map((l) => [l.id, l.default]));
const observed = (delta) => {
  const dir = Math.abs(delta) < 2 ? "stable" : delta > 0 ? "hausse" : "baisse";
  const a = Math.abs(delta);
  return { dir, mag: a < 5 ? "faible" : a <= 20 ? "moyen" : "fort" };
};

function Segmented({ id, options, value, onChange, label }) {
  return html`<div class="segmented" role="radiogroup" aria-label=${label}>
    ${options.map((o) => { const v = o.value ?? o; return html`<label class=${value === v ? "on" : ""}><input type="radio" name=${id} value=${v} checked=${value === v} onChange=${() => onChange(v)} />${o.label ?? o}</label>`; })}
  </div>`;
}

function LeverControl({ lever, value, base, onChange }) {
  const changed = value !== base;
  const id = "lv-" + lever.id;
  let input;
  if (lever.type === "bool") input = html`<${Segmented} id=${id} label=${lever.label} value=${!!value} onChange=${onChange} options=${[{ value: false, label: "non" }, { value: true, label: "oui" }]} />`;
  else if (lever.type === "enum") input = html`<${Segmented} id=${id} label=${lever.label} value=${value} onChange=${onChange} options=${lever.options} />`;
  else input = html`<div class="range"><input id=${id} type="range" min=${lever.min} max=${lever.max} step=${lever.step || (lever.type === "int" ? 1 : 0.01)} value=${value} onInput=${(e) => onChange(lever.type === "int" ? parseInt(e.currentTarget.value, 10) : parseFloat(e.currentTarget.value))} /><output for=${id} class="mono">${fmtNum(value)} ${lever.unit || ""}</output></div>`;
  return html`<div class=${"lever" + (changed ? " lever--changed" : "")}>
    <${lever.type === "bool" || lever.type === "enum" ? "span" : "label"} for=${id} class="lever__label">${lever.label}${changed && html` <span class="tag tag--accent" title=${`Référence : ${base}`}>modifié</span>`}<//>
    ${input}
    ${lever.cost_model && html`<div class="faint lever__cost">${lever.cost_model}</div>`}
  </div>`;
}

function Prediction({ model, scen, pred, setPred }) {
  const target = pred.target ?? 1;
  const items = pred.items || [];
  const setItem = (i, k, v) => { const it = [...items]; it[i] = { ...it[i], [k]: v }; setPred({ ...pred, items: it }); };
  return html`<section class="prediction" aria-labelledby="pred-h">
    <h2 id="pred-h" class="label">Votre prédiction, avant de lancer</h2>
    <p class="faint" style="margin:0 0 8px;font-size:var(--text-sm)">Écrire ce que l'on attend avant de voir le résultat est le meilleur moyen de découvrir ce que l'on ne comprend pas encore.</p>
    <p class="faint lab__units" data-testid="lab-units" style="margin:0 0 8px;font-size:var(--text-xs)">L'ordre de grandeur se lit en <b>variation relative</b> par rapport à S1. Exemple : un taux qui passe de 90 % à 85,5 % perd 4,5 <b>points</b>, soit 5 % <b>relatif</b>.</p>
    <label class="field"><span>Scénario comparé à S1 (référence)</span><select class="select" value=${target} onChange=${(e) => setPred({ ...pred, target: +e.currentTarget.value })}>${scen.slice(1).map((s, i) => html`<option value=${i + 1}>${LETTERS[i + 1]} — ${s.label}</option>`)}</select></label>
    ${[0, 1].map((i) => { const it = items[i] || {}; return html`<div class="prediction__row">
      <label class="field"><span>Indicateur ${i + 1}${i ? " (facultatif)" : ""}</span><select class="select" value=${it.indicator || ""} onChange=${(e) => setItem(i, "indicator", e.currentTarget.value)}><option value="">—</option>${model.indicators.map((x) => html`<option value=${x.id}>${x.label}</option>`)}</select></label>
      ${it.indicator && html`<${Segmented} id=${"pd" + i} label="Sens" value=${it.dir} onChange=${(v) => setItem(i, "dir", v)} options=${DIRS.map(([value, label]) => ({ value, label }))} />
        <${Segmented} id=${"pm" + i} label="Ordre de grandeur" value=${it.mag} onChange=${(v) => setItem(i, "mag", v)} options=${MAGS.map(([value, label]) => ({ value, label }))} />`}
    </div>`; })}
  </section>`;
}

function Confrontation({ model, data, pred, history }) {
  const t = pred.target ?? 1;
  const s = data.scenarios[t], ref = data.scenarios[0];
  if (!s) return null;
  const rows = (pred.items || []).filter((x) => x && x.indicator).map((it) => {
    const ind = model.indicators.find((x) => x.id === it.indicator);
    const v = s.summary?.[it.indicator], r = ref.summary?.[it.indicator];
    const delta = r ? ((v - r) / Math.abs(r)) * 100 : 0;
    const obs = observed(delta);
    const verdict = dirVerdict(it.dir, delta);
    return { ind, it, v, r, delta, obs, verdict, dirOk: verdict !== "contraire", magOk: !it.mag || it.mag === obs.mag };
  });
  const hits = history.filter((h) => h.dirOk).length;
  return html`<section class="confront" aria-live="polite">
    <div class="section-rule"><h2>Prédiction et résultat</h2></div>
    <div class="table-wrap"><table class="data-table"><thead><tr><th>indicateur (${LETTERS[t]} vs S1)</th><th>vous aviez prédit</th><th>observé (moyenne, médiane des tirages)</th><th>sens</th><th>ordre de grandeur</th></tr></thead>
      <tbody>${rows.map((x) => html`<tr>
        <td>${x.ind?.label}</td>
        <td>${DIRS.find((d) => d[0] === x.it.dir)?.[1] || "—"}${x.it.mag ? " · " + MAGS.find((m) => m[0] === x.it.mag)[1] : ""}</td>
        <td class="mono">${fmtNum(x.r)} → ${fmtNum(x.v)} ${x.ind?.unit || ""} (${deltaLabel(x.v, x.r, x.ind?.unit)})</td>
        <td><span class=${"tag tag--" + VERDICT[x.verdict][1]} title=${x.verdict === "proche" ? "Écart inférieur à 2 % : trop faible pour trancher entre votre prédiction et « quasi stable »." : ""}>${VERDICT[x.verdict][0]}</span></td>
        <td>${!x.it.mag ? html`<span class="faint">non prédit</span>` : x.magOk ? html`<span class="tag tag--good">juste</span>` : html`<span class="tag tag--warn">différent</span>`}</td>
      </tr>`)}</tbody></table></div>
    ${rows.some((x) => x.verdict === "proche") && html`<p class="faint" style="font-size:var(--text-sm);margin-top:8px">« proche » : l'effet observé est inférieur à 2 %, trop faible pour distinguer votre prédiction d'un effet quasi nul. Comparez avec la bande p10–p90 des graphiques.</p>`}
    ${rows.some((x) => x.verdict === "contraire" || !x.magOk) ? html`<div class="callout callout-exercice" data-title="À creuser" style="margin-top:12px">Le résultat contredit au moins une de vos attentes. Avant de conclure que le modèle a tort, cherchez le mécanisme : un délai, une saturation, un effet indirect ? Relisez les hypothèses du modèle ci-dessous.</div>`
      : html`<p class="muted" style="margin-top:12px">Vos attentes sont confirmées. Essayez un levier dont l'effet vous semble moins évident.</p>`}
    ${history.length > 1 && html`<p class="faint" style="font-size:var(--text-sm)">Sur vos ${history.length} dernières prédictions, le sens était juste ${hits} fois.</p>`}
  </section>`;
}

function LabModel({ model }) {
  const base = defaults(model);
  const [scen, setScen] = useState([{ label: "Référence", overrides: { ...base } }, { label: "Variante", overrides: { ...base } }]);
  const [active, setActive] = useState(1);
  const [res, setRes] = useState({});
  const [seed, setSeed] = useState(7);
  const [pred, setPred] = useState({ target: 1, items: [] });
  const [shownPred, setShownPred] = useState(null);
  const [history, setHistory] = useLocal(`da.lab.predictions.${model.id}`, []);
  const set = (k, v) => setScen((s) => s.map((x, i) => (i === active ? { ...x, overrides: { ...x.overrides, [k]: v } } : x)));
  const add = () => { if (scen.length >= 4) return; setScen([...scen, { label: "Variante " + LETTERS[scen.length], overrides: { ...scen[active].overrides } }]); setActive(scen.length); };
  const remove = (i) => { if (scen.length <= 2) return; setScen(scen.filter((_, k) => k !== i)); setActive(Math.max(0, Math.min(active, scen.length - 2))); if ((pred.target ?? 1) >= scen.length - 1) setPred({ ...pred, target: 1 }); };
  const ready = (pred.items || []).some((x) => x && x.indicator && x.dir);
  const run = async () => {
    setRes({ loading: true });
    const frozen = structuredClone(pred);
    try {
      const out = await api.labCompareSeeds(model, scen.map((s) => ({ label: s.label, overrides: s.overrides })), seed, 5, (i, n) => setRes({ loading: true, progress: `tirage ${i + 1} sur ${n}` }));
      setRes({ data: out });
      setShownPred(frozen);
      // mémoriser la justesse du sens pour l'indicateur de calibration
      const s = out.scenarios[frozen.target ?? 1], r = out.scenarios[0];
      const add = (frozen.items || []).filter((x) => x && x.indicator && x.dir).map((x) => { const d = ((s.summary[x.indicator] - r.summary[x.indicator]) / Math.abs(r.summary[x.indicator] || 1)) * 100; return { at: Date.now(), indicator: x.indicator, dirOk: dirVerdict(x.dir, d) !== "contraire" }; });
      setHistory((h) => [...h, ...add].slice(-30));
    } catch (error) { setRes({ error }); }
  };
  const d = res.data;
  // les résultats apparaissent sous le bouton : on les amène dans le champ de vision une fois calculés
  const resRef = useRef(null);
  useEffect(() => { if (d && resRef.current) resRef.current.scrollIntoView({ behavior: "smooth", block: "start" }); }, [d]);
  const changedKeys = (o) => Object.keys(o).filter((k) => o[k] !== base[k]);
  return html`<div class="lab">
    <aside class="lab__controls" aria-label="Scénarios et leviers">
      <div class="label">1 · Scénarios</div>
      <div class="lab__scen-tabs" role="tablist" aria-label="Scénarios">
        ${scen.map((s, i) => html`<button role="tab" class="lab__scen" aria-selected=${i === active} onClick=${() => setActive(i)}>
          <i style=${{ borderColor: SERIES[i], borderTopStyle: i ? "dashed" : "solid" }}></i>${LETTERS[i]}</button>`)}
        ${scen.length < 4 && html`<button class="btn btn--sm btn--ghost" onClick=${add}>+ scénario</button>`}
      </div>
      <div class="lab__scen-head">
        <label class="field"><span>Nom du scénario ${LETTERS[active]}</span><input class="input" value=${scen[active].label} onInput=${(e) => setScen((s) => s.map((x, i) => (i === active ? { ...x, label: e.currentTarget.value } : x)))} /></label>
        ${active > 0 && scen.length > 2 && html`<button class="btn btn--ghost btn--sm btn--danger" onClick=${() => remove(active)}>Retirer</button>`}
      </div>
      ${active === 0 && html`<p class="faint" style="font-size:var(--text-xs);margin:0">S1 est la référence : les autres scénarios lui sont comparés.</p>`}
      ${model.levers.map((l) => html`<${LeverControl} lever=${l} value=${scen[active].overrides[l.id]} base=${base[l.id]} onChange=${(v) => set(l.id, v)} />`)}
      <p class="faint" style="font-size:var(--text-xs);margin:8px 0 0">Étapes suivantes : prédiction et lancement, à côté des résultats.</p>
    </aside>
    <div class="lab__results">
      <div class="callout callout-attention" data-title="Simulation, pas prédiction du réel">Ce modèle rejoue des mécanismes supposés, avec des paramètres choisis. Il sert à comprendre des dynamiques (délais, saturation, compromis), pas à prévoir ce qui se passerait dans une entreprise réelle.</div>
      <div class="lab__launch" data-testid="lab-launch">
        <div class="label">2 · Prédiction</div>
        <${Prediction} model=${model} scen=${scen} pred=${pred} setPred=${setPred} />
        <div class="lab__runrow">
          <label class="field"><span>Graine des tirages <span class="hint">(commune à tous les scénarios)</span></span><input class="input mono" type="number" value=${seed} onInput=${(e) => setSeed(parseInt(e.currentTarget.value || "0", 10))} /></label>
          <div><div class="label">3 · Simulation</div>
          <button class="btn btn--primary btn--lg lab__run" onClick=${run} disabled=${res.loading || !ready}>${res.loading ? "Simulation…" : "Lancer la comparaison"}</button></div>
        </div>
        ${!ready && html`<p class="faint" style="font-size:var(--text-xs);margin:0">Choisissez au moins un indicateur et un sens d'effet pour lancer.</p>`}
      </div>
      <div ref=${resRef} class="lab__anchor" data-testid="lab-results"></div>
      ${!d && !res.loading && !res.error && html`<${Empty} title="Aucune simulation lancée" body="Composez un scénario S2 différent de la référence, écrivez votre prédiction, puis lancez : le résultat sera confronté à ce que vous attendiez." />`}
      ${res.loading && html`<p class="muted mono" aria-live="polite">Simulation en cours${res.progress ? " · " + res.progress : ""}…</p><${Loading} lines=${5} label="Simulation en cours" />`}
      ${res.error && html`<${ErrorState} error=${res.error} retry=${run} title="La simulation a échoué" />`}
      ${d && html`
        ${shownPred && html`<${Confrontation} model=${model} data=${d} pred=${shownPred} history=${history} />`}
        <div class="section-rule"><h2>Indicateurs, scénario par scénario</h2></div>
        <p class="muted">Mêmes conditions initiales, mêmes tirages (graine ${d.seed ?? seed}${d.seeds ? `, ${d.seeds} tirages` : ""}) : les écarts viennent uniquement des leviers. Trait : médiane ; bande : 80 % des tirages (p10–p90).</p>
        ${(() => { const w = weekly(d); return html`
        <p class="faint" style="font-size:var(--text-sm)">${w.aggregated ? "Moyennes hebdomadaires (les séries journalières sont agrégées pour la lisibilité). " : ""}Graphiques alignés sur le même axe du temps : comparez quand les effets apparaissent, pas seulement leur taille.</p>
        <${SmallMultiples} dates=${w.dates} columns=${1}
          panels=${model.indicators.filter((ind) => w.scenarios[0].series[ind.id]).map((ind) => ({ title: ind.label, unit: ind.unit, height: 200, series: w.scenarios.map((s, k) => ({ id: s.label, label: LETTERS[k] + " · " + s.label, values: s.series[ind.id], band: s.bands?.[ind.id] ? { lo: s.bands[ind.id].p10, hi: s.bands[ind.id].p90 } : undefined })) }))} />`; })()}
        <div class="section-rule"><h2>Bilan sur la période</h2></div>
        <div class="table-wrap"><table class="data-table lab__table">
          <thead><tr><th>scénario</th><th>leviers modifiés</th>${model.indicators.map((i) => html`<th class="n">${i.label}</th>`)}</tr></thead>
          <tbody>${d.scenarios.map((s, k) => { const ov = s.overrides || scen[k]?.overrides || {}; const ch = changedKeys(ov); return html`<tr>
            <td><i class="lab__sw" style=${{ borderColor: SERIES[k], borderTopStyle: k ? "dashed" : "solid" }}></i>${LETTERS[k]} · ${s.label}</td>
            <td style="white-space:normal">${ch.length ? ch.map((key) => { const l = model.levers.find((x) => x.id === key); const v = ov[key]; const lbl = l?.options ? (l.options.find((o) => (o.value ?? o) === v)?.label ?? v) : typeof v === "boolean" ? (v ? "oui" : "non") : v; return html`<span class="tag">${l?.label} : ${String(lbl)}</span> `; }) : html`<span class="faint">aucun</span>`}</td>
            ${model.indicators.map((ind) => { const v = s.summary?.[ind.id]; const ref = d.scenarios[0].summary?.[ind.id]; const delta = k && v != null && ref ? ((v - ref) / Math.abs(ref)) * 100 : null;
              return html`<td class="n">${fmtNum(v)} ${ind.unit}${delta != null && html`<div class="faint mono" style="font-size:var(--text-xs)">${deltaLabel(v, ref, ind.unit)} vs S1</div>`}</td>`; })}
          </tr>`; })}</tbody></table></div>
      `}
      <div class="section-rule"><h2>Hypothèses du modèle</h2></div>
      <${Markdown} src=${model.assumptions_md} className="prose prose--sans" />
    </div>
  </div>`;
}

export function Lab() {
  const st = useAsync(() => api.labModels(), []);
  const [mid, setMid] = useState(null);
  return html`<div class="page page--wide">
    <${PageHeader} crumbs=${[{ label: "Accueil", href: "#/" }, { label: "Laboratoire" }]} eyebrow="Laboratoire de simulation" title="Que se passerait-il si… ?"
      why="Changez un levier, prédisez son effet, puis comparez jusqu'à quatre scénarios à conditions identiques : effets immédiats, différés et indirects." />
    <${Async} state=${st}>${(models) => {
      if (!models.length) return html`<${Empty} title="Aucun modèle disponible" body="Le laboratoire n'expose encore aucun modèle." />`;
      const open = models.filter((m) => m.available !== false);
      const model = open.find((m) => m.id === mid) || open[0];
      const locked = models.filter((m) => m.available === false);
      if (!model) return html`<${Empty} title="Aucun modèle ouvert" body=${locked.map((m) => `${m.label} : ${m.locked_reason || "verrouillé"}`).join(" · ")} />`;
      return html`
        ${open.length > 1 && html`<label class="field" style="max-width:420px;margin-bottom:16px"><span>Modèle</span><select class="select" value=${model.id} onChange=${(e) => setMid(e.currentTarget.value)}>${open.map((m) => html`<option value=${m.id}>${m.label}</option>`)}</select></label>`}
        ${locked.length > 0 && html`<p class="faint" style="font-size:var(--text-sm)">${locked.map((m) => html`<span class="tag">verrouillé</span> ${m.label} — ${(m.locked_reason || "se débloque en progressant").replace(/\.+$/, "")}. `)}</p>`}
        <p class="lab__desc"><b>${model.label}.</b> ${model.description}</p>
        <${LabModel} model=${model} key=${model.id} />`;
    }}<//>
  </div>`;
}
