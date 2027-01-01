"""Évaluation générique d'un livrable (CONTRACTS §7), pilotée par ``answer-key.json`` et ``truth.json``.

Ce module ne connaît aucune cause : il compare le livrable à la vérité selon les règles de la grille.
Toutes les clés de la grille sont facultatives ; des valeurs par défaut raisonnables s'appliquent
(voir ``arena/api/README.md``, section « Format de la grille »).

Sections et nature :

| section    | nature | ce qui est vérifié |
|------------|--------|--------------------|
| kpi        | auto   | valeur officielle recalculée, valeur corrigée selon la définition déclarée (plusieurs définitions acceptées) |
| causes     | auto   | appariement catégorie + périmètre + date de début + impact ; crédit partiel ; pénalités anti-« jeu de la grille » |
| rejected   | auto   | pistes écartées à juste titre, **seulement si une requête réussie est citée** ; écarter une vraie cause coûte |
| decisions  | auto   | contrefactuel (simbridge.evaluate_decisions) : gain d'OTD rapporté à une référence, respect de l'enveloppe |
| memo       | self   | auto-évaluation guidée selon la grille (le nombre de mots est un contrôle auto informatif) |
| transfer   | self   | question de transfert (où avez-vous déjà vu ce mécanisme ?) |

Les scores ``auto`` et ``self`` ne sont jamais additionnés : ils sont rapportés séparément.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable

from .truth import get_path

DEFAULT_WEIGHTS = {"kpi": 20, "causes": 35, "rejected": 10, "decisions": 20, "memo": 10, "transfer": 5, "decision_free": 5}
SCOPE_KEYS = ("warehouse", "carrier", "region", "segment", "service_level")
CONFIDENCE_FACTOR = {"haute": 1.0, "moyenne": 0.75, "faible": 0.4}
DEFAULT_SKILLS = {
    "kpi": ["kpi", "data_quality"],
    "causes": ["root_cause", "investigation"],
    "rejected": ["investigation"],
    "decisions": ["decision", "systems"],
    "memo": ["communication"],
    "transfer": ["systems"],
    "decision_free": ["decision"],
    "sql": ["sql"],
}
DEFAULT_MEMO_RUBRIC = [
    {"id": "memo_clarte", "label": "Le message principal se comprend en 30 secondes", "max": 3},
    {"id": "memo_chiffres", "label": "Les chiffres clés sont justes, sourcés et mis en perspective", "max": 3},
    {"id": "memo_recommandation", "label": "La recommandation est actionnable (qui, quoi, quand, combien)", "max": 3},
    {"id": "memo_limites", "label": "Les incertitudes et limites sont dites honnêtement", "max": 3},
]
LABELS = {"kpi": "Indicateur (KPI)", "causes": "Causes identifiées", "rejected": "Pistes écartées",
          "decisions": "Décisions (contrefactuel)", "memo": "Mémo pour la direction", "transfer": "Transfert",
          "decision_free": "Décision libre"}


# -- utilitaires ------------------------------------------------------------------------

def norm(s: Any) -> str:
    s = "" if s is None else str(s)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[\s_-]+", " ", s.strip().lower())


def pct(v: Any) -> float | None:
    """Ramène une valeur d'OTD en points de pourcentage (0,873 → 87,3)."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f * 100.0 if abs(f) <= 1.0 else f


def month_index(s: Any) -> int | None:
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{2})", str(s))
    return int(m.group(1)) * 12 + int(m.group(2)) - 1 if m else None


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def fmt(v: float | None, d: int = 1) -> str:
    return "—" if v is None else f"{v:.{d}f}".replace(".", ",")


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple, set)) else [v]


def category_aliases(mission: dict) -> dict[str, str]:
    """Libellé ou identifiant de catégorie (normalisé) → identifiant normalisé."""
    out: dict[str, str] = {}
    for c in mission.get("cause_categories", []):
        if isinstance(c, dict):
            cid = norm(c.get("id"))
            out[cid] = cid
            if c.get("label"):
                out[norm(c["label"])] = cid
        else:
            out[norm(c)] = norm(c)
    return out


def scope_match(player: dict | None, truth_scope: dict | None, required: list[str] | None,
                alternatives: list[dict] | None = None) -> tuple[float, list[str]]:
    """Score de périmètre 0–1 et remarques. Une clé requise est juste si la valeur du joueur est dans la vérité."""
    player = {k: v for k, v in (player or {}).items() if v not in (None, "", [])}
    best = (-1.0, [])
    for ts in [truth_scope or {}] + list(alternatives or []):
        ts = {k: v for k, v in ts.items() if v not in (None, "", [])}
        req = list(required) if required is not None and ts is (truth_scope or {}) else list(ts.keys())
        req = [k for k in req if k in ts]
        notes: list[str] = []
        if not req:
            # cause globale : le joueur ne doit pas la restreindre à tort
            score = 1.0 if not player else 0.7
            if player:
                notes.append("périmètre restreint alors que la cause est générale")
        else:
            ok = 0.0
            for k in req:
                tv = {norm(x) for x in _as_list(ts[k])}
                pv = {norm(x) for x in _as_list(player.get(k))}
                if pv and pv <= tv:
                    ok += 1
                elif pv & tv:
                    ok += 0.5
                    notes.append(f"{k} : en partie juste")
                elif not pv:
                    notes.append(f"{k} : non précisé")
                else:
                    notes.append(f"{k} : ne correspond pas")
            score = ok / len(req)
            extra = [k for k in player if k not in ts]
            if extra and score > 0:
                score *= 0.85
                notes.append("restriction supplémentaire non justifiée : " + ", ".join(extra))
        if score > best[0]:
            best = (score, notes)
    return max(0.0, best[0]), best[1]


def _impact_month(cause: dict, month: str | None) -> float | None:
    contrib = cause.get("contribution_pts")
    if isinstance(contrib, (int, float)):
        return float(contrib)
    if not isinstance(contrib, dict) or not contrib:
        return None
    if month and month in contrib:
        return float(contrib[month])
    return float(contrib[sorted(contrib)[-1]])


def describe_scope(scope: dict | None) -> str:
    parts = [f"{k}={'/'.join(map(str, _as_list(v)))}" for k, v in (scope or {}).items() if v not in (None, "", [])]
    return ", ".join(parts) if parts else "toute l'activité"


