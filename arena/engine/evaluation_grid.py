"""Évaluation pilotée par une **grille structurée** (format de ``answer-key.json`` rédigé par l'Agent 2).

Détection : la grille contient ``blocks`` ou ``causes.list``. Sinon ``evaluation.Evaluator`` (format simple) s'applique.
Ce module reste générique : aucune cause, catégorie ou décision n'y est nommée ; tout vient de la grille et de la vérité.

Règles appliquées (résumé ; détail dans ``arena/api/README.md``) :
- KPI : items pondérés (valeur contrôlée contre un ``truth_path``, valeur corrigée comparée à la définition acceptée la plus
  proche, définition explicite par dimensions de mots-clés).
- Causes : ``match = crédit catégorie × crédit périmètre`` (jokers de périmètre, ``scope_extra_allowed``), seuil 0,3,
  appariement glouton, crédit ``poids × match × (0,6 + 0,2 date + 0,2 impact)`` × pénalité d'indice de niveau 3,
  compléments (``bonus_insights``), pénalités anti-« jeu de la grille » (fausse piste affirmée, cause non étayée,
  somme des impacts au-delà de l'écart observé).
- Pistes écartées : catégorie + périmètre d'une fausse piste, raison assez longue **et** requête réussie citée.
- Décisions : composantes pondérées (gain d'OTD contrefactuel rapporté à la meilleure combinaison de référence sous budget,
  efficience, présence de décisions exigées, couverture causale), plafond hors budget.
- Mémo, décision libre, transfert : ``self``.
"""
from __future__ import annotations

import re
from typing import Any, Callable

from .evaluation import (CONTRADICTION_FACTOR, DIAGNOSIS_FLOOR, apply_diagnosis, contradicting_rejection, evidence_factor,
                         spill_rejection_penalty, fill_template, impact_cap_factor, public_result, query_is_evidence,
                         CONFIDENCE_FACTOR, DEFAULT_MEMO_RUBRIC, LABELS, _as_list, _decision_metrics, _section, _unavailable,
                         category_aliases, clamp, describe_scope, fmt, month_index, norm, pct)
from .truth import get_path

DEFAULT_BLOCKS = {"kpi": 0.2, "causes": 0.4, "rejected": 0.08, "decisions": 0.22, "memo": 0.1}
DEFAULT_DECISION_FREE_RUBRIC = [{"id": "decision_libre", "label": "La décision libre est chiffrée, faisable et reliée à une cause", "max": 3}]


def is_structured(ak: dict) -> bool:
    return isinstance(ak, dict) and ("blocks" in ak or isinstance((ak.get("causes") or {}).get("list") if isinstance(ak.get("causes"), dict) else None, list))


def words(text: Any) -> int:
    return len(str(text or "").split())


def _in(player_val: Any, grid_val: Any) -> bool:
    gv = {norm(x) for x in _as_list(grid_val)}
    pv = {norm(x) for x in _as_list(player_val)}
    return bool(pv) and pv <= gv


def located_scope_credit(player_scope: dict | None, entries: list, extra_allowed: list | None = None) -> float:
    """Comme ``scope_credit``, sans les périmètres « joker » (vides) : pour dire qu'un périmètre *localise* la baisse,
    au moins un champ exigé doit être juste (jalon de localisation)."""
    def has_required(e: Any) -> bool:
        scope = (e.get("scope", e) if isinstance(e, dict) else None) or {}
        return any(k != "credit" and v not in (None, "", []) for k, v in scope.items())
    return scope_credit(player_scope, [e for e in entries or [] if has_required(e)], extra_allowed)


def scope_credit(player_scope: dict | None, entries: list, extra_allowed: list | None = None) -> float:
    """Meilleur crédit parmi les périmètres acceptés. Un champ exigé par l'entrée doit être juste ; un champ renseigné
    par le joueur et absent de l'entrée n'est toléré que s'il figure dans ``extra_allowed``."""
    player = {k: v for k, v in (player_scope or {}).items() if v not in (None, "", [])}
    extra = set(extra_allowed or [])
    best = 0.0
    for e in entries or []:
        scope = e.get("scope", e) if isinstance(e, dict) else {}
        credit = float(e.get("credit", 1.0)) if isinstance(e, dict) and "scope" in e else 1.0
        req = {k: v for k, v in scope.items() if v not in (None, "", [])}
        if any(not _in(player.get(k), v) for k, v in req.items()):
            continue
        if any(k not in req and k not in extra for k in player):
            continue
        best = max(best, credit)
    return best


class MilestoneNotReady(Exception):
    """Le livrable n'est pas assez rempli pour que la vérification ait un sens (ne consomme pas de vérification)."""


