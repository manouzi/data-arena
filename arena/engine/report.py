"""Rapport portfolio HTML autonome (aucune ressource externe, styles intégrés).

Avant soumission : uniquement le travail du joueur (hypothèses, requêtes enregistrées, activité) — aucune donnée scellée.
Après soumission : livrable de la dernière tentative + évaluation (scores auto/self séparés, preuves de compétences).
"""
from __future__ import annotations

import html

from .markdown import to_html
from .progress import SKILL_LABELS

CSS = """
:root{--fg:#1d2327;--muted:#5b6770;--line:#d9dee2;--bg:#fbfaf7;--accent:#1f5f8b;--ok:#2f6b3a;--ko:#8a3b2e}
@media (prefers-color-scheme:dark){:root{--fg:#e7e9ea;--muted:#a3adb5;--line:#3a4248;--bg:#15191c;--accent:#7fb6dc;--ok:#8fc79a;--ko:#e29a8c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:860px;margin:0 auto;padding:40px 24px 80px}h1{font-size:1.9rem;line-height:1.2;margin:0 0 .3em}
h2{font-size:1.25rem;margin:2.2em 0 .6em;padding-bottom:.3em;border-bottom:1px solid var(--line)}h3{font-size:1.05rem;margin:1.4em 0 .4em}
.meta{color:var(--muted);font-size:.92rem}.badge{display:inline-block;padding:1px 8px;border:1px solid var(--line);border-radius:10px;font-size:.78rem;color:var(--muted)}
.badge.auto{border-color:var(--accent);color:var(--accent)}.score{font-variant-numeric:tabular-nums;font-weight:600}
table{border-collapse:collapse;width:100%;font-size:.93rem;margin:.6em 0}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
pre{background:rgba(127,127,127,.08);padding:10px 12px;border-radius:6px;overflow:auto;font-size:.85rem}code{font-family:ui-monospace,Consolas,monospace}
.found{color:var(--ok)}.missed{color:var(--ko)}ul{padding-left:1.2em}.note{color:var(--muted);font-size:.9rem}
@media print{body{background:#fff;color:#000}main{padding:0}}
"""


def e(x) -> str:
    return html.escape("" if x is None else str(x))


def pct(v) -> str:
    return "—" if v is None else f"{v * 100:.0f} %"