# -- évaluateur -------------------------------------------------------------------------

class Evaluator:
    def __init__(self, mission: dict, answer_key: dict, truth: dict | None, *,
                 profile: str, queries: list[dict], hints_used: list[dict] | None = None,
                 decision_fn: Callable[[list[str], str, str], dict] | None = None):
        self.m = mission
        self.ak = answer_key or {}
        self.truth = truth or {}
        self.profile = profile
        self.queries = {q["id"]: q for q in queries}
        self.hints_used = hints_used or []
        self.decision_fn = decision_fn
        self.cat_alias = category_aliases(mission)
        self.month = (self.ak.get("kpi") or {}).get("month") or "2026-05"
        self.warnings: list[str] = []
        if not truth:
            self.warnings.append("Vérité de simulation absente pour ce profil : les sections automatiques ne peuvent pas être notées.")

    # ---- helpers
    def _cat(self, c: Any) -> str:
        n = norm(c)
        return self.cat_alias.get(n, n)

    def _valid_queries(self, ids: Any) -> list[str]:
        return [q for q in _as_list(ids) if query_is_evidence(self.queries.get(q))]

    # ---- KPI
    def eval_kpi(self, d: dict) -> dict:
        cfg = self.ak.get("kpi") or {}
        defs = get_path(self.truth, "kpi.definitions", {}) or {}
        sec = _section("kpi")
        if not defs:
            return _unavailable(sec, "Définitions du KPI absentes de la vérité.")
        official = cfg.get("official_definition") or next((k for k in defs if norm(k) in {"official", "officielle", "officiel"}), None) or next(iter(defs))
        month = d.get("month") or self.month
        if month != self.month:
            sec["notes"].append(f"Mois déclaré {month} ; la mission porte sur {self.month} : comparaison faite sur {self.month}.")
        month = self.month
        accepted = cfg.get("accepted_definitions") or [{"id": k} for k in defs if k != official]
        tol_off = float(cfg.get("tolerance_pts", 0.3))
        tol_cor = float(cfg.get("corrected_tolerance_pts", 0.5))
        val = lambda def_id: pct(get_path(defs, f"{def_id}.monthly.{month}"))  # noqa: E731
        off_truth = val(official)
        # 1. valeur officielle recalculée (40 %)
        p_off = pct(d.get("official_value_check"))
        s_off = 0.0
        if off_truth is None:
            sec["notes"].append("Valeur officielle absente de la vérité pour ce mois.")
        elif p_off is None:
            sec["missed"].append("Recalcul de la valeur officielle non fourni.")
        elif abs(p_off - off_truth) <= tol_off:
            s_off = 1.0
            sec["found"].append(f"Valeur officielle recalculée juste ({fmt(p_off)} %).")
        elif abs(p_off - off_truth) <= 3 * tol_off:
            s_off = 0.5
            sec["found"].append(f"Valeur officielle approchée ({fmt(p_off)} % pour {fmt(off_truth)} %).")
        else:
            sec["missed"].append(f"Valeur officielle recalculée fausse ({fmt(p_off)} % ; attendu {fmt(off_truth)} %).")
        # 2. valeur corrigée selon la définition déclarée (60 %)
        p_cor = pct(d.get("corrected_value"))
        text = norm(f"{d.get('definition_id', '')} {d.get('definition_md', '')}")
        best_def, best_hits = None, 0
        for a in accepted:
            aid = norm(a.get("id"))
            hits = 3 if aid and (aid == norm(d.get("definition_id")) or aid in text) else 0
            hits += sum(1 for kw in a.get("keywords", []) if norm(kw) and norm(kw) in text)
            if hits > best_hits:
                best_def, best_hits = a, hits
        s_cor = 0.0
        if p_cor is None:
            sec["missed"].append("Valeur corrigée non fournie.")
        elif off_truth is not None and abs(p_cor - off_truth) <= tol_off:
            sec["missed"].append("La valeur « corrigée » est égale à la valeur officielle : la définition n'a pas été remise en cause.")
        else:
            candidates = [(a, val(a["id"])) for a in accepted if val(a["id"]) is not None]
            if best_def is not None and val(best_def["id"]) is not None:
                tv = val(best_def["id"])
                credit = float(best_def.get("credit", 1.0))
                if abs(p_cor - tv) <= tol_cor:
                    s_cor = credit
                    sec["found"].append(f"Valeur corrigée cohérente avec la définition déclarée « {best_def.get('label', best_def['id'])} » ({fmt(p_cor)} %).")
                elif abs(p_cor - tv) <= 3 * tol_cor:
                    s_cor = 0.5 * credit
                    sec["found"].append(f"Définition reconnue (« {best_def.get('label', best_def['id'])} ») mais calcul approximatif ({fmt(p_cor)} % pour {fmt(tv)} %).")
                else:
                    s_cor = 0.2 * credit
                    sec["missed"].append(f"Définition reconnue mais valeur éloignée ({fmt(p_cor)} % pour {fmt(tv)} %).")
            else:
                near = [(a, v) for a, v in candidates if abs(p_cor - v) <= tol_cor]
                if near:
                    a, v = near[0]
                    s_cor = 0.75 * float(a.get("credit", 1.0))
                    sec["found"].append(f"Valeur corrigée cohérente avec une définition valide (« {a.get('label', a['id'])} »), mais la définition n'est pas explicitée clairement.")
                else:
                    sec["missed"].append("Valeur corrigée non rattachable à une définition valide du KPI.")
        sec["score"] = round(0.4 * s_off + 0.6 * s_cor, 4)
        sec["details"] = {"official_part": s_off, "corrected_part": s_cor, "month": month}
        sec["explanation_md"] = ("Recalculer le chiffre officiel prouve que l'on maîtrise la définition en place ; "
                                 "le corriger prouve qu'on l'a critiquée. Plusieurs définitions corrigées sont acceptées si elles sont explicites.")
        return sec

    # ---- causes
    def _graded_causes(self) -> list[dict]:
        truth_causes = {c.get("id"): c for c in self.truth.get("causes", []) if isinstance(c, dict)}
        entries = self.ak.get("causes")
        out = []
        if entries:
            for e in entries:
                tc = truth_causes.get(e.get("truth_id"))
                if tc is None:
                    self.warnings.append(f"Grille : cause {e.get('truth_id')} absente de la vérité, ignorée.")
                    continue
                out.append((e, tc))
        else:
            out = [({"truth_id": cid}, c) for cid, c in truth_causes.items()]
        return [{"entry": e, "truth": tc} for e, tc in out]

    def _cause_credit(self, pc: dict, g: dict) -> tuple[float, dict]:
        e, tc = g["entry"], g["truth"]
        cats = {self._cat(c) for c in (e.get("categories") or [tc.get("category")])}
        if self._cat(pc.get("category")) not in cats:
            return 0.0, {}
        s_scope, notes = scope_match(pc.get("scope"), tc.get("scope"), e.get("scope_keys"), e.get("scope_alternatives"))
        if s_scope < 0.5:
            return 0.0, {"near": True, "notes": notes}
        # date
        tol_m = int(e.get("start_tolerance_months", 1))
        pm, tm = month_index(pc.get("start_month")), month_index(tc.get("start"))
        if pm is None or tm is None:
            s_date = 0.0
        else:
            diff = abs(pm - tm)
            s_date = 1.0 if diff <= tol_m else 0.5 if diff <= tol_m + 1 else 0.0
        # impact
        t_imp = _impact_month(tc, e.get("month") or self.month)
        try:
            p_imp = abs(float(pc.get("impact_pts"))) if pc.get("impact_pts") is not None else None
        except (TypeError, ValueError):
            p_imp = None
        if t_imp is None or p_imp is None:
            s_imp = 0.0
        else:
            tol = max(float(e.get("impact_tolerance_abs_pts", 1.0)), float(e.get("impact_tolerance_rel", 0.35)) * abs(t_imp))
            err = abs(p_imp - abs(t_imp))
            s_imp = 1.0 if err <= tol else 0.5 if err <= 2 * tol else 0.0
        credit = 0.5 * s_scope + 0.25 * s_date + 0.25 * s_imp
        return credit, {"scope": s_scope, "date": s_date, "impact": s_imp, "notes": notes,
                        "truth_impact": t_imp, "player_impact": p_imp}

    def eval_causes(self, d: list[dict], rejected: list | None = None) -> dict:
        sec = _section("causes")
        contradictions = 0
        graded = self._graded_causes()
        if not graded:
            return _unavailable(sec, "Aucune cause de référence dans la vérité ou la grille.")
        player = [c for c in d if isinstance(c, dict)]
        pairs = []
        for i, pc in enumerate(player):
            for j, g in enumerate(graded):
                cr, det = self._cause_credit(pc, g)
                if cr > 0:
                    pairs.append((cr, i, j, det))
        pairs.sort(key=lambda x: -x[0])
        used_p, used_t, matches = set(), set(), {}
        for cr, i, j, det in pairs:
            if i in used_p or j in used_t:
                continue
            used_p.add(i); used_t.add(j)
            matches[j] = (i, cr, det)
        total_w = sum(float(g["entry"].get("weight", 1.0)) for g in graded)
        got = 0.0
        per_cause = []
        for j, g in enumerate(graded):
            e, tc = g["entry"], g["truth"]
            w = float(e.get("weight", 1.0))
            label = e.get("label") or f"{tc.get('category')} ({describe_scope(tc.get('scope'))})"
            t_imp = _impact_month(tc, e.get("month") or self.month)
            if j in matches:
                i, cr, det = matches[j]
                ev_f = evidence_factor(player[i].get("query_ids"), self.queries, self.ak)
                cr *= ev_f
                if contradicting_rejection(player[i], rejected or [], self._cat) is not None:
                    cr *= float((self.ak.get("causes") or {}).get("contradiction_factor", CONTRADICTION_FACTOR)) \
                        if isinstance(self.ak.get("causes"), dict) else CONTRADICTION_FACTOR
                    contradictions += 1
                    sec["missed"].append(f"{label} — affirmée comme cause et écartée comme fausse piste : contradiction, crédit annulé.")
                got += w * cr
                if ev_f < 1:
                    sec["missed"].append(f"{label} — reconnue, mais " + ("avec des requêtes citées trop faibles pour prouver" if ev_f >= 0.5
                                         else "sans aucune preuve de cette tentative") + f" : crédit limité à {int(ev_f * 100)} %.")
                parts = [f"périmètre {int(det['scope'] * 100)} %", f"date {'juste' if det['date'] == 1 else 'approchée' if det['date'] else 'fausse ou absente'}",
                         f"impact {'juste' if det['impact'] == 1 else 'approché' if det['impact'] else 'hors tolérance ou absent'}"]
                sec["found"].append(f"{label} — crédit {int(cr * 100)} % ({', '.join(parts)}).")
                per_cause.append({"truth_id": tc.get("id"), "matched_player_index": i, "credit": round(cr, 4), **{k: det.get(k) for k in ("scope", "date", "impact")}})
            else:
                sec["missed"].append(f"{label} — début {tc.get('start', '?')}, impact ≈ {fmt(abs(t_imp) if t_imp is not None else None)} pt.")
                per_cause.append({"truth_id": tc.get("id"), "matched_player_index": None, "credit": 0.0})
        base = got / total_w if total_w else 0.0
        # pénalités : causes affirmées sans correspondance (anti-« jeu de la grille »)
        rate = float(self.ak.get("false_cause_penalty", 0.08))
        herrings = self.truth.get("red_herrings", []) or []
        penalty = 0.0
        for i, pc in enumerate(player):
            if i in used_p:
                continue
            f = CONFIDENCE_FACTOR.get(norm(pc.get("confidence")), 1.0)
            is_dup = any(self._cause_credit(pc, g)[0] > 0 for g in graded)
            p = rate * f * (0.5 if is_dup else 1.0)
            penalty += p
            why = "doublon d'une cause déjà appariée" if is_dup else "aucune cause réelle ne correspond"
            if not is_dup and any(self._cat(pc.get("category")) == self._cat(h.get("category")) and
                                  scope_match(pc.get("scope"), h.get("scope"), None)[0] >= 0.5 for h in herrings if isinstance(h, dict)):
                why = "c'était une fausse piste"
            sec["notes"].append(f"Cause affirmée « {pc.get('category')} » ({describe_scope(pc.get('scope'))}) : {why} — pénalité {fmt(p * 100, 0)} pts de section.")
        # plafond sur la somme des impacts déclarés
        cap = self.ak.get("impact_cap") or {}
        gap = cap.get("observed_gap_pts")
        if gap is None and cap.get("truth_path"):
            gap = get_path(self.truth, cap["truth_path"])
        if gap is None:
            gap = sum(abs(_impact_month(g["truth"], g["entry"].get("month") or self.month) or 0.0) for g in graded)
        gap = abs(float(gap))
        tol_cap = float(cap.get("tolerance_pts", 2.0))
        declared = 0.0
        for pc in player:
            try:
                declared += abs(float(pc.get("impact_pts") or 0.0))
            except (TypeError, ValueError):
                pass
        keep = impact_cap_factor(declared, gap, tol_cap, cap)
        cap_pen = base * (1 - keep)
        if keep < 1:
            sec["notes"].append(f"Somme des impacts déclarés ({fmt(declared)} pt) supérieure à l'écart observé ({fmt(gap)} pt, avec "
                                f"une marge) : seule une part de {int(round(keep * 100))} % du crédit des causes est conservée.")
        sec["score"] = round(clamp(base * keep - penalty), 4)
        if contradictions:
            sec["notes"].append(f"{contradictions} cause(s) à la fois affirmée(s) et écartée(s) : un diagnostic ne peut pas soutenir une "
                                "chose et son contraire ; leur crédit est annulé.")
        sec["details"] = {"contradictions": contradictions,
                          "base": round(base, 4), "false_cause_penalty": round(penalty, 4), "impact_cap_penalty": round(cap_pen, 4),
                          "impact_cap_applied": keep < 1,
                          "declared_impact_pts": round(declared, 3), "observed_gap_pts": round(gap, 3), "per_cause": per_cause}
        sec["explanation_md"] = ("Une cause est reconnue si sa catégorie et son périmètre correspondent à une cause réelle ; la date de début "
                                 "et l'impact chiffré apportent le reste du crédit (tolérances de la grille). Affirmer des causes sans fondement "
                                 "ou gonfler les impacts au-delà de l'écart observé coûte des points : mieux vaut une liste courte et étayée.")
        return sec

    # ---- pistes écartées
    def eval_rejected(self, rejected: list[dict], causes_found: set[str]) -> dict:
        sec = _section("rejected")
        herrings_truth = {h.get("id"): h for h in self.truth.get("red_herrings", []) if isinstance(h, dict)}
        entries = self.ak.get("red_herrings")
        graded = []
        if entries:
            for e in entries:
                h = herrings_truth.get(e.get("truth_id"))
                if h is None:
                    self.warnings.append(f"Grille : fausse piste {e.get('truth_id')} absente de la vérité, ignorée.")
                    continue
                graded.append((e, h))
        else:
            graded = [({"truth_id": hid}, h) for hid, h in herrings_truth.items()]
        if not graded:
            return _unavailable(sec, "Aucune fausse piste de référence.")
        total_w = sum(float(e.get("weight", 1.0)) for e, _ in graded)
        got, used = 0.0, set()
        penalty = 0.0
        rate_true = float(self.ak.get("rejected_true_cause_penalty", 0.15))
        for r in [x for x in rejected if isinstance(x, dict)]:
            valid_q = self._valid_queries(r.get("query_ids"))
            # écarter une vraie cause ?
            true_hit = None
            for g in self._graded_causes():
                cats = {self._cat(c) for c in (g["entry"].get("categories") or [g["truth"].get("category")])}
                pscope_t = {k2: v for k2, v in (r.get("scope") or {}).items() if v not in (None, "", [])}
                if self._cat(r.get("category")) in cats and (not pscope_t or scope_match(r.get("scope"), g["truth"].get("scope"), g["entry"].get("scope_keys"))[0] >= 0.5):
                    true_hit = g
                    break
            if true_hit is not None:
                penalty += rate_true
                sec["notes"].append(f"Piste écartée « {r.get('category')} » ({describe_scope(r.get('scope'))}) : c'était une vraie cause — pénalité.")
                continue
            matched = None
            for k, (e, h) in enumerate(graded):
                if k in used:
                    continue
                cats = {self._cat(c) for c in (e.get("categories") or [h.get("category")])}
                if self._cat(r.get("category")) not in cats:
                    continue
                # périmètre : le joueur ne doit pas contredire la fausse piste (un périmètre vide est accepté)
                pscope = {k2: v for k2, v in (r.get("scope") or {}).items() if v not in (None, "", [])}
                if pscope and scope_match(pscope, h.get("scope"), e.get("scope_keys"))[0] < 0.5:
                    continue
                matched = k
                break
            if matched is None:
                sec["notes"].append(f"Piste écartée « {r.get('category')} » : ne correspond à aucune fausse piste de référence (sans effet).")
                continue
            e, h = graded[matched]
            label = e.get("label") or f"{h.get('category')} ({describe_scope(h.get('scope'))})"
            if not valid_q:
                sec["missed"].append(f"{label} — écartée à juste titre mais sans requête réussie citée à l'appui : non créditée.")
                continue
            used.add(matched)
            got += float(e.get("weight", 1.0))
            sec["found"].append(f"{label} — écartée à juste titre, appuyée par {len(valid_q)} requête(s).")
        for k, (e, h) in enumerate(graded):
            label = e.get("label") or f"{h.get('category')} ({describe_scope(h.get('scope'))})"
            if k not in used and not any(m.startswith(label) for m in sec["missed"]):
                sec["missed"].append(f"{label} — fausse piste non écartée explicitement.")
        raw = got / total_w - penalty if total_w else -penalty
        sec["score"] = round(clamp(raw), 4)
        sec["details"] = {"credited": len(used), "total": len(graded), "penalty": round(penalty, 4),
                          "true_cause_residual": round(max(0.0, -raw), 4)}
        sec["explanation_md"] = ("Écarter une piste est un résultat d'enquête à part entière, à condition de le prouver : "
                                 "une piste écartée n'est créditée que si au moins une requête réussie du journal est citée.")
        return sec

    # ---- décisions
    def eval_decisions(self, d: dict) -> dict:
        sec = _section("decisions")
        cfg = self.ak.get("decisions") or {}
        selected = [s for s in _as_list(d.get("selected")) if isinstance(s, str)]
        known = {o["id"] for o in self.m.get("decision_options", [])}
        unknown = [s for s in selected if s not in known]
        if unknown:
            sec["notes"].append("Décisions inconnues ignorées : " + ", ".join(unknown))
            selected = [s for s in selected if s in known]
        window = cfg.get("window") or {"start": "2026-06-01", "end": "2026-08-31"}
        budget = cfg.get("budget_eur_month", self.m.get("budget_envelope_eur_month"))
        notes_by_id = cfg.get("notes") or {}
        for s in selected:
            if notes_by_id.get(s):
                sec["notes"].append(f"{s} : {notes_by_id[s]}")
        if not selected:
            sec["score"] = 0.0
            sec["missed"].append("Aucune décision retenue : équivaut à « ne rien faire ».")
            return sec
        if self.decision_fn is None:
            return self._static_decisions(sec, cfg, selected, "moteur de simulation non branché")
        try:
            res = self.decision_fn(selected, window["start"], window["end"])
        except Exception as e:  # SimUnavailable ou erreur du moteur
            return self._static_decisions(sec, cfg, selected, f"{type(e).__name__}: {e}")
        m = _decision_metrics(res)
        if m.get("otd_gain_pts") is None:
            return self._static_decisions(sec, cfg, selected, "résultat de simulation sans métrique d'OTD")
        ref = cfg.get("reference_gain_pts")
        if ref is None and cfg.get("reference_selection"):
            try:
                ref = _decision_metrics(self.decision_fn(list(cfg["reference_selection"]), window["start"], window["end"])).get("otd_gain_pts")
            except Exception:
                ref = None
        if ref is None or ref <= 0:
            ref = float(cfg.get("default_reference_gain_pts", 3.0))
            sec["notes"].append(f"Référence de gain non fournie par la grille : {fmt(ref)} pt par défaut.")
        gain = m["otd_gain_pts"]
        s_gain = clamp(gain / ref) if gain > 0 else 0.0
        factor = 1.0
        extra = m.get("extra_cost_eur_month")
        if budget and extra is not None and extra > budget:
            factor = clamp(1 - (extra - budget) / budget)
            sec["missed"].append(f"Surcoût ≈ {extra:,.0f} €/mois au-delà de l'enveloppe ({budget:,.0f} €/mois).".replace(",", " "))
        elif extra is not None:
            sec["found"].append(f"Surcoût ≈ {extra:,.0f} €/mois, dans l'enveloppe.".replace(",", " "))
        (sec["found"] if gain > 0 else sec["missed"]).append(
            f"OTD simulé {window['start'][:7]}→{window['end'][:7]} : {'+' if gain >= 0 else ''}{fmt(gain)} pt par rapport à « ne rien faire » (référence : {fmt(ref)} pt).")
        for k, lab in (("penalties_delta", "pénalités"), ("overtime_delta", "heures supplémentaires")):
            if m.get(k) is not None and m[k] > 0:
                sec["notes"].append(f"Effet indirect : {lab} en hausse ({fmt(m[k], 0)}).")
        sec["score"] = round(s_gain * factor, 4)
        sec["details"] = {"selected": selected, "window": window, "metrics": m, "reference_gain_pts": ref, "budget_eur_month": budget}
        sec["explanation_md"] = ("Vos décisions ont été rejouées dans le moteur de simulation sur les mois suivants, avec les mêmes tirages "
                                 "aléatoires que le scénario « ne rien faire » : seule la différence due à vos décisions est mesurée (contrefactuel).")
        return sec

    def _static_decisions(self, sec: dict, cfg: dict, selected: list[str], reason: str) -> dict:
        static = cfg.get("static_scores")
        if isinstance(static, dict) and static:
            sec["score"] = round(clamp(sum(float(static.get(s, 0.0)) for s in selected)), 4)
            sec["notes"].append(f"Simulation contrefactuelle indisponible ({reason}) : barème statique de la grille appliqué.")
            sec["details"] = {"selected": selected, "method": "static"}
            return sec
        return _unavailable(sec, f"Simulation contrefactuelle indisponible ({reason}) : section non notée.")

    # ---- auto-évaluations
    def _self_section(self, key: str, rubric: list[dict], sa: dict, text: str | None, skill_default: str) -> dict:
        sec = _section(key, nature="self")
        if not text or not str(text).strip():
            sec["missed"].append("Non rédigé.")
            sec["score"] = 0.0
            return sec
        total, got, answered = 0.0, 0.0, 0
        for c in rubric:
            mx = float(c.get("max", 3))
            total += mx
            v = sa.get(c["id"])
            if v is None:
                continue
            try:
                v = clamp(float(v), 0.0, mx)
            except (TypeError, ValueError):
                continue
            answered += 1
            got += v
            sec["found" if v >= mx * 0.67 else "missed"].append(f"{c.get('label', c['id'])} : {fmt(v, 0)}/{fmt(mx, 0)} (auto-évaluation)")
        if answered == 0:
            sec["score"] = None
            sec["available"] = False
            sec["notes"].append("Auto-évaluation non renseignée : aucune note attribuée.")
            return sec
        sec["score"] = round(got / total, 4) if total else None
        sec["details"] = {"rubric": rubric, "answered": answered}
        return sec

    def eval_memo(self, d: dict) -> dict:
        rubric = self.ak.get("memo_rubric") or DEFAULT_MEMO_RUBRIC
        sec = self._self_section("memo", rubric, d.get("self_assessment") or {}, d.get("memo_md"), "communication")
        words = len(re.findall(r"\w+", d.get("memo_md") or ""))
        limit = int(self.ak.get("memo_max_words", 300))
        sec["notes"].append(f"Contrôle automatique : {words} mots (limite {limit})." + (" Trop long pour une direction pressée." if words > limit else ""))
        sec["explanation_md"] = "La qualité d'un mémo relève du jugement : vous l'évaluez vous-même avec la grille, la plateforme ne prétend pas la mesurer."
        return sec

    def eval_transfer(self, d: dict) -> dict | None:
        t = self.ak.get("transfer")
        if not isinstance(t, dict):
            return None
        rubric = t.get("criteria") or [{"id": "transfert", "label": "Mécanisme reconnu et décrit dans un contexte réel", "max": 3}]
        sec = self._self_section("transfer", rubric, d.get("self_assessment") or {}, d.get("transfer_md"), t.get("skill", "systems"))
        sec["explanation_md"] = "Question de transfert : relier le mécanisme de la mission à une situation réelle connue. Auto-évaluée."
        return sec

    # ---- SQL (preuve tirée du journal d'investigation)
    def sql_evidence(self, d: dict, causes_score: float | None) -> dict | None:
        claims = [c for c in _as_list(d.get("causes")) if isinstance(c, dict)] + [r for r in _as_list(d.get("rejected")) if isinstance(r, dict)]
        cited = [c for c in claims if _as_list(c.get("query_ids"))]
        if not cited:
            return None
        supported = [c for c in cited if self._valid_queries(c.get("query_ids"))]
        if not supported:
            return None
        share = len(supported) / len(claims)
        score = clamp(share * (0.5 + 0.5 * (causes_score or 0.0)))
        return {"score": round(score, 4),
                "evidence_md": f"{len(supported)} affirmation(s) sur {len(claims)} appuyée(s) par des requêtes réussies du journal ; "
                               f"pondéré par la justesse des causes."}

    # ---- assemblage
    def evaluate(self, d: dict, public: bool = True) -> dict:
        """``public=False`` garde les paramètres internes (tests, outils d'auteur) ; l'API sert toujours la forme publique."""
        d = d or {}
        weights = {**DEFAULT_WEIGHTS, **(self.ak.get("weights") or {})}
        sections: list[dict] = []
        kpi = self.eval_kpi(d.get("kpi") or {}) if self.truth else _unavailable(_section("kpi"), "Vérité absente.")
        causes = self.eval_causes(_as_list(d.get("causes")), _as_list(d.get("rejected"))) if self.truth else _unavailable(_section("causes"), "Vérité absente.")
        found_ids = {c["truth_id"] for c in (causes.get("details") or {}).get("per_cause", []) if c.get("credit")}
        rejected = self.eval_rejected(_as_list(d.get("rejected")), found_ids) if self.truth else _unavailable(_section("rejected"), "Vérité absente.")
        spill_rejection_penalty(rejected, causes, float(weights.get("rejected", 0)), float(weights.get("causes", 0)))
        decisions = self.eval_decisions(d.get("decisions") or {})
        apply_diagnosis(decisions, causes.get("score") if causes.get("available", True) else None,
                        float(((self.ak.get("decisions") or {}).get("diagnosis_floor", DIAGNOSIS_FLOOR))))
        memo = self.eval_memo(d)
        transfer = self.eval_transfer(d)
        free = None
        if (d.get("decisions") or {}).get("free_text_md"):
            rubric = ((self.ak.get("decisions") or {}).get("free_text") or {}).get("criteria") or \
                [{"id": "decision_libre", "label": "La décision libre est chiffrée, faisable et reliée à une cause", "max": 3}]
            free = self._self_section("decision_free", rubric, d.get("self_assessment") or {}, d["decisions"]["free_text_md"], "decision")
            free["label"] = "Décision libre"
        sections = [kpi, causes, rejected, decisions, memo] + [x for x in (free, transfer) if x]
        for s in sections:
            s["weight"] = float(weights.get(s["id"], 0))
        # pénalité facultative liée aux indices (grille : hint_penalty {palier: points de section causes})
        hp = self.ak.get("hint_penalty") or {}
        if hp and causes.get("score") is not None:
            pen = sum(float(hp.get(str(h.get("tier", 1)), 0.0)) for h in self.hints_used)
            if pen:
                causes["score"] = round(clamp(causes["score"] - pen), 4)
                causes["notes"].append(f"Indices utilisés : −{fmt(pen * 100, 0)} pts de section (barème de la grille).")
        score = {}
        for nature in ("auto", "self"):
            ss = [s for s in sections if s["nature"] == nature and s.get("available", True) and s.get("score") is not None and s["weight"] > 0]
            tw = sum(s["weight"] for s in ss)
            score[nature] = round(100 * sum(s["score"] * s["weight"] for s in ss) / tw, 1) if tw else None
            score[f"{nature}_weight"] = tw
        skills = self.skill_evidence(sections, d, causes.get("score"))
        res = {"sections": sections, "score": score, "skills": skills,
               "hints_used": [{"id": h.get("hint_id", h.get("id")), "tier": h.get("tier")} for h in self.hints_used],
               "warnings": self.warnings}
        if not public:
            for s in sections:
                s.pop("skill_items", None)
            return res
        return public_result(res)

    def skill_evidence(self, sections: list[dict], d: dict, causes_score: float | None) -> list[dict]:
        mapping = {**DEFAULT_SKILLS, **(self.ak.get("skills") or {})}
        acc: dict[tuple[str, str], list[tuple[float, str]]] = {}
        for s in sections:
            if not s.get("available", True) or s.get("score") is None:
                continue
            skills = list(mapping.get(s["id"], []))
            if s["id"] == "transfer" and isinstance(self.ak.get("transfer"), dict) and self.ak["transfer"].get("skill"):
                skills = [self.ak["transfer"]["skill"]]
            for sk in skills:
                score = s["score"]
                if s["id"] == "kpi" and sk == "data_quality":
                    score = (s.get("details") or {}).get("corrected_part", score)
                acc.setdefault((sk, s["nature"]), []).append((float(score), f"{LABELS.get(s['id'], s['id'])} : {int(round(score * 100))} %"))
            # critères de grille rattachés à une compétence particulière
            for c in (s.get("details") or {}).get("rubric", []) or []:
                if c.get("skill") and c.get("skill") not in skills:
                    v = (d.get("self_assessment") or {}).get(c["id"])
                    if v is not None:
                        try:
                            sc = clamp(float(v) / float(c.get("max", 3)))
                        except (TypeError, ValueError, ZeroDivisionError):
                            continue
                        acc.setdefault((c["skill"], "self"), []).append((sc, f"{c.get('label', c['id'])} : {int(sc * 100)} %"))
        sql = self.sql_evidence(d, causes_score)
        if sql:
            acc.setdefault(("sql", "auto"), []).append((sql["score"], sql["evidence_md"]))
        out = []
        for (sk, src), items in sorted(acc.items()):
            out.append({"skill": sk, "source": src, "score": round(sum(x for x, _ in items) / len(items), 4),
                        "evidence_md": " ; ".join(t for _, t in items)})
        return out