class GridEvaluator:
    def __init__(self, mission: dict, answer_key: dict, truth: dict | None, *, profile: str, queries: list[dict],
                 hints_used: list[dict] | None = None, hints: list[dict] | None = None,
                 decision_fn: Callable[[list[str], str, str], dict] | None = None):
        self.m, self.ak, self.truth = mission, answer_key or {}, truth or {}
        self.profile = profile
        self.queries = {q["id"]: q for q in queries}
        self.hints_used = hints_used or []
        self.hints = {h.get("id"): h for h in (hints or [])}
        self.decision_fn = decision_fn
        self._dec_cache: dict[tuple, dict] = {}
        self.cat_alias = category_aliases(mission)
        self.month = (self.ak.get("_about") or {}).get("reference_month") or (self.ak.get("kpi") or {}).get("month") or "2026-05"
        self.warnings: list[str] = []
        self.player_def: str | None = None
        self.player_def_label: str | None = None
        self.matched_truth: set[str] = set()
        if not truth:
            self.warnings.append("Vérité de simulation absente pour ce profil : les sections automatiques ne peuvent pas être notées.")

    # -- utilitaires ------------------------------------------------------------------
    def _cat(self, c: Any) -> str:
        n = norm(c)
        return self.cat_alias.get(n, n)

    def _valid_queries(self, ids: Any) -> list[str]:
        return [q for q in _as_list(ids) if query_is_evidence(self.queries.get(q))]

    def _tv(self, path: str | None) -> Any:
        if not path:
            return None
        v = get_path(self.truth, path)
        if isinstance(v, dict) and self.month in v:  # chemin « …monthly » sans le mois
            v = v[self.month]
        return v

    def _cat_credit(self, player_cat: Any, cats: list) -> float:
        pc = self._cat(player_cat)
        best = 0.0
        for c in cats or []:
            cid, cr = (c.get("id"), float(c.get("credit", 1.0))) if isinstance(c, dict) else (c, 1.0)
            if self._cat(cid) == pc:
                best = max(best, cr)
        return best

    # -- KPI -----------------------------------------------------------------------------
    def _kpi_defs(self) -> tuple[str | None, list[dict]]:
        k = self.ak.get("kpi") or {}
        official, accepted = None, []
        for d in k.get("definitions", []):
            path = d.get("truth_path") or f"kpi.definitions.{d['id']}.monthly"
            if d.get("accepted_as_corrected"):
                accepted.append({"id": d["id"], "label": d.get("label", d["id"]), "path": path, "credit": float(d.get("credit", 1.0))})
            elif official is None:
                official = path
        for d in k.get("optional_definitions_if_present_in_truth", []):
            path = d.get("truth_path") or f"kpi.definitions.{d['id']}.monthly"
            if self._tv(path) is not None:
                accepted.append({"id": d["id"], "label": d.get("label", d["id"]), "path": path, "credit": float(d.get("credit", 1.0))})
        return official, accepted

    def kpi_item(self, item: dict, kpi_in: dict) -> tuple[float, str]:
        """Crédit 0–1 d'un item KPI et une phrase d'explication (sans révéler la valeur attendue avant soumission)."""
        official_path, accepted = self._kpi_defs()
        field = (item.get("player_field") or "").split(".")[-1]
        label = item.get("label") or item.get("id")
        if "dimensions" in item:
            text = norm(f"{kpi_in.get('definition_id', '')} {kpi_in.get('definition_md', '')}")
            found = [dim for dim, kws in item["dimensions"].items() if any(norm(kw).strip() and norm(kw) in text for kw in kws)]
            need = int(item.get("min_dimensions", len(item["dimensions"])))
            ok = len(found) >= need
            return (1.0 if ok else 0.0), f"définition explicite : {len(found)} dimension(s) sur {need} attendues"
        pv = pct(kpi_in.get(field))
        if "truth_path" in item:
            tv = pct(self._tv(item["truth_path"]))
            if tv is None:
                return 0.0, "valeur de référence absente de la vérité"
            if pv is None:
                return 0.0, "valeur non fournie"
            diff = abs(pv - tv)
            tol = float(item.get("tolerance_abs_pts", 0.3))
            part = item.get("partial") or {}
            if diff <= tol:
                return 1.0, f"{fmt(pv)} % : juste"
            if part and diff <= float(part.get("tolerance_abs_pts", 0)):
                return float(part.get("credit", 0.5)), f"{fmt(pv)} % : approché (attendu {fmt(tv)} %)"
            return 0.0, f"{fmt(pv)} % : faux (attendu {fmt(tv)} %)"
        # valeur corrigée : définition acceptée la plus proche
        if pv is None:
            return 0.0, "valeur corrigée non fournie"
        off = pct(self._tv(official_path))
        off_tol = next((float(i.get("tolerance_abs_pts", 0.3)) for i in (self.ak.get("kpi") or {}).get("items", []) if "truth_path" in i), 0.3)
        if off is not None and abs(pv - off) < off_tol:
            return 0.0, "valeur « corrigée » égale à la valeur officielle : aucune correction"
        cands = [(a, pct(self._tv(a["path"]))) for a in accepted]
        cands = [(a, v) for a, v in cands if v is not None]
        if not cands:
            return 0.0, "aucune définition corrigée disponible dans la vérité"
        a, v = min(cands, key=lambda x: abs(x[1] - pv))
        self.player_def = a["id"]
        self.player_def_label = a["label"]
        diff = abs(pv - v)
        tol = float(item.get("tolerance_abs_pts", 0.6))
        part = item.get("partial") or {}
        if diff <= tol:
            return a["credit"], f"{fmt(pv)} % : cohérent avec la définition « {a['label']} »"
        if part and diff <= float(part.get("tolerance_abs_pts", 0)):
            return a["credit"] * float(part.get("credit_factor", part.get("credit", 0.5))), f"{fmt(pv)} % : proche de « {a['label']} » ({fmt(v)} %)"
        return 0.0, f"{fmt(pv)} % : ne correspond à aucune définition acceptée"

    def eval_kpi(self, kpi_in: dict) -> dict:
        sec = _section("kpi")
        items = (self.ak.get("kpi") or {}).get("items") or []
        if not items or not self.truth:
            return _unavailable(sec, "Grille ou vérité du KPI absente.")
        tw, got = 0.0, 0.0
        for it in items:
            w = float(it.get("weight", 1.0))
            cr, why = self.kpi_item(it, kpi_in)
            tw += w
            got += w * cr
            (sec["found"] if cr >= 0.99 else sec["missed"] if cr == 0 else sec["found"]).append(f"{it.get('id')} — {why}.")
            fb = it.get("feedback_ok") if cr >= 0.99 else it.get("feedback_ko")
            if fb:
                sec["notes"].append(fill_template(fb, {"matched_definition": self.player_def_label and f"« {self.player_def_label} »",
                                                       "credit": f"{int(round(cr * 100))} %"}))
            for sk in it.get("skills", []):
                sec.setdefault("skill_items", []).append((sk, cr, f"KPI {it.get('id')}"))
        sec["score"] = round(got / tw, 4) if tw else None
        sec["details"] = {"player_definition": self.player_def, "month": self.month}
        sec["explanation_md"] = (self.ak.get("kpi") or {}).get("teaching_note_md", "")
        return sec

    # -- causes --------------------------------------------------------------------------
    def _entries(self) -> list[dict]:
        c = self.ak.get("causes") or {}
        return [e for e in c.get("list", []) if isinstance(e, dict)]

    def _herrings(self) -> list[dict]:
        return [h for h in (self.ak.get("rejected") or {}).get("red_herrings", []) if isinstance(h, dict)]

    def match(self, pc: dict, e: dict) -> float:
        return self._cat_credit(pc.get("category"), e.get("categories")) * scope_credit(pc.get("scope"), e.get("scopes"), e.get("scope_extra_allowed"))

    def _date_ok(self, pc: dict, e: dict) -> float:
        sm = e.get("start_month") or {}
        pm = str(pc.get("start_month") or "")[:7]
        if not pm:
            return 0.0
        expected = sm.get("expected")
        if expected is None and sm.get("truth_path"):
            tvs = self._tv(sm["truth_path"])
            expected = str(tvs)[:7] if tvs else None
        if expected is None:
            return 0.0
        if pm == str(expected)[:7] or pm in [str(x)[:7] for x in sm.get("accepted", [])]:
            return 1.0
        if pm in [str(x)[:7] for x in sm.get("partial", [])]:
            return 0.5
        if not sm.get("accepted") and not sm.get("partial"):
            a, b = month_index(pm), month_index(expected)
            if a is not None and b is not None:
                return 1.0 if abs(a - b) <= 1 else 0.5 if abs(a - b) == 2 else 0.0
        return 0.0

    def _true_impact(self, e: dict) -> float | None:
        imp = e.get("impact") or {}
        tid = e.get("truth_id")
        if self.player_def and tid:
            v = get_path(self.truth, f"causes[id={tid}].contribution_pts_by_definition.{self.player_def}.{self.month}")
            if isinstance(v, (int, float)):
                return abs(float(v))
        v = self._tv(imp.get("truth_path") or (f"causes[id={tid}].contribution_pts" if tid else None))
        return abs(float(v)) if isinstance(v, (int, float)) else None

    def _impact_ok(self, pc: dict, e: dict) -> tuple[float, float | None]:
        tv = self._true_impact(e)
        try:
            p = abs(float(pc.get("impact_pts"))) if pc.get("impact_pts") is not None else None
        except (TypeError, ValueError):
            p = None
        if tv is None or p is None:
            return 0.0, tv
        imp = e.get("impact") or {}
        tol = max(float(imp.get("tolerance_abs_pts", 1.0)), float(imp.get("tolerance_rel", 0.35)) * tv)
        err = abs(p - tv)
        return (1.0 if err <= tol else 0.5 if err <= 2 * tol else 0.0), tv

    def _hint_factor(self, e: dict) -> float:
        hp = self.ak.get("hints_penalty") or self.ak.get("hint_penalty") or {}
        p3 = float(hp.get("tier_3_on_cause", 0.0))
        if not p3:
            return 1.0
        keys = {e.get("id"), e.get("truth_id")} - {None}
        for u in self.hints_used:
            h = self.hints.get(u.get("hint_id", u.get("id")), {})
            if int(h.get("tier", u.get("tier") or 0) or 0) >= 3 and h.get("cause") in keys:
                return 1.0 - p3
        return 1.0

    def assign(self, player: list[dict], threshold: float | None = None) -> dict[int, tuple[int, float]]:
        thr = float((self.ak.get("causes") or {}).get("match_threshold", 0.3)) if threshold is None else threshold
        entries = self._entries()
        pairs = sorted(((self.match(pc, e), i, j) for i, pc in enumerate(player) for j, e in enumerate(entries)), key=lambda x: -x[0])
        used_p, out = set(), {}
        for mt, i, j in pairs:
            if mt < thr or i in used_p or j in out:
                continue
            used_p.add(i)
            out[j] = (i, mt)
        return out

    def eval_causes(self, causes_in: list, rejected: list | None = None) -> dict:
        sec = _section("causes")
        contradictions = 0
        c_factor = float((self.ak.get("causes") or {}).get("contradiction_factor", CONTRADICTION_FACTOR))
        cfg = self.ak.get("causes") or {}
        entries = self._entries()
        if not entries or not self.truth:
            return _unavailable(sec, "Grille ou vérité des causes absente.")
        player = [c for c in causes_in if isinstance(c, dict)]
        assigned = self.assign(player)
        tw = sum(float(e.get("weight", 1.0)) for e in entries)
        got = 0.0
        per = []
        for j, e in enumerate(entries):
            w = float(e.get("weight", 1.0))
            label = e.get("summary_md") or e.get("id")
            if j in assigned:
                i, mt = assigned[j]
                pc = player[i]
                d_ok = self._date_ok(pc, e)
                i_ok, tv = self._impact_ok(pc, e)
                hf = self._hint_factor(e)
                ev_f = evidence_factor(pc.get("query_ids"), self.queries, self.ak)
                contra = contradicting_rejection(pc, rejected or [], self._cat) is not None
                cr = mt * (0.6 + 0.2 * d_ok + 0.2 * i_ok) * hf * ev_f * (c_factor if contra else 1.0)
                if contra:
                    contradictions += 1
                    sec["missed"].append(f"{label} — affirmée comme cause et écartée comme fausse piste : contradiction, crédit annulé.")
                got += w * cr
                bonus = []
                ev_text = norm(f"{pc.get('evidence_md', '')} {pc.get('category', '')}")
                for b in e.get("bonus_insights", []):
                    kws = [norm(k) for k in b.get("keywords_all", [])]
                    if kws and all(k in ev_text for k in kws):
                        got += w * float(b.get("credit", 0.0))
                        bonus.append(b.get("id"))
                self.matched_truth |= {e.get("id"), e.get("truth_id")} - {None}
                sec["found"].append(f"{label} — crédit {int(round(cr * 100))} % (correspondance {int(round(mt * 100))} %, date "
                                    f"{'juste' if d_ok == 1 else 'approchée' if d_ok else 'hors fenêtre'}, impact "
                                    f"{'juste' if i_ok == 1 else 'approché' if i_ok else 'hors tolérance'}"
                                    + (", indice de niveau 3 utilisé" if hf < 1 else "")
                                    + ((", requêtes citées trop faibles pour prouver" if ev_f >= 0.5 else ", sans aucune preuve de cette tentative")
                                       + f" : crédit limité à {int(ev_f * 100)} %" if ev_f < 1 else "") + (f", compléments : {', '.join(bonus)}" if bonus else "") + ").")
                per.append({"entry": e.get("id"), "player_index": i, "match": round(mt, 4), "date": d_ok, "impact": i_ok, "credit": round(cr, 4)})
                for sk in e.get("skills", []):
                    sec.setdefault("skill_items", []).append((sk, cr, f"cause {e.get('id')}"))
            else:
                tv = self._true_impact(e)
                sec["missed"].append(f"{label} — impact ≈ {fmt(tv)} pt." if tv is not None else f"{label}.")
                per.append({"entry": e.get("id"), "player_index": None, "credit": 0.0})
                for sk in e.get("skills", []):
                    sec.setdefault("skill_items", []).append((sk, 0.0, f"cause {e.get('id')} manquée"))
        base = min(1.0, got / tw) if tw else 0.0
        # pénalités : causes affirmées sans correspondance
        used = {i for i, _ in assigned.values()}
        p_herring = float(cfg.get("declared_as_cause_penalty", 0.05))
        p_unsup = float(cfg.get("unsupported_cause_penalty", p_herring))
        max_pen = float(cfg.get("max_penalty", 0.3))
        penalty = 0.0
        for i, pc in enumerate(player):
            if i in used:
                continue
            f = CONFIDENCE_FACTOR.get(norm(pc.get("confidence")), 1.0)
            herring = next((h for h in self._herrings() if self._cat_credit(pc.get("category"), h.get("categories")) > 0
                            and scope_credit(pc.get("scope"), h.get("scopes") or [{}], None) > 0), None)
            dup = any(self.match(pc, e) >= 0.3 for e in entries)
            if herring is not None:
                p, why = p_herring * f, f"fausse piste présentée comme cause ({herring.get('label', herring.get('id'))})"
            elif dup:
                p, why = p_unsup * f * 0.5, "doublon d'une cause déjà reconnue"
            else:
                p, why = p_unsup * f, "non étayée par la vérité de la simulation"
            penalty += p
            sec["notes"].append(f"Cause déclarée « {pc.get('category')} » ({describe_scope(pc.get('scope'))}) : {why} — −{fmt(p * 100, 0)} pts de section.")
        penalty = min(penalty, max_pen)
        # plafond : somme des impacts déclarés
        cap = cfg.get("impact_cap") or self.ak.get("impact_cap") or {}
        gap = cap.get("observed_gap_pts")
        if gap is None and cap.get("truth_path"):
            gap = self._tv(cap["truth_path"])
        if gap is None:
            gap = sum(v for v in (self._true_impact(e) for e in entries) if v is not None)
        gap = abs(float(gap or 0.0))
        tol = float(cap.get("tolerance_pts", 2.0))
        declared = 0.0
        for pc in player:
            try:
                declared += abs(float(pc.get("impact_pts") or 0.0))
            except (TypeError, ValueError):
                pass
        keep = impact_cap_factor(declared, gap, tol, cap)
        cap_pen = base * (1 - keep)
        if keep < 1:
            sec["notes"].append(f"Somme des impacts déclarés ({fmt(declared)} pt) au-delà de l'écart observé ({fmt(gap)} pt, avec "
                                f"une marge) : seule une part de {int(round(keep * 100))} % du crédit des causes est conservée.")
        sec["score"] = round(clamp(base * keep - penalty), 4)
        if contradictions:
            sec["notes"].append(f"{contradictions} cause(s) à la fois affirmée(s) et écartée(s) : un diagnostic ne peut pas soutenir une "
                                "chose et son contraire ; leur crédit est annulé.")
        sec["details"] = {"contradictions": contradictions,
                          "base": round(base, 4), "penalty": round(penalty, 4), "impact_cap_penalty": round(cap_pen, 4),
                          "impact_cap_applied": keep < 1,
                          "declared_impact_pts": round(declared, 3), "observed_gap_pts": round(gap, 3), "per_cause": per}
        sec["explanation_md"] = cfg.get("matching_md", "")
        return sec

    # -- pistes écartées -------------------------------------------------------------------
    def _rejects_true_cause(self, r: dict) -> bool:
        """Écarter une vraie cause : appariement complet, ou catégorie d'une vraie cause sans périmètre (toute la catégorie
        est écartée), ou catégorie juste et périmètre compatible — sauf si la piste correspond exactement à une fausse piste."""
        if any(self.match(r, e) >= 0.5 for e in self._entries()):
            return True
        pscope = {k: v for k, v in (r.get("scope") or {}).items() if v not in (None, "", [])}
        for e in self._entries():
            if self._cat_credit(r.get("category"), e.get("categories")) <= 0:
                continue
            if not pscope:
                return True
            if scope_credit(pscope, e.get("scopes"), e.get("scope_extra_allowed")) > 0 and not any(
                    self._cat_credit(r.get("category"), h.get("categories")) > 0 and scope_credit(pscope, h.get("scopes") or [{}], None) > 0
                    for h in self._herrings()):
                return True
        return False

    def eval_rejected(self, rejected_in: list) -> dict:
        sec = _section("rejected")
        cfg = self.ak.get("rejected") or {}
        herrings = self._herrings()
        if not herrings:
            return _unavailable(sec, "Aucune fausse piste dans la grille.")
        m = re.search(r"au moins (\d+) mots", cfg.get("rule_md", ""))
        min_words = int(cfg.get("min_reason_words", m.group(1) if m else 15))
        require_query = bool(cfg.get("require_query", True))
        pen_true = float(cfg.get("rejecting_true_cause_penalty", 0.15))
        max_credit = float(cfg.get("max_credit", 1.0))
        got, penalty, used = 0.0, 0.0, set()
        for r in [x for x in rejected_in if isinstance(x, dict)]:
            if self._rejects_true_cause(r):
                penalty += pen_true
                sec["notes"].append(f"Piste écartée « {r.get('category')} » ({describe_scope(r.get('scope'))}) : c'est une vraie cause — −{fmt(pen_true * 100, 0)} pts.")
                continue
            h_idx = next((k for k, h in enumerate(herrings) if k not in used and self._cat_credit(r.get("category"), h.get("categories")) > 0
                          and scope_credit(r.get("scope"), h.get("scopes") or [{}], None) > 0), None)
            if h_idx is None:
                sec["notes"].append(f"Piste écartée « {r.get('category')} » : ne correspond à aucune fausse piste de la grille (sans effet).")
                continue
            h = herrings[h_idx]
            label = h.get("label", h.get("id"))
            if words(r.get("reason_md")) < min_words:
                sec["missed"].append(f"{label} — écartée, mais raison trop courte (moins de {min_words} mots) : non créditée.")
                continue
            if require_query and not self._valid_queries(r.get("query_ids")):
                sec["missed"].append(f"{label} — écartée, mais sans requête réussie citée à l'appui : non créditée.")
                continue
            used.add(h_idx)
            cr = float(h.get("credit_if_rejected", 0.25))
            got += cr
            sec["found"].append(f"{label} — écartée à juste titre." + (f" {h['why_md']}" if h.get("why_md") else ""))
            for sk in h.get("skills", cfg.get("skills", [])):
                sec.setdefault("skill_items", []).append((sk, 1.0, f"piste écartée {h.get('id')}"))
        for k, h in enumerate(herrings):
            if k not in used and not any(x.startswith(h.get("label", h.get("id"))) for x in sec["missed"]):
                sec["missed"].append(f"{h.get('label', h.get('id'))} — non écartée explicitement.")
        raw = (min(got / max_credit, 1.0) if max_credit else 0.0) - penalty
        score = clamp(raw)
        sec["score"] = round(score, 4)
        sec.setdefault("details", {})["true_cause_residual"] = round(max(0.0, -raw), 4)
        for sk in cfg.get("skills", []):
            sec.setdefault("skill_items", []).append((sk, score, "pistes écartées"))
        sec["details"] = {"credited": len(used), "penalty": round(penalty, 4), "min_reason_words": min_words, "require_query": require_query,
                          "true_cause_residual": round(max(0.0, -raw), 4)}
        sec["explanation_md"] = cfg.get("rule_md", "")
        return sec

    # -- décisions -------------------------------------------------------------------------
    def _simulate(self, sel: list[str], start: str, end: str) -> dict:
        key = (tuple(sorted(sel)), start, end)
        if key not in self._dec_cache:
            self._dec_cache[key] = self.decision_fn(sorted(sel), start, end)  # type: ignore[misc]
        return self._dec_cache[key]

    def static_cost(self, sel: list[str]) -> float | None:
        costs = ((self.ak.get("decisions") or {}).get("budget") or {}).get("fallback_static_costs_eur_month") or {}
        if not costs:
            return None
        return float(sum(float(costs.get(s, 0.0)) for s in sel))

    def eval_decisions(self, dec_in: dict, window: dict | None = None) -> dict:
        sec = _section("decisions")
        cfg = self.ak.get("decisions") or {}
        known = {o["id"] for o in self.m.get("decision_options", [])}
        sel = [s for s in _as_list(dec_in.get("selected")) if isinstance(s, str)]
        if [s for s in sel if s not in known]:
            sec["notes"].append("Décisions inconnues ignorées : " + ", ".join(s for s in sel if s not in known))
        sel = [s for s in sel if s in known]
        budget = cfg.get("budget") or {}
        env = float(budget.get("envelope_eur_month") or self.m.get("budget_envelope_eur_month") or 0) or None
        window = window or cfg.get("window") or {"start": "2026-06-01", "end": "2026-08-31"}
        for t in cfg.get("traps", []):
            tid = t.get("decision") or t.get("id")
            if tid in sel and t.get("feedback_if_selected"):
                sec["notes"].append(f"{t.get('label', tid)} : {t['feedback_if_selected']}")
        if not sel:
            sec["score"] = 0.0
            sec["missed"].append("Aucune décision retenue : équivaut à « ne rien faire ».")
            return sec
        if self.decision_fn is None:
            sc = self.static_cost(sel)
            if sc is not None:
                sec["notes"].append(f"Coût statique estimé : {sc:,.0f} €/mois.".replace(",", " "))
            return _unavailable(sec, "Simulation contrefactuelle indisponible : section non notée (le résultat simulé est nécessaire).")
        try:
            res = self._simulate(sel, window["start"], window["end"])
        except Exception as e:
            return _unavailable(sec, f"Simulation contrefactuelle indisponible ({type(e).__name__}: {e}) : section non notée.")
        met = _decision_metrics(res)
        gain = met.get("otd_gain_pts")
        if gain is None:
            return _unavailable(sec, "Résultat de simulation sans métrique d'OTD : section non notée.")
        cost = met.get("extra_cost_eur_month")
        if cost is None:
            cost = self.static_cost(sel)
        # meilleure combinaison de référence sous budget
        best = None
        tol_b = float(budget.get("over_budget_tolerance", 0.02))
        for rc in cfg.get("reference_combinations", []):
            try:
                m2 = _decision_metrics(self._simulate(list(rc.get("decisions", [])), window["start"], window["end"]))
            except Exception:
                continue
            c2 = m2.get("extra_cost_eur_month")
            c2 = c2 if c2 is not None else rc.get("static_cost_eur_month")
            if env and c2 is not None and c2 > env * (1 + tol_b):
                continue
            if m2.get("otd_gain_pts") is not None and (best is None or m2["otd_gain_pts"] > best):
                best = m2["otd_gain_pts"]
        if best is None or best <= 0:
            best = float(cfg.get("default_reference_gain_pts", 3.0))
            sec["notes"].append(f"Aucune combinaison de référence exploitable : gain de référence par défaut {fmt(best)} pt.")
        comps = (cfg.get("scoring") or {}).get("components") or [{"id": "otd_gain", "weight": 1.0}]
        d2c = cfg.get("decision_to_cause") or {}
        tw, got, comp_out = 0.0, 0.0, []
        for c in comps:
            cid, w = c.get("id"), float(c.get("weight", 0))
            if cid == "otd_gain":
                s = clamp(gain / best) if gain > 0 else 0.0
            elif cid == "efficiency":
                s = clamp(1 - (cost or 0) / env * 0.5) if env and gain >= 0.5 * best else 0.0
            elif cid == "causal_coverage":
                s = (sum(1 for d in sel if set(_as_list(d2c.get(d))) & self.matched_truth) / len(sel)) if sel else 0.0
            else:
                req = c.get("decisions") or c.get("requires") or re.findall(r"\bD\d+\b", c.get("rule", ""))
                if not req:
                    self.warnings.append(f"Composante de décision « {cid} » non interprétable : ignorée.")
                    continue
                s = 1.0 if set(req) & set(sel) else 0.0
            tw += w
            got += w * s
            comp_out.append({"id": cid, "weight": w, "score": round(s, 4)})
        score = got / tw if tw else 0.0
        over = bool(env and cost is not None and cost > env * (1 + tol_b))
        if over:
            score = min(score, float(budget.get("over_budget_cap", 0.3)))
            sec["missed"].append(f"Surcoût ≈ {cost:,.0f} €/mois : au-delà de l'enveloppe de {env:,.0f} €/mois (score plafonné).".replace(",", " "))
        elif cost is not None:
            sec["found"].append(f"Surcoût ≈ {cost:,.0f} €/mois, dans l'enveloppe.".replace(",", " "))
        (sec["found"] if gain > 0 else sec["missed"]).append(
            f"OTD simulé {window['start'][:7]}→{window['end'][:7]} : {'+' if gain >= 0 else ''}{fmt(gain)} pt par rapport à « ne rien faire » "
            f"(meilleure référence sous budget : {fmt(best)} pt).")
        sc = self.static_cost(sel)
        if sc is not None:
            # deux montants distincts, nommés : le barème (celui du jalon de budget) et le surcoût mesuré par la simulation
            sec["notes"].append(f"Coût au barème de la mission (celui du contrôle de budget) : {sc:,.0f} €/mois ; "
                                f"surcoût mesuré par la simulation : {(cost or 0):,.0f} €/mois.".replace(",", "\u202f"))
        sec["score"] = round(score, 4)
        for sk in cfg.get("skills", []):
            sec.setdefault("skill_items", []).append((sk, score, "décisions (contrefactuel)"))
        sec["details"] = {"selected": sel, "window": window, "metrics": met, "bands": res.get("bands") if isinstance(res, dict) else None,
                          "reference_gain_pts": best, "budget_eur_month": env, "components": comp_out, "over_budget": over,
                          "side_effects": {k: {"baseline": (met.get("baseline") or {}).get(k), "scenario": (met.get("scenario") or {}).get(k)}
                                           for k in (cfg.get("scoring") or {}).get("side_effects_reported", [])}}
        sec["explanation_md"] = cfg.get("method_md", "")
        return sec

    # -- auto-évaluations -----------------------------------------------------------------
    def _self(self, key: str, rubric: list[dict], text: str | None, sa: dict, skills: list[str], label: str | None = None) -> dict:
        sec = _section(key, nature="self")
        if label:
            sec["label"] = label
        if not text or not str(text).strip():
            sec["missed"].append("Non rédigé.")
            sec["score"] = 0.0
            return sec
        total, got, n = 0.0, 0.0, 0
        for c in rubric:
            mx = float(c.get("max", 2))
            total += mx
            v = sa.get(c["id"])
            try:
                v = clamp(float(v), 0.0, mx) if v is not None else None
            except (TypeError, ValueError):
                v = None
            if v is None:
                continue
            n += 1
            got += v
            sec["found" if v >= mx * 0.67 else "missed"].append(f"{c.get('label', c['id'])} : {fmt(v, 0)}/{fmt(mx, 0)} (auto-évaluation)")
        if n == 0:
            sec["available"] = False
            sec["score"] = None
            sec["notes"].append("Auto-évaluation non renseignée : aucune note attribuée.")
            return sec
        sec["score"] = round(got / total, 4) if total else None
        for sk in skills:
            sec.setdefault("skill_items", []).append((sk, sec["score"], LABELS.get(key, key)))
        sec["details"] = {"rubric": rubric, "answered": n}
        return sec

    def eval_memo(self, d: dict) -> dict:
        cfg = self.ak.get("memo") or {}
        scale = cfg.get("scale") or {}
        mx = max((int(k) for k in scale if str(k).isdigit()), default=3)
        rubric = [{"id": c["id"], "label": c.get("label", c["id"]), "max": c.get("max", mx)} for c in cfg.get("criteria", [])] or DEFAULT_MEMO_RUBRIC
        sec = self._self("memo", rubric, d.get("memo_md"), d.get("self_assessment") or {}, cfg.get("skills", ["communication"]))
        n = words(d.get("memo_md"))
        sec["notes"].append(f"Contrôle automatique : {n} mots (limite 300)." + (" Au-delà de la limite." if n > 300 else ""))
        return sec

    def eval_decision_free(self, d: dict) -> dict | None:
        text = (d.get("decisions") or {}).get("free_text_md")
        if not text:
            return None
        cfg = (self.ak.get("decisions") or {}).get("free_text") or {}
        return self._self("decision_free", cfg.get("criteria", DEFAULT_DECISION_FREE_RUBRIC), text, d.get("self_assessment") or {},
                          cfg.get("skills", ["decision"]), label="Décision libre")

    def eval_transfer(self, d: dict) -> dict | None:
        t = self.ak.get("transfer")
        if not isinstance(t, dict):
            return None
        rubric = t.get("criteria") or [{"id": "transfert", "label": "Mécanisme reconnu dans un contexte réel", "max": 3}]
        return self._self("transfer", rubric, d.get("transfer_md"), d.get("self_assessment") or {}, [t.get("skill", "systems")])

    # -- assemblage ----------------------------------------------------------------------
    def evaluate(self, d: dict, public: bool = True) -> dict:
        """``public=False`` garde les paramètres internes (tests, outils d'auteur) ; l'API sert toujours la forme publique."""
        d = d or {}
        kpi = self.eval_kpi(d.get("kpi") or {})
        causes = self.eval_causes(_as_list(d.get("causes")), _as_list(d.get("rejected")))
        rejected = self.eval_rejected(_as_list(d.get("rejected")))
        blocks0 = {**DEFAULT_BLOCKS, **{("memo" if k == "memo_self" else k): v for k, v in (self.ak.get("blocks") or {}).items()}}
        spill_rejection_penalty(rejected, causes, float(blocks0.get("rejected", 0)), float(blocks0.get("causes", 0)))
        decisions = self.eval_decisions(d.get("decisions") or {})
        apply_diagnosis(decisions, causes.get("score") if causes.get("available", True) else None,
                        float((self.ak.get("decisions") or {}).get("diagnosis_floor", DIAGNOSIS_FLOOR)))
        sections = [kpi, causes, rejected, decisions, self.eval_memo(d)]
        sections += [s for s in (self.eval_decision_free(d), self.eval_transfer(d)) if s]
        blocks = {**DEFAULT_BLOCKS, **{("memo" if k == "memo_self" else k): v for k, v in (self.ak.get("blocks") or {}).items()}}
        blocks.setdefault("decision_free", 0.05)
        blocks.setdefault("transfer", 0.05)
        for s in sections:
            s["weight"] = float(blocks.get(s["id"], 0.0))
        score = {}
        for nature in ("auto", "self"):
            ss = [s for s in sections if s["nature"] == nature and s.get("available", True) and s.get("score") is not None and s["weight"] > 0]
            tw = sum(s["weight"] for s in ss)
            score[nature] = round(100 * sum(s["score"] * s["weight"] for s in ss) / tw, 1) if tw else None
            score[f"{nature}_weight"] = round(tw, 4)
        skills = self._skills(sections, d, causes.get("score"))
        res = {"sections": sections, "score": score, "skills": skills,
               "hints_used": [{"id": h.get("hint_id", h.get("id")), "tier": h.get("tier")} for h in self.hints_used],
               "warnings": self.warnings, "grid_format": "structured"}
        if not public:
            for s in sections:
                s.pop("skill_items", None)
            return res
        return public_result(res)

    def _skills(self, sections: list[dict], d: dict, causes_score: float | None) -> list[dict]:
        acc: dict[tuple[str, str], list[tuple[float, str]]] = {}
        for s in sections:
            if not s.get("available", True) or s.get("score") is None:
                continue
            for sk, sc, lab in s.get("skill_items", []):
                acc.setdefault((sk, s["nature"]), []).append((float(sc), lab))
        claims = [c for c in _as_list(d.get("causes")) + _as_list(d.get("rejected")) if isinstance(c, dict)]
        supported = [c for c in claims if self._valid_queries(c.get("query_ids"))]
        if supported:
            sc = clamp(len(supported) / len(claims) * (0.5 + 0.5 * (causes_score or 0.0)))
            acc.setdefault(("sql", "auto"), []).append((sc, f"{len(supported)}/{len(claims)} affirmation(s) appuyée(s) par des requêtes réussies"))
        out = []
        for (sk, src), items in sorted(acc.items()):
            out.append({"skill": sk, "source": src, "score": round(sum(x for x, _ in items) / len(items), 4),
                        "evidence_md": " ; ".join(f"{lab} : {int(round(x * 100))} %" if not lab[0].isdigit() else lab for x, lab in items)})
        return out

    # -- jalons (vérifications partielles, sans révéler de cause) -----------------------------
    def check_milestone(self, spec: dict, answer: Any) -> tuple[bool | None, bool, dict]:
        """Renvoie (ok, partiel, valeurs pour le message). ``spec`` = entrée ``answer-key.milestones.list``."""
        d = answer if isinstance(answer, dict) else {}
        uses = str(spec.get("uses", ""))
        ok_if = str(spec.get("ok_if", ""))
        n_req = spec.get("min_count")
        m = re.search(r"au moins (\d+)", ok_if)
        n_req = int(n_req if n_req is not None else (m.group(1) if m else 1))
        m_item = re.match(r"kpi\.items\[id=([^\]]+)\]", uses)
        if m_item:
            item = next((i for i in (self.ak.get("kpi") or {}).get("items", []) if i.get("id") == m_item.group(1)), None)
            if item is None:
                return None, False, {}
            kin = d.get("kpi", d) if isinstance(d, dict) else {}
            if not isinstance(kin, dict):
                kin = {"official_value_check": kin}
            cr, _ = self.kpi_item(item, kin)
            vals: dict = {"credit": cr, "gap": "—"}
            # écart à la valeur officielle (publique : c'est le chiffre du tableau de bord), pour les messages « {gap} »
            if "truth_path" in item:
                pv = pct(kin.get((item.get("player_field") or "").split(".")[-1]))
                tv = pct(self._tv(item["truth_path"]))
                if pv is not None and tv is not None:
                    vals["gap"] = fmt(abs(pv - tv))
            return cr >= float(spec.get("min_credit", 1.0)), 0 < cr < float(spec.get("min_credit", 1.0)), vals
        causes = [c for c in _as_list(d.get("causes")) if isinstance(c, dict)]
        if uses.startswith("causes"):
            # Anti-oracle : retour agrégé (des comptes sur le total déclaré), jamais de statut « partiel » ni de détail
            # par cause ; la vérification exige au moins autant de causes déclarées que le seuil du jalon.
            if len(causes) < n_req:
                raise MilestoneNotReady(f"Déclarez au moins {n_req} causes (avec leur périmètre) avant de vérifier ce jalon.")
            n_scopes = sum(1 for pc in causes if any(located_scope_credit(pc.get("scope"), e.get("scopes"), e.get("scope_extra_allowed")) >= 0.5
                                                     for e in self._entries()))
            declared = 0.0
            for pc in causes:
                try:
                    declared += abs(float(pc.get("impact_pts") or 0.0))
                except (TypeError, ValueError):
                    pass
            gap = self._observed_gap()
            base = {"n_declared": len(causes), "n_scopes_ok": n_scopes,
                    "share_explained": fmt(100 * declared / gap, 0) if gap else "—"}
            if uses.startswith("causes.list[*].scopes"):
                return n_scopes >= n_req, False, {**base, "n": n_scopes, "count": n_scopes}
            matched = [(i, j, mt) for j, (i, mt) in self.assign(causes).items() if mt >= 0.5]
            n_imp = sum(1 for i, j, _ in matched if self._impact_ok(causes[i], self._entries()[j])[0] >= 1)
            n = len(matched)
            return n >= n_req, False, {**base, "n": n, "count": n, "n_matched": n, "n_impact_ok": n_imp}
        if uses.startswith("decisions"):
            dec = d.get("decisions") or {}
            sel = [s for s in _as_list(dec.get("selected")) if isinstance(s, str)]
            env = float(((self.ak.get("decisions") or {}).get("budget") or {}).get("envelope_eur_month") or self.m.get("budget_envelope_eur_month") or 0)
            mw = re.search(r"(\d+)\s*mots", ok_if)
            min_w = int(spec.get("min_justification_words", mw.group(1) if mw else 40))
            cost = self.static_cost(sel) or 0.0
            ok_b = bool(sel) and (not env or cost <= env)
            nw = words(dec.get("justification_md"))
            ok_j = nw >= min_w
            return ok_b and ok_j, ok_b != ok_j, {"cost": f"{cost:,.0f}".replace(",", "\u202f"), "cost_eur": round(cost),
                                                 "budget": f"{env:,.0f}".replace(",", "\u202f") if env else "—",
                                                 "n_words": nw, "n_required": min_w}
        if uses.startswith("memo"):
            memo = str(d.get("memo_md") or "")
            mw = re.search(r"≤\s*(\d+)\s*mots", ok_if)
            max_w = int(spec.get("max_words", mw.group(1) if mw else 300))
            rubrics = spec.get("rubrics") or _parse_rubrics(ok_if)
            found = [k for k, kws in rubrics.items() if memo_rubric_found(memo, k, kws)]
            missing = [k for k in rubrics if k not in found]
            need = int(spec.get("min_rubrics", n_req if rubrics else 0))
            nw = words(memo)
            ok = nw <= max_w and len(found) >= need
            miss_txt = ", ".join(missing) if missing else "aucune rubrique"
            if nw > max_w:
                miss_txt = f"{miss_txt} ; longueur au-delà de {max_w} mots"
            return ok, (not ok) and len(found) > 0, {"n": len(found), "count": len(found), "n_words": nw, "max_words": max_w,
                                                     "missing": miss_txt, "found": ", ".join(found) or "aucune"}
        return None, False, {}

    def _observed_gap(self) -> float | None:
        cap = (self.ak.get("causes") or {}).get("impact_cap") or self.ak.get("impact_cap") or {}
        gap = cap.get("observed_gap_pts")
        if gap is None and cap.get("truth_path"):
            gap = self._tv(cap["truth_path"])
        if gap is None:
            vals = [v for v in (self._true_impact(e) for e in self._entries()) if v is not None]
            gap = sum(vals) if vals else None
        try:
            return abs(float(gap)) if gap is not None else None
        except (TypeError, ValueError):
            return None