def render_report(run: dict, mission: dict, state: dict, submissions: list[dict], evaluations: list[dict]) -> str:
    submitted = run["status"] == "soumise" and evaluations
    parts: list[str] = []
    parts.append(f"<h1>{e(mission.get('title'))}</h1>")
    parts.append(f"<p class='meta'>Rapport de mission Data Arena · tentative {e(run['id'])} · profil {e(run['profile'])} · "
                 f"commencée le {e(run['created_at'][:10])}"
                 + (f" · soumise le {e((run.get('submitted_at') or '')[:10])}" if submitted else " · en cours") + "</p>")
    parts.append("<p class='note'>Entreprise et données entièrement fictives (simulation). Les notes « auto » sont vérifiées par la plateforme "
                 "contre la vérité de simulation ; les notes « self » sont des auto-évaluations guidées.</p>")
    act = state.get("activity", {})
    parts.append("<h2>Démarche</h2>")
    parts.append(f"<p>{act.get('queries', 0)} requêtes SQL réussies ({act.get('queries_total', 0)} au total), "
                 f"{act.get('hypotheses', 0)} hypothèses formulées, {act.get('questions', 0)} questions posées, "
                 f"{act.get('hints', 0)} indice(s) utilisé(s).</p>")
    hyps = state.get("hypotheses", [])
    if hyps:
        parts.append("<h3>Hypothèses</h3><table><tr><th>Hypothèse</th><th>Statut</th><th>Éléments</th></tr>")
        for h in hyps:
            parts.append(f"<tr><td>{to_html(h['text_md'])}</td><td>{e(h['status'])}</td><td>{to_html(h.get('evidence_md'))}</td></tr>")
        parts.append("</table>")
    saved = [q for q in state.get("queries", []) if q.get("saved")]
    if saved:
        parts.append("<h3>Requêtes enregistrées</h3>")
        for q in saved:
            parts.append(f"<p><strong>{e(q.get('name') or q['id'])}</strong> <span class='meta'>({e(q.get('row_count'))} lignes)</span></p><pre><code>{e(q['sql'])}</code></pre>")
    if not submitted:
        parts.append("<h2>Évaluation</h2><p class='note'>Mission non soumise : l'évaluation et le corrigé apparaîtront après soumission du livrable.</p>")
    else:
        d = submissions[-1]["deliverable"]
        ev = evaluations[-1]
        parts.append("<h2>Livrable</h2>")
        k = d.get("kpi") or {}
        parts.append(f"<h3>Indicateur</h3><p>Définition retenue : <strong>{e(k.get('definition_id'))}</strong> — valeur officielle recalculée "
                     f"{e(k.get('official_value_check'))}, valeur corrigée {e(k.get('corrected_value'))} ({e(k.get('month'))}).</p>{to_html(k.get('definition_md'))}")
        causes = d.get("causes") or []
        if causes:
            parts.append("<h3>Causes</h3><table><tr><th>Catégorie</th><th>Périmètre</th><th>Début</th><th>Impact (pt)</th><th>Confiance</th></tr>")
            for c in causes:
                sc = ", ".join(f"{k2}={v}" for k2, v in (c.get("scope") or {}).items() if v) or "global"
                parts.append(f"<tr><td>{e(c.get('category'))}</td><td>{e(sc)}</td><td>{e(c.get('start_month'))}</td><td>{e(c.get('impact_pts'))}</td><td>{e(c.get('confidence'))}</td></tr>")
            parts.append("</table>")
        dec = d.get("decisions") or {}
        opts = {o["id"]: o["label"] for o in mission.get("decision_options", [])}
        parts.append("<h3>Décisions</h3><ul>" + "".join(f"<li>{e(s)} — {e(opts.get(s, ''))}</li>" for s in dec.get("selected", []))
                     + f"</ul>{to_html(dec.get('justification_md'))}")
        parts.append(f"<h3>Mémo pour la direction</h3>{to_html(d.get('memo_md'))}")
        sc = ev.get("score", {})
        parts.append(f"<h2>Évaluation (tentative {e(ev.get('attempt'))})</h2>")
        parts.append(f"<p>Score vérifié <span class='badge auto'>auto</span> <span class='score'>{e(sc.get('auto'))}</span> / 100 · "
                     f"auto-évaluation <span class='badge'>self</span> <span class='score'>{e(sc.get('self'))}</span> / 100</p>")
        parts.append("<table><tr><th>Section</th><th>Nature</th><th>Score</th><th>Points clés</th></tr>")
        for s in ev.get("sections", []):
            items = "".join(f"<li class='found'>{e(x)}</li>" for x in s.get("found", [])) + "".join(f"<li class='missed'>{e(x)}</li>" for x in s.get("missed", []))
            parts.append(f"<tr><td>{e(s.get('label'))}</td><td><span class='badge {e(s.get('nature'))}'>{e(s.get('nature'))}</span></td>"
                         f"<td class='score'>{pct(s.get('score')) if s.get('available', True) else 'non notée'}</td><td><ul>{items}</ul></td></tr>")
        parts.append("</table>")
        if ev.get("skills"):
            parts.append("<h3>Compétences démontrées (avec preuve)</h3><table><tr><th>Compétence</th><th>Source</th><th>Score</th><th>Preuve</th></tr>")
            for sk in ev["skills"]:
                parts.append(f"<tr><td>{e(SKILL_LABELS.get(sk['skill'], sk['skill']))}</td><td><span class='badge {e(sk['source'])}'>{e(sk['source'])}</span></td>"
                             f"<td class='score'>{pct(sk['score'])}</td><td>{e(sk['evidence_md'])}</td></tr>")
            parts.append("</table>")
    body = "\n".join(parts)
    return (f"<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>Rapport — {e(mission.get('title'))}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>")