# ---- règles communes aux deux formats de grille ----------------------------------------------------

def query_is_evidence(q: dict | None) -> bool:
    """Une requête citée n'appuie une affirmation que si elle a réussi, lit une table métier (erp, wms, tms, hr, bi)
    et renvoie plus d'une ligne ou agrège. ``SELECT 1``, une description de table ou un plan ne valent rien."""
    from .sqlbox import is_evidence
    return bool(q) and is_evidence(q)


def impact_cap_factor(declared: float, gap: float, tol: float, cap: dict) -> float:
    """Part du crédit des causes conservée quand la somme des impacts déclarés dépasse l'écart observé + tolérance.

    Proportionnelle : ``(écart + tolérance) / somme déclarée`` (impacts ×10 ⇒ environ un dixième du crédit conservé),
    jamais en dessous de ``min_kept`` (grille ; 0,1 par défaut : au plus 90 % du crédit annulé)."""
    limit = gap + tol
    if declared <= limit or declared <= 0:
        return 1.0
    return max(float(cap.get("min_kept", 0.1)), limit / declared)


DIAGNOSIS_FLOOR = 0.3
UNSUPPORTED_CAUSE_FACTOR = 0.5   # preuve citée, de la tentative, mais faible (SELECT 1, table hors métier, description)
NO_EVIDENCE_FACTOR = 0.2         # aucune preuve : rien de cité, identifiant inexistant ou d'une autre tentative
CONTRADICTION_FACTOR = 0.0       # cause affirmée et écartée à la fois