# Vocabulaire générique de la rédaction d'un mémo de direction (aucune connaissance de mission) : élargit les mots-clés
# de la grille pour que « Décisions pour juin », « Confiance : moyenne » ou « je ne sais pas » soient reconnus.
MEMO_SYNONYMS = {
    "chiffre": ["%", "pts", "point", "points"],
    "cause": ["cause", "parce", "en raison", "explique", "origine", "du a", "lie a", "provient"],
    "decision": ["decid", "decision", "recommand", "propos", "action", "plan", "retenir", "retenons", "mettre en place"],
    "cout": ["€", "euro", "cout", "budget", "k€", "depense"],
    "incertitude": ["incertain", "hypoth", "a confirmer", "ne sait", "confiance", "limite", "risque", "prudence", "probable",
                    "estimation", "marge d'erreur", "sous reserve"],
}


def _stem_ok(tok: str, kw: str) -> bool:
    """Racine tolérante : « décid » ↔ « décisions », « sait » ↔ « sais » (préfixe commun d'au moins 4 lettres, ou mot entier)."""
    if len(kw) <= 3:
        return tok == kw
    k = max(3, min(len(kw) - 1, 5))
    return tok.startswith(kw[:k]) if len(kw) >= 4 else tok == kw


def memo_rubric_found(memo: str, rubric: str, keywords: list[str]) -> bool:
    """Détection **indicative** d'une rubrique du mémo (jalon, jamais la note) : mots-clés de la grille et vocabulaire générique,
    comparés par racine, sans accents ; les symboles (%, €) sont cherchés tels quels."""
    raw = (memo or "").lower()
    toks = norm(memo).split()
    rn = norm(rubric)
    extra = next((v for k, v in MEMO_SYNONYMS.items() if rn.startswith(k[:5]) or k.startswith(rn[:5])), [])
    for w in list(keywords) + extra:
        w = (w or "").strip()
        if not w:
            continue
        n = norm(w)
        if not n.strip():
            if w.lower() in raw:
                return True
            continue
        parts = n.split()
        for i in range(len(toks) - len(parts) + 1):
            if all(_stem_ok(toks[i + j], parts[j]) for j in range(len(parts))):
                return True
    return False


def _parse_rubrics(text: str) -> dict[str, list[str]]:
    """« chiffre (présence de %), causes (cause|parce) » → {"chiffre": ["%"], "causes": ["cause", "parce"]}."""
    out: dict[str, list[str]] = {}
    for name, alts in re.findall(r"([\wéèàùç]+)\s*\(([^)]*)\)", text):
        kws = []
        for a in alts.split("|"):
            a = a.strip()
            a = re.sub(r"^présence d[e'u]\s*", "", a).strip()
            if a:
                kws.append(a)
        if kws:
            out[name] = kws
    return out
