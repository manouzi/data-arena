"""Vérité scellée d'un scénario : KPI sous plusieurs définitions, contributions des causes par contrefactuel,
fausses pistes, anomalies, et évaluation des décisions (contrefactuel juin–août sur plusieurs graines).

Convention d'attribution (documentée dans arena/sim/README.md et testée) :
- ``contribution_pts`` = **valeur de Shapley** de chaque cause opérationnelle sur l'OTD réel
  (définition recommandée) : la somme des contributions égale exactement l'écart
  OTD(scénario) − OTD(aucune cause opérationnelle) ;
- ``contribution_pts_sequential`` = décomposition dans l'ordre du scénario (C3 seule, puis C2 en
  neutralisant C1, puis C1 en dernier, qui reçoit donc l'interaction C1 × C2) ;
- cause de mesure (C4) : OTD officiel(scénario) − OTD officiel(sans le défaut), aucun effet sur l'OTD réel.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import engine, kpi, params, series as _series

DIMS = ("warehouse", "carrier", "region", "segment", "service_level")
_EVAL_CACHE: dict = {}


def _dims(res) -> dict:
    O, w = res.orders, res.world
    main_car = O["carrier"]
    return {
        "warehouse": (O["wh"], [x["code"] for x in w.warehouses]),
        "carrier": (main_car, [x["code"] for x in w.carriers]),
        "region": (O["region"], [x["code"] for x in w.regions]),
        "segment": (O["seg"], [x["code"] for x in w.segments]),
        "service_level": (O["sl"], [x["code"] for x in w.service_levels]),
    }


def _run(cfg, seed, start, end, ov, outputs="series"):
    P = params.resolve(cfg, ov, start)
    return engine.simulate(cfg, P, int(seed), start, end, ov, outputs)


def _monthly_defs(res) -> dict:
    fl = kpi.otd_flags(res, kpi.order_measures(res))
    return kpi.monthly(res, fl)


def _workers(n_tasks: int, workers: int | None = None, scale: float = 0.15) -> int:
    """Parallélisme modéré : au plus 4 processus, un tiers des cœurs, et ≈ 4 Gio de mémoire pour les processus
    (une simulation au profil normal culmine vers 1,2 Gio)."""
    if workers is None:
        workers = min(4, max(1, (os.cpu_count() or 2) // 3), max(1, int(4.0 / (1.3 * scale + 0.2))))
    return max(1, min(workers, n_tasks))


def _monthly_task(task):
    cfg, seed, start, end, ov = task
    return _monthly_defs(_run(cfg, seed, start, end, ov))


def _parallel_monthly(cfg, seed, start, end, ovs: list, workers: int | None = None) -> list:
    """Agrégats mensuels de plusieurs contrefactuels (mêmes tirages), en parallèle modéré."""
    tasks = [(cfg, seed, start, end, ov) for ov in ovs]
    nw = _workers(len(tasks), workers, cfg.scale)
    if nw > 1 and len(tasks) > 2:
        with ProcessPoolExecutor(max_workers=nw) as ex:
            return list(ex.map(_monthly_task, tasks, chunksize=1))
    return [_monthly_task(t) for t in tasks]


def shapley(values: dict, players: list[str]) -> dict:
    """Valeurs de Shapley à partir de v(S) (S = ensemble des causes actives)."""
    n = len(players)
    out = {}
    for p in players:
        others = [x for x in players if x != p]
        tot = 0.0
        for r in range(n):
            for S in itertools.combinations(others, r):
                w = math.factorial(r) * math.factorial(n - r - 1) / math.factorial(n)
                tot += w * (values[frozenset(S) | {p}] - values[frozenset(S)])
        out[p] = tot
    return out


def cause_contributions(cfg, seed: int, start: str, end: str, workers: int | None = None) -> dict:
    P = cfg.params
    ops = [c["id"] for c in P["causes"] if c.get("kind") == "operational"]
    meas = [c["id"] for c in P["causes"] if c.get("kind") == "measurement"]
    coals = [S for r in range(len(ops) + 1) for S in itertools.combinations(ops, r)]
    ovs = [{"_disable_causes": [c for c in ops if c not in S]} for S in coals] + [{"_disable_causes": [m]} for m in meas]
    got = _parallel_monthly(cfg, seed, start, end, ovs, workers)
    V: dict = {frozenset(S): got[i] for i, S in enumerate(coals)}
    full = V[frozenset(ops)]
    res_nom = {m: got[len(coals) + j] for j, m in enumerate(meas)}
    months = sorted(full[kpi.TRUE_DEF]["global"])

    def val(d, S, mo, dname):
        return d[S][dname]["global"].get(mo, {}).get("otd_pct", np.nan)

    out = {}
    order = P.get("attribution_order", ops[::-1])   # ordre séquentiel : le dernier reçoit l'interaction
    for dname in kpi.DEFINITIONS:
        for c in ops:
            out.setdefault(c, {"shapley": {}, "sequential": {}, "by_definition": {}})
            out[c]["by_definition"][dname] = {}
        coal = {}
        for mo in months:
            vals = {S: val(V, S, mo, dname) for S in V}
            phi = shapley(vals, ops)
            acc = frozenset()
            seq = {}
            for c in order:
                seq[c] = vals[acc | {c}] - vals[acc]
                acc = acc | {c}
            for c in ops:
                out[c]["by_definition"][dname][mo] = round(phi[c], 3)
                if dname == kpi.TRUE_DEF:
                    out[c]["shapley"][mo] = round(phi[c], 3)
                    out[c]["sequential"][mo] = round(seq[c], 3)
            coal[mo] = {"+".join(sorted(S)) or "aucune": round(vals[S], 3) for S in V}
        if dname == kpi.TRUE_DEF:
            out["_coalitions"] = coal
    for m in meas:
        out[m] = {"shapley": {}, "by_definition": {}}
        for dname in kpi.DEFINITIONS:
            out[m]["by_definition"][dname] = {
                mo: round(full[dname]["global"].get(mo, {}).get("otd_pct", np.nan)
                          - res_nom[m][dname]["global"].get(mo, {}).get("otd_pct", np.nan), 3) for mo in months}
        out[m]["shapley"] = out[m]["by_definition"]["official"]
    out["_none"] = {mo: V[frozenset()][kpi.TRUE_DEF]["global"].get(mo, {}).get("otd_pct") for mo in months}
    out["_all"] = {mo: full[kpi.TRUE_DEF]["global"].get(mo, {}).get("otd_pct") for mo in months}
    return out


def red_herrings(cfg, seed: int, start: str, end: str, base_res, workers: int | None = None) -> list:
    P = cfg.params
    base = _monthly_defs(base_res)
    d = _dims(base_res)
    out = []
    meas = kpi.order_measures(base_res)
    fl = kpi.otd_flags(base_res, meas)
    wk = _weekly_true(base_res, fl)
    neu = [rh["id"] for rh in P.get("red_herrings", []) if rh.get("neutralize")]
    alts = dict(zip(neu, _parallel_monthly(cfg, seed, start, end, [{"_disable_mechanisms": [i]} for i in neu], workers)))
    for rh in P.get("red_herrings", []):
        item = {k: rh.get(k) for k in ("id", "label", "scope", "start", "end")}
        if rh.get("neutralize"):
            alt = alts[rh["id"]]
            eff = {mo: round(base[kpi.TRUE_DEF]["global"][mo]["otd_pct"] - alt[kpi.TRUE_DEF]["global"][mo]["otd_pct"], 3)
                   for mo in base[kpi.TRUE_DEF]["global"] if mo in alt[kpi.TRUE_DEF]["global"]}
            item["effect_true_pts"] = eff
            last = max(eff)
            item["effect_true_pts_last_month"] = eff[last]
            item["peak_effect_true_pts"] = min(eff.values())
            item["transient"] = abs(eff[last]) < 0.5
            item["method"] = "contrefactuel (mécanisme neutralisé, mêmes tirages)"
        else:
            item["method"] = "observation (aucun mécanisme causal actif)"
        sc = rh.get("scope") or {}
        if "warehouse" in sc:
            m = kpi.monthly(base_res, fl, {"warehouse": d["warehouse"]})
            item["otd_true_scope_monthly"] = {k: v["otd_pct"] for k, v in m[kpi.TRUE_DEF]["by_warehouse"][sc["warehouse"]].items()}
        if "region" in sc:
            item["otd_true_scope_weekly"] = wk["region"].get(sc["region"], {})
        out.append(item)
    # retours par catégorie (fausse piste « retours ») et ruptures
    return out


def _weekly_true(res, fl) -> dict:
    inc, ok, dday = fl[kpi.TRUE_DEF]
    cal = res.cal
    wkidx = (cal.dates.astype("datetime64[W]")).astype(str)
    out = {"region": {}}
    for ri, r in enumerate(res.world.regions):
        m = inc & (res.orders["region"] == ri) & (dday < res.n_days)
        keys, inv = np.unique(wkidx[dday[m]], return_inverse=True)
        n = np.bincount(inv)
        k = np.bincount(inv, weights=ok[m].astype(float))
        sel = {str(kk): round(100 * k[i] / n[i], 2) for i, kk in enumerate(keys) if "2026-01" <= str(kk) <= "2026-03-31"}
        out["region"][r["code"]] = sel
    return out


# =============================================================================================
# Évaluation des décisions (contrefactuel juin–août, plusieurs graines, comparaison appariée)
METRICS = ("otd_true", "otd_official", "otd_express", "otd_standard_wh_nor", "cost_total_eur_month", "budget_cost_eur_month",
           "penalties_eur_month", "overtime_hours_month", "absenteeism_pct", "revenue_eur_month", "margin_eur_month",
           "backlog_eod_wh_est")


def _decision_overrides(P: dict, ids: list[str]) -> tuple[dict, float, float]:
    dec = {d["id"]: d for d in P.get("decisions", [])}
    ov: dict = {}
    fixed = 0.0
    once = 0.0
    for i in ids:
        if i not in dec:
            raise KeyError(f"décision inconnue : {i}")
        ov.update(dec[i]["overrides"])
        fixed += float(dec[i].get("fixed_cost_eur_month", 0.0))
        once += float(dec[i].get("one_time_cost_eur", 0.0))
    return ov, fixed, once


def _period_metrics(res, a: int, b: int) -> dict:
    """Indicateurs agrégés sur les jours [a, b) (mesure non censurée : l'avenir simulé est connu)."""
    S = _series.compute(res, cutoff_day=res.cal.n_days)
    v = S["values"]
    sl = slice(a, b)
    months = (b - a) / 30.4375

    def pooled(key):
        n = np.array(v[key + "_n"][sl], dtype=float) if key + "_n" in v else None
        r = np.array([np.nan if x is None else x for x in v[key][sl]], dtype=float)
        if n is None:
            return float(np.nanmean(r))
        return float(np.nansum(r * n) / max(np.nansum(n[np.isfinite(r)]), 1))

    def tot(key):
        return float(np.nansum(np.array([0 if x is None else x for x in v[key][sl]], dtype=float)))

    # OTD express et standard de WH-NOR (définition réelle)
    O = res.orders
    fl = kpi.otd_flags(res, kpi.order_measures(res, res.cal.n_days))
    inc, ok, dday = fl[kpi.TRUE_DEF]
    win = inc & (dday >= a) & (dday < b)
    exp = res.world.sl_index.get("EXPRESS", -1)
    std = res.world.sl_index.get("STANDARD", 0)
    nor = res.world.wh_index.get("WH-NOR", 0)
    m_e = win & (O["sl"] == exp)
    m_s = win & (O["sl"] == std) & (O["wh"] == nor)
    est = "backlog_eod.WH-EST"
    comp = {k.split(".", 1)[1]: tot(k) / months for k in v if k.startswith("cost_by_component.")}
    abs_n = np.array([0 if x is None else x for x in v["absenteeism_rate"][sl]], float)
    return {
        "otd_true": pooled("otd_true"), "otd_official": pooled("otd_official"),
        "otd_express": float(100 * ok[m_e].mean()) if m_e.any() else None,
        "otd_standard_wh_nor": float(100 * ok[m_s].mean()) if m_s.any() else None,
        "cost_total_eur_month": tot("cost_total") / months, "cost_by_component": comp,
        "penalties_eur_month": tot("penalties") / months, "overtime_hours_month": tot("overtime_hours") / months,
        "absenteeism_pct": float(np.nanmean(abs_n[abs_n > 0])) if (abs_n > 0).any() else 0.0,
        "revenue_eur_month": tot("revenue") / months, "margin_eur_month": tot("margin") / months,
        "backlog_eod_wh_est": float(np.nanmean(np.array([0 if x is None else x for x in v[est][sl]], float))) if est in v else None,
    }


def _eval_one(task):
    """Tâche exécutable dans un processus : (scénario, profil, échelle, graine, liste de décisions)."""
    scenario, profile, scale, seed, ids, start, end, a_s, b_s = task
    cfg = params.load_config(profile, scenario, scale)
    P = cfg.params
    ov, fixed, once = _decision_overrides(P, ids)
    if ids:
        eff = P.get("decision_effective_from", a_s)
        fx = []
        if fixed:
            fx.append({"start": eff, "eur_month": fixed})
        if once:
            fx.append({"start": eff, "one_time_eur": once})
        # coûts forfaitaires : ajoutés comme composante « fixed »
        ov = dict(ov)
        cfg.params = dict(cfg.params)
        cfg.params["world"] = dict(cfg.params["world"])
        cfg.params["world"]["costs"] = dict(cfg.params["world"]["costs"])
        cfg.params["world"]["costs"]["fixed"] = list(cfg.params["world"]["costs"].get("fixed", [])) + fx
    res = _run(cfg, seed, start, end, ov or None)
    a = res.cal.day_of(a_s)
    b = res.cal.day_of(b_s) + 1
    return seed, tuple(ids), _period_metrics(res, a, b)


def _budget(m: dict, base: dict) -> float:
    """Coût budgétaire (règle de la DAF) : coûts directs + marge perdue ; économies de pénalités et d'heures
    supplémentaires non déduites ; coûts ponctuels lissés sur la période (3 mois)."""
    dc = m["cost_by_component"]
    bc = base["cost_by_component"]
    direct = sum(dc[k] - bc[k] for k in ("labour", "temps", "carrier", "fixed"))
    lost_margin = max(0.0, base["revenue_eur_month"] - m["revenue_eur_month"])
    return direct + lost_margin


def _cache_file(cache_dir, key: tuple) -> Path:
    import hashlib
    h = hashlib.sha256(json.dumps([str(x) for x in key]).encode()).hexdigest()[:24]
    return Path(cache_dir) / f"eval-{h}.json"


def evaluate_decisions(cfg, selected_ids, seed: int = 20260603, seeds: list[int] | None = None, n_seeds: int = 20,
                       profile: str = "demo", workers: int | None = None, start: str | None = None,
                       window: tuple[str, str] | None = None, cache_dir=None) -> dict:
    """Rejoue la période d'évaluation (juin–août 2026 par défaut) avec les décisions choisies, sur plusieurs graines,
    et compare (apparié) à « ne rien faire ».

    Renvoie pour chaque indicateur la médiane et l'intervalle p10–p90 de la décision, de la référence et de l'écart.
    ``start`` : début de la simulation (préchauffage ; par défaut ``evaluation_warmup_start`` du scénario).
    ``cache_dir`` : cache disque par (graine, combinaison), partagé entre appels et processus.
    """
    t0 = time.perf_counter()
    P = cfg.params
    ev = dict(P.get("evaluation_period", {"start": "2026-06-01", "end": "2026-08-31"}))
    if window:
        ev = {"start": window[0], "end": window[1]}
    start = start or P.get("evaluation_warmup_start", "2025-10-01")
    known = {d["id"] for d in P.get("decisions", [])}
    unknown = [i for i in selected_ids if i not in known]
    if unknown:
        raise ValueError(f"décisions inconnues : {unknown}")
    ids = sorted(set(selected_ids), key=lambda x: (len(x), x))
    seeds = list(seeds) if seeds else [int(seed) + k for k in range(n_seeds)]
    scale = params.PROFILES[profile]
    key_base = (engine.ENGINE_VERSION, engine.ENGINE_FINGERPRINT, cfg.scenario, cfg.key, profile, start, ev["start"], ev["end"])
    hits = 0
    tasks = []
    for s in seeds:
        for combo in ((), tuple(ids)):
            k = key_base + (s, combo)
            if k in _EVAL_CACHE:
                continue
            if cache_dir is not None:
                f = _cache_file(cache_dir, k)
                if f.exists():
                    try:
                        _EVAL_CACHE[k] = json.loads(f.read_text(encoding="utf-8"))
                        hits += 1
                        continue
                    except (OSError, ValueError):
                        pass
            tasks.append((cfg.scenario, profile, scale, s, list(combo), start, ev["end"], ev["start"], ev["end"]))
    tasks = list({(t[3], tuple(t[4])): t for t in tasks}.values())
    if tasks:
        nw = _workers(len(tasks), workers, scale)
        if nw > 1 and len(tasks) > 2:
            with ProcessPoolExecutor(max_workers=nw) as ex:
                results = list(ex.map(_eval_one, tasks, chunksize=1))
        else:
            results = [_eval_one(t) for t in tasks]
        for s, combo, m in results:
            k = key_base + (s, combo)
            m = _sanitize(json.loads(json.dumps(m, default=_json_default)))
            _EVAL_CACHE[k] = m
            if cache_dir is not None:
                try:
                    Path(cache_dir).mkdir(parents=True, exist_ok=True)
                    f = _cache_file(cache_dir, k)
                    tmp = f.with_suffix(f".{os.getpid()}.tmp")
                    tmp.write_text(json.dumps(m, allow_nan=False), encoding="utf-8")
                    tmp.replace(f)
                except OSError:
                    pass
    rows = []
    for s in seeds:
        b = _EVAL_CACHE[key_base + (s, ())]
        m = _EVAL_CACHE[key_base + (s, tuple(ids))]
        mb = dict(m)
        mb["budget_cost_eur_month"] = _budget(m, b)
        bb = dict(b)
        bb["budget_cost_eur_month"] = 0.0
        rows.append((s, mb, bb))

    def stats(xs):
        xs = np.array([x for x in xs if x is not None], float)
        if len(xs) == 0:
            return None
        return {"median": round(float(np.median(xs)), 3), "p10": round(float(np.percentile(xs, 10)), 3),
                "p90": round(float(np.percentile(xs, 90)), 3)}

    out = {"decisions": ids, "seeds": seeds, "profile": profile, "period": ev, "metrics": {}, "baseline": {}, "delta": {}}
    for k in METRICS:
        out["metrics"][k] = stats([r[1].get(k) for r in rows])
        out["baseline"][k] = stats([r[2].get(k) for r in rows])
        out["delta"][k] = stats([(r[1][k] - r[2][k]) if (r[1].get(k) is not None and r[2].get(k) is not None) else None for r in rows])
    comps = rows[0][1]["cost_by_component"].keys()
    out["cost_by_component_delta"] = {c: stats([r[1]["cost_by_component"][c] - r[2]["cost_by_component"][c] for r in rows]) for c in comps}
    budget = P.get("budget_eur_month")
    if budget:
        med = out["metrics"]["budget_cost_eur_month"]["median"]
        out["budget_eur_month"] = budget
        out["within_budget"] = bool(med <= budget)
    dec = {d["id"]: d for d in P.get("decisions", [])}
    out["notes"] = [dec[i]["note"] for i in ids if dec[i].get("note")]
    out["warmup_start"] = start
    out["cache"] = {"computed": len(tasks), "disk_hits": hits}
    out["seconds"] = round(time.perf_counter() - t0, 2)
    return out


# =============================================================================================
def write(res, cfg, path, seeds_eval: int = 20, eval_profile: str = "demo", decisions_eval: bool = False,
          cache_dir=None) -> dict:
    """Vérité essentielle (KPI, contributions, fausses pistes, anomalies). Les décisions sont évaluées à la demande
    (``evaluate_decisions``, cache disque) ; ``decisions_eval=True`` les précalcule en plus (lent)."""
    t0 = time.perf_counter()
    P = cfg.params
    start, end, seed = res.start, res.end, res.seed
    dims = _dims(res)
    meas = kpi.order_measures(res)
    fl = kpi.otd_flags(res, meas)
    monthly = kpi.monthly(res, fl, dims)
    defs = {}
    for d in kpi.DEFINITIONS:
        meta = next((x for x in P.get("kpi_definitions", []) if x["id"] == d), {"id": d})
        m = monthly[d]
        defs[d] = {**meta, "monthly": {mo: v["otd_pct"] for mo, v in m["global"].items()},
                   "monthly_counts": m["global"]}
        for dn in DIMS:
            defs[d][f"by_{dn}"] = {lab: {mo: v["otd_pct"] for mo, v in vv.items()} for lab, vv in m[f"by_{dn}"].items()}
    t_kpi = time.perf_counter()
    # au-delà du profil normal, les contrefactuels (2ⁿ simulations) sont calculés au profil normal : mémoire bornée ;
    # les KPI restent exacts (calculés sur les données écrites)
    cf_cfg = cfg if cfg.scale <= 1.0 else params.load_config("normal", cfg.scenario)
    contrib = cause_contributions(cf_cfg, seed, start, end)
    t_c = time.perf_counter()
    causes = []
    for c in P["causes"]:
        cc = contrib[c["id"]]
        item = {k: c.get(k) for k in ("id", "code", "category", "kind", "scope", "start", "label")}
        item["contribution_pts"] = cc["shapley"]
        if "sequential" in cc:
            item["contribution_pts_sequential"] = cc["sequential"]
        item["contribution_pts_by_definition"] = cc["by_definition"]
        item["method"] = "contrefactuel"
        item["attribution"] = ("valeur de Shapley sur l'OTD réel (définition recommandée), causes opérationnelles"
                               if c.get("kind") == "operational" else
                               "OTD officiel(scénario) − OTD officiel(défaut de mesure neutralisé) ; effet nul sur l'OTD réel")
        causes.append(item)
    rh = red_herrings(cf_cfg, seed, start, end, res if cf_cfg is cfg else _run(cf_cfg, seed, start, end, None))
    t_r = time.perf_counter()
    # anomalies : depuis l'écriture DuckDB si elle a eu lieu
    anomalies = getattr(res, "db_info", {}).get("anomalies") if hasattr(res, "db_info") else None
    if anomalies is None:
        cut = res.n_days * 1440
        anomalies = [{"id": "tracking_duplicates", "table": "tms.tracking_events",
                      "description": "Événements DELIVERED ré-émis (estimation sans écriture de la base).",
                      "count": int((res.shipments["dup"] & (res.shipments["dup_ts"] < cut)).sum())}]
    inv = res.inventory
    anomalies = list(anomalies) + [
        {"id": "stockout_delayed_orders", "table": "wms.inventory_daily / erp.orders",
         "description": "Commandes retardées par une rupture de stock (reliquat).", "count": int(inv["stock_wait_orders"])}]
    gap = {mo: round(defs["official"]["monthly"].get(mo, np.nan) - defs[kpi.TRUE_DEF]["monthly"].get(mo, np.nan), 3)
           for mo in defs[kpi.TRUE_DEF]["monthly"]}
    truth = {
        "engine_version": engine.ENGINE_VERSION,
        "profile": cfg.profile, "scale": cfg.scale, "scenario": cfg.scenario, "seed": seed, "period": {"start": start, "end": end},
        "config_key": cfg.key,
        "counterfactual_profile": cf_cfg.profile,
        "kpi": {"true_definition": kpi.TRUE_DEF, "definitions": defs, "official_minus_true_pts": gap},
        "causes": causes,
        "attribution": {
            "convention": "Shapley sur les causes opérationnelles (somme = OTD(scénario) − OTD(aucune cause)) ; séquentiel fourni à titre de comparaison",
            "sequential_order": P.get("attribution_order", [c["id"] for c in P["causes"] if c.get("kind") == "operational"][::-1]),
            "otd_true_all_causes": contrib["_all"], "otd_true_no_cause": contrib["_none"],
            "coalitions_otd_true": contrib["_coalitions"]},
        "red_herrings": rh,
        "anomalies": anomalies,
    }
    truth["counterfactual_baseline"] = {"decisions": [], "period": P.get("evaluation_period"), "profile": eval_profile,
                                        "seeds": seeds_eval, "metrics": None, "mode": "à la demande"}
    truth["decisions"] = {"mode": "à la demande",
                          "method": "arena.sim.evaluate_decisions(profile, scenario, decisions, start, end, seeds) : "
                                    "contrefactuel apparié sur N graines, cache disque data/<profil>/cache/",
                          "period": P.get("evaluation_period"), "seeds_default": seeds_eval, "profile": eval_profile}
    if decisions_eval:
        t_d0 = time.perf_counter()
        singles = {}
        for d in P.get("decisions", []):
            singles[d["id"]] = evaluate_decisions(cfg, [d["id"]], seed=seed, n_seeds=seeds_eval, profile=eval_profile,
                                                  cache_dir=cache_dir)
        combos = {}
        for rc in P.get("reference_combinations", []):
            combos[rc["id"]] = evaluate_decisions(cfg, rc["decisions"], seed=seed, n_seeds=seeds_eval, profile=eval_profile,
                                                  cache_dir=cache_dir)
        base = singles[next(iter(singles))]["baseline"] if singles else None
        truth["counterfactual_baseline"].update({"metrics": base, "mode": "précalculé"})
        truth["decisions"].update({"mode": "précalculé", "singles": singles, "reference_combinations": combos,
                                   "seconds": round(time.perf_counter() - t_d0, 1)})
    truth["timings_s"] = {"kpi": round(t_kpi - t0, 2), "causes": round(t_c - t_kpi, 2), "red_herrings": round(t_r - t_c, 2),
                          "total": round(time.perf_counter() - t0, 2)}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    truth = _sanitize(truth)
    Path(path).write_text(json.dumps(truth, ensure_ascii=False, indent=1, default=_json_default, allow_nan=False), encoding="utf-8")
    return truth


def _sanitize(o):
    if isinstance(o, dict):
        return {str(k): _sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_sanitize(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))