def evidence_factor(ids: Any, queries: dict, ak: dict | None = None) -> float:
    """Part du crédit gardée par une cause reconnue selon ses preuves (décision du Team Lead, livraison 2) :
    1 avec au moins une requête probante (``query_is_evidence``) ; au plus 50 % si les requêtes citées existent dans la
    tentative mais sont faibles ; au plus 20 % sans aucune preuve (avoir vu juste sans pouvoir le montrer vaut peu).
    Réglables : ``causes.unsupported_evidence_factor`` et ``causes.no_evidence_factor``."""
    ids = [q for q in _as_list(ids) if isinstance(q, str)]
    if any(query_is_evidence(queries.get(q)) for q in ids):
        return 1.0
    c = (ak or {}).get("causes") if isinstance((ak or {}).get("causes"), dict) else {}
    if any(q in queries for q in ids):
        return float((c or {}).get("unsupported_evidence_factor", UNSUPPORTED_CAUSE_FACTOR))
    return float((c or {}).get("no_evidence_factor", NO_EVIDENCE_FACTOR))


def _scopes_compatible(a: dict | None, b: dict | None) -> bool:
    a = {k: norm(v) for k, v in (a or {}).items() if v not in (None, "", [])}
    b = {k: norm(v) for k, v in (b or {}).items() if v not in (None, "", [])}
    return all(a[k] == b[k] for k in set(a) & set(b))


