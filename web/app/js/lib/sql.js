// Coloration syntaxique SQL légère (maison) et petit éditeur : une <textarea> transparente posée sur un <pre> coloré.
// Pas de dépendance : le texte saisi reste une vraie zone de texte (accessibilité, copier-coller, correcteur désactivé).
import { html } from "./h.js";
import { useRef, useEffect } from "preact/hooks";

const KW = new Set(("select from where group by order having limit offset join left right inner outer full cross on as and or not in is null " +
  "case when then else end with distinct union all except intersect between like ilike asc desc over partition window qualify " +
  "using exists true false interval cast filter rows range preceding following current row lateral describe summarize show").split(" "));
const FN = new Set(("count sum avg min max round date_trunc date_part extract strftime coalesce nullif greatest least abs lag lead " +
  "row_number rank dense_rank percentile_cont quantile_cont median stddev variance first last any_value string_agg list " +
  "concat lower upper trim length substr replace regexp_matches datediff date_diff epoch year month day try_cast cume_dist ntile").split(" "));

const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

export function highlight(sql) {
  const re = /(--[^\n]*|\/\*[\s\S]*?\*\/)|('(?:[^']|'')*'?)|("(?:[^"]|"")*"?)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][\w]*)|([\s\S])/g;
  let out = "", m;
  while ((m = re.exec(sql))) {
    if (m[1]) out += `<span class="syn-c">${esc(m[1])}</span>`;
    else if (m[2]) out += `<span class="syn-s">${esc(m[2])}</span>`;
    else if (m[3]) out += esc(m[3]);
    else if (m[4]) out += `<span class="syn-n">${m[4]}</span>`;
    else if (m[5]) {
      const w = m[5].toLowerCase();
      if (KW.has(w)) out += `<span class="syn-k">${m[5]}</span>`;
      else if (FN.has(w) && sql[re.lastIndex] === "(") out += `<span class="syn-f">${m[5]}</span>`;
      else out += m[5];
    } else out += esc(m[6]);
  }
  return out + "\n";
}

export function SqlEditor({ value, onInput, onRun, label = "Requête SQL", minRows = 8 }) {
  const ta = useRef(null);
  const pre = useRef(null);
  const sync = () => { if (pre.current && ta.current) { pre.current.scrollTop = ta.current.scrollTop; pre.current.scrollLeft = ta.current.scrollLeft; } };
  useEffect(sync, [value]);
  // retour à la ligne automatique : les numéros sont portés par chaque ligne logique (compteur CSS), ils restent
  // donc alignés même quand une longue ligne occupe plusieurs lignes à l'écran
  const src = value.split("\n");
  const lines = Math.max(minRows, src.reduce((n, l) => n + Math.max(1, Math.ceil(l.length / 78)), 0));
  const hl = src.map((l) => `<span class="ln">${highlight(l).replace(/\n$/, "") || " "}</span>`).join("");
  const onKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); onRun?.(); return; }
    if (e.key === "Tab" && !e.shiftKey) {
      e.preventDefault();
      const el = e.currentTarget, s = el.selectionStart, en = el.selectionEnd;
      const v = el.value.slice(0, s) + "  " + el.value.slice(en);
      onInput(v);
      requestAnimationFrame(() => { el.selectionStart = el.selectionEnd = s + 2; });
    }
  };
  return html`
    <div class="sql-editor" style=${{ "--rows": lines }}>
      <div class="sql-editor__area">
        <pre ref=${pre} class="sql-editor__hl" aria-hidden="true" dangerouslySetInnerHTML=${{ __html: hl + "\n" }}></pre>
        <textarea ref=${ta} class="sql-editor__input" aria-label=${label} spellcheck="false" autocapitalize="off" autocomplete="off"
          value=${value} onInput=${(e) => onInput(e.currentTarget.value)} onScroll=${sync} onKeyDown=${onKeyDown}></textarea>
      </div>
    </div>`;
}