def contradicting_rejection(pc: dict, rejected: list, cat) -> dict | None:
    """Piste écartée qui contredit une cause affirmée : même catégorie (alias compris) et périmètres compatibles
    (aucun champ commun en désaccord ; un périmètre vide écarte toute la catégorie)."""
    for r in rejected or []:
        if isinstance(r, dict) and cat(r.get("category")) == cat(pc.get("category")) and _scopes_compatible(r.get("scope"), pc.get("scope")):
            return r
    return None


def foreign_query_ids(d: dict, queries: dict) -> list[str]:
    """Identifiants cités dans les causes et pistes écartées qui n'appartiennent pas au journal de la tentative."""
    out: list[str] = []
    for item in _as_list(d.get("causes")) + _as_list(d.get("rejected")):
        if isinstance(item, dict):
            for q in _as_list(item.get("query_ids")):
                if isinstance(q, str) and q not in queries and q not in out:
                    out.append(q)
    return out


def spill_rejection_penalty(rejected: dict, causes: dict, w_rejected: float, w_causes: float) -> None:
    """Écarter une vraie cause coûte autant qu'écarter à juste titre rapporte. La part de pénalité que la section « pistes
    écartées » ne peut plus absorber (score déjà nul) est reportée sur la section des causes, à poids égal dans le total."""
    res = float((rejected.get("details") or {}).get("true_cause_residual") or 0.0)
    if res <= 0 or causes.get("score") is None or not w_causes:
        return
    cut = res * w_rejected / w_causes
    causes["score"] = round(clamp(causes["score"] - cut), 4)
    causes["notes"].append(f"Une vraie cause a été écartée comme fausse piste : −{fmt(cut * 100, 0)} pts de section (report de la "
                           "pénalité des pistes écartées).")


def apply_diagnosis(sec: dict, causes_score: float | None, floor: float = DIAGNOSIS_FLOOR) -> None:
    if sec.get("score") is None or not sec.get("available", True):
        return
    f = diagnosis_factor(causes_score, floor)
    sec.setdefault("details", {})["diagnosis_factor"] = round(f, 4)
    if f < 1:
        sec["score"] = round(sec["score"] * f, 4)
        sec["notes"].append(f"Crédit des décisions modulé par la qualité du diagnostic (×{fmt(f, 2)}) : une bonne décision "
                            "sans diagnostic solide est un pari, pas une démonstration.")


def diagnosis_factor(causes_score: float | None, floor: float = DIAGNOSIS_FLOOR) -> float:
    """Le crédit des décisions est modulé par la qualité du diagnostic : ``max(plancher ; score causes)``.

    Une bonne décision sans diagnostic est un pari : le résultat simulé peut être bon, mais il n'est pas
    la preuve d'une compréhension du problème. Le plancher (0,3) garde une part du mérite de la décision."""
    if causes_score is None:
        return 1.0
    return max(float(floor), clamp(float(causes_score)))


# Ce que l'évaluation expose : les résultats, jamais les paramètres internes de notation (poids, seuils, tolérances,
# identifiants de la grille, combinaisons de référence). Le détail complet reste dans la grille scellée.
PUBLIC_DETAILS = {
    "kpi": {"player_definition", "month"},
    "causes": {"declared_impact_pts", "observed_gap_pts", "impact_cap_applied", "contradictions"},
    "rejected": {"credited"},
    "decisions": {"selected", "window", "metrics", "bands", "budget_eur_month", "over_budget", "side_effects",
                  "diagnosis_factor", "method"},
    "memo": {"answered"}, "transfer": {"answered"}, "decision_free": {"answered"},
}
PUBLIC_EXPLANATIONS = {
    "causes": "Une cause est reconnue si sa nature et son périmètre correspondent à ce que montrent les données ; la date de début et "
              "l'impact chiffré complètent le crédit. Affirmer des causes sans fondement, ou déclarer des impacts dont la somme dépasse "
              "l'écart observé, fait perdre des points : mieux vaut une liste courte et étayée.",
    "rejected": "Écarter une piste est un résultat d'enquête à part entière, à condition de le prouver : une raison argumentée et une "
                "requête réussie qui lit les données métier.",
    "decisions": "Vos décisions sont rejouées dans la simulation, avec les mêmes tirages aléatoires que « ne rien faire » : seule la "
                 "différence due à vos décisions est mesurée. Le crédit est modulé par la qualité du diagnostic : une bonne décision "
                 "sans diagnostic est un pari.",
}


def self_assessment_criteria(ak: dict) -> list[dict]:
    """Critères d'auto-évaluation tels que l'interface doit les présenter : ``[{id, label, max, section}]``.

    Ce sont les identifiants attendus dans ``self_assessment`` (livrable et brouillon). Rien d'autre de la grille."""
    ak = ak or {}
    out: list[dict] = []
    memo = ak.get("memo") if isinstance(ak.get("memo"), dict) else None
    if memo and memo.get("criteria"):
        scale = memo.get("scale") or {}
        mx = max((int(k) for k in scale if str(k).isdigit()), default=3)
        out += [{"id": c["id"], "label": c.get("label", c["id"]), "max": c.get("max", mx), "section": "memo"} for c in memo["criteria"]]
    else:
        out += [dict(c, section="memo") for c in (ak.get("memo_rubric") or DEFAULT_MEMO_RUBRIC)]
    free = ((ak.get("decisions") or {}).get("free_text") or {}) if isinstance(ak.get("decisions"), dict) else {}
    for c in free.get("criteria") or [{"id": "decision_libre", "label": "La décision libre est chiffrée, faisable et reliée à une cause", "max": 3}]:
        out.append({"id": c["id"], "label": c.get("label", c["id"]), "max": c.get("max", 3), "section": "decision_free"})
    t = ak.get("transfer")
    if isinstance(t, dict):
        for c in t.get("criteria") or [{"id": "transfert", "label": "Mécanisme reconnu et décrit dans un contexte réel", "max": 3}]:
            out.append({"id": c["id"], "label": c.get("label", c["id"]), "max": c.get("max", 3), "section": "transfer"})
    return [{k: c.get(k) for k in ("id", "label", "max", "section")} for c in out]


_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def fill_template(text: str | None, values: dict, default: str = "—") -> str:
    """Remplace les ``{clé}`` d'un message de la grille ; une clé inconnue devient ``default`` (jamais d'accolade affichée)."""
    if not text:
        return ""
    def sub(m: re.Match) -> str:
        v = values.get(m.group(1))
        if v is None:
            return default
        return fmt(v) if isinstance(v, float) else str(v)
    return _PLACEHOLDER.sub(sub, str(text))


def unfilled(text: str | None, values: dict) -> list[str]:
    """Clés d'un message que ``values`` ne fournit pas (pour les tests de gabarits)."""
    return [k for k in _PLACEHOLDER.findall(str(text or "")) if values.get(k) is None]


def public_result(result: dict) -> dict:
    """Retire de l'évaluation les paramètres internes de notation (à appeler après le calcul des compétences)."""
    for s in result.get("sections", []):
        allowed = PUBLIC_DETAILS.get(s.get("id"), set())
        s["details"] = {k: v for k, v in (s.get("details") or {}).items() if k in allowed}
        if s.get("id") in PUBLIC_EXPLANATIONS:
            s["explanation_md"] = PUBLIC_EXPLANATIONS[s["id"]]
        s.pop("skill_items", None)
    return result


def _section(key: str, nature: str = "auto") -> dict:
    return {"id": key, "label": LABELS.get(key, key), "nature": nature, "available": True, "score": None, "weight": 0.0,
            "found": [], "missed": [], "notes": [], "explanation_md": "", "details": {}}


def _unavailable(sec: dict, reason: str) -> dict:
    sec["available"] = False
    sec["score"] = None
    sec["notes"].append(reason)
    return sec


def _decision_metrics(res: dict) -> dict:
    """Normalise le résultat de ``evaluate_decisions`` en quelques métriques comparables."""
    if not isinstance(res, dict):
        return {}
    base = res.get("baseline") or {}
    scen = res.get("scenario") or res.get("with_decisions") or {}

    def first(dct: dict, *keys):
        for k in keys:
            v = dct.get(k)
            if isinstance(v, dict):  # distribution sur plusieurs graines : médiane
                v = next((v[x] for x in ("median", "p50", "value", "mean") if isinstance(v.get(x), (int, float))), None)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return float(v)
        return None

    out: dict[str, float | None] = {}
    if isinstance(res.get("otd_gain_pts"), (int, float)):
        out["otd_gain_pts"] = float(res["otd_gain_pts"])
    else:
        b, s = pct(first(base, "otd", "otd_true")), pct(first(scen, "otd", "otd_true"))
        out["otd_gain_pts"] = (s - b) if b is not None and s is not None else None
    if isinstance(res.get("extra_cost_eur_month"), (int, float)):
        out["extra_cost_eur_month"] = float(res["extra_cost_eur_month"])
    else:
        b, s = first(base, "cost_eur_month", "cost_total"), first(scen, "cost_eur_month", "cost_total")
        out["extra_cost_eur_month"] = (s - b) if b is not None and s is not None else None
    for k, keys in (("penalties_delta", ("penalties",)), ("overtime_delta", ("overtime_hours",))):
        b, s = first(base, *keys), first(scen, *keys)
        out[k] = (s - b) if b is not None and s is not None else None
    out["baseline"] = base  # type: ignore[assignment]
    out["scenario"] = scen  # type: ignore[assignment]
    bands = {}
    for k in set(base) | set(scen):
        b, s_ = base.get(k), scen.get(k)
        if isinstance(b, dict) or isinstance(s_, dict):
            bands[k] = {"baseline": b, "scenario": s_}
    out["bands"] = bands or res.get("bands")  # type: ignore[assignment]
    if res.get("seeds") is not None:
        out["seeds"] = res.get("seeds")  # type: ignore[assignment]
    return out
