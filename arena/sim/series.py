"""Séries journalières et mensuelles calculées à partir d'un résultat de simulation.

Format : ``{"dates": [...], "values": {clé: [...]}, "months": [...], "monthly": {clé: [...]}}``.
Les montants sont exprimés en **euros à l'échelle de l'entreprise entière** : les flux proportionnels au
volume (revenus, transport, pénalités) sont divisés par le facteur d'échelle du profil ; les coûts de
main-d'œuvre sont calculés sur l'effectif réel (qui ne dépend pas du profil). Voir README.
"""
from __future__ import annotations

import numpy as np

from . import kpi


def _monthly_sum(cal, arr, n):
    mi = cal.month_index[:n]
    return np.bincount(mi, weights=arr[:n], minlength=int(mi.max()) + 1)


def _ratio(num, den):
    return np.where(den > 0, num / np.maximum(den, 1e-12), np.nan)


def compute(res, cutoff_day: int | None = None) -> dict:
    cal, O, S, W = res.cal, res.orders, res.shipments, res.params["world"]
    n = res.n_days
    sc = res.cfg.scale
    meas = kpi.order_measures(res, cutoff_day)
    flags = kpi.otd_flags(res, meas)
    vals: dict[str, np.ndarray] = {}
    mon: dict[str, np.ndarray] = {}

    def put(key, num, den=None, pct=False):
        if den is None:
            vals[key] = num
            mon[key] = _monthly_sum(cal, num, n)
        else:
            r = _ratio(num, den)
            vals[key] = r * (100.0 if pct else 1.0)
            mon[key] = _ratio(_monthly_sum(cal, num, n), _monthly_sum(cal, den, n)) * (100.0 if pct else 1.0)

    # --- demande et OTD
    live = ~O["cancel"]
    put("orders", np.bincount(O["day"], minlength=n)[:n].astype(float))
    put("orders_cancelled", np.bincount(O["day"][~live], minlength=n)[:n].astype(float))
    for name, key in (("official", "otd_official"), (kpi.TRUE_DEF, "otd_true"),
                      ("first_delivered_by_delivery_month", "otd_first_by_delivery")):
        d_n, d_k = kpi.daily_rates(res, flags, name, n)
        put(key, d_k, d_n.astype(float), pct=True)
        vals[key + "_n"] = d_n.astype(float)
        mon[key + "_n"] = _monthly_sum(cal, d_n.astype(float), n)
    inc, ok, dday = flags[kpi.TRUE_DEF]
    for sli, s in enumerate(res.world.service_levels):
        m = inc & (O["sl"] == sli) & (dday < n)
        nn = np.bincount(dday[m], minlength=n)[:n].astype(float)
        kk = np.bincount(dday[m], weights=ok[m].astype(float), minlength=n)[:n]
        put(f"otd_true.{s['code']}", kk, nn, pct=True)
        put(f"share_orders.{s['code']}", np.bincount(O["day"][live & (O["sl"] == sli)], minlength=n)[:n].astype(float),
            np.bincount(O["day"][live], minlength=n)[:n].astype(float), pct=True)
    for wi, w in enumerate(res.world.warehouses):
        m = inc & (O["wh"] == wi) & (dday < n)
        nn = np.bincount(dday[m], minlength=n)[:n].astype(float)
        kk = np.bincount(dday[m], weights=ok[m].astype(float), minlength=n)[:n]
        put(f"otd_true.{w['code']}", kk, nn, pct=True)
    # --- entrepôts : en-cours, utilisation, heures sup., absentéisme
    hr = res.hr
    ot_tot = np.zeros(n)
    abs_num = np.zeros(n)
    abs_den = np.zeros(n)
    labour = np.zeros(n)
    temps_cost = np.zeros(n)
    H = W["hr"]
    wage, twage, prem = float(H["wage_eur_h"]), float(H.get("temp_wage_eur_h", H["wage_eur_h"])), float(H.get("ot_premium", 1.25))
    for wi_, w in enumerate(res.world.warehouses):
        code = w["code"]
        # loi de Little (lignes, échelle entreprise) : en-cours moyen ≈ (lignes préparées par heure) × séjour moyen
        T = n * 24
        hb = np.asarray(hr["hourly_backlog"][wi_, :T], float)
        if len(hb) == T:
            put(f"wip_lines_mean.{code}", hb.reshape(n, 24).mean(axis=1) / sc, np.ones(n))
        mp = (O["wh"] == wi_) & (O["picked"] >= 0) & (O["picked"] // 1440 < n)
        pday = (O["picked"][mp] // 1440).astype(np.int64)
        pl = O["n_lines"][mp].astype(float)
        soj = (O["picked"][mp] - O["release"][mp]) / 60.0
        put(f"picked_orders.{code}", np.bincount(pday, minlength=n)[:n] / sc)
        put(f"picked_lines.{code}", np.bincount(pday, weights=pl, minlength=n)[:n] / sc)
        put(f"sojourn_hours.{code}", np.bincount(pday, weights=pl * soj, minlength=n)[:n],
            np.bincount(pday, weights=pl, minlength=n)[:n])
        put(f"sojourn_hours_orders.{code}", np.bincount(pday, weights=soj, minlength=n)[:n],
            np.bincount(pday, minlength=n)[:n].astype(float))
        vals[f"backlog_eod.{code}"] = hr["backlog_eod"][code][:n] / sc          # lignes, à l'échelle entreprise
        mon[f"backlog_eod.{code}"] = _ratio(_monthly_sum(cal, vals[f"backlog_eod.{code}"], n),
                                            _monthly_sum(cal, np.ones(n), n))
        ot = hr["ot_hours"][code][:n]
        put(f"overtime_hours.{code}", ot)
        ot_tot += ot
        for s in w["shifts"]:
            k = (code, s["code"])
            put(f"utilization.{code}.{s['code']}", hr["served_lines"][k][:n], hr["cap_lines"][k][:n])
            planned = hr["planned"][k][:n]
            tmp = hr["temps"][k][:n]
            pres = hr["present"][k][:n]
            open_ = pres > 0
            nabs = np.array([len(a) if a is not None else 0 for a in hr["absent_slots"][k][:n]], float)
            put(f"absenteeism_rate.{code}.{s['code']}", nabs, np.where(open_, planned, 0.0), pct=True)
            abs_num += nabs
            abs_den += np.where(open_, planned, 0.0)
            hours = float(s["end"]) - float(s["start"])
            perm_pres = np.maximum(pres - tmp, 0)
            labour += perm_pres * hours * wage
            temps_cost += np.minimum(tmp, pres) * hours * twage
            put(f"present_headcount.{code}.{s['code']}", pres)
    put("overtime_hours", ot_tot)
    put("absenteeism_rate", abs_num, abs_den, pct=True)
    # --- transit par transporteur × région (jours entre remise et livraison), par mois de remise
    hd = np.where(S["handover"] >= 0, S["handover"] // 1440, -1)
    tdays = (S["delivered"] - S["handover"]) / 1440.0
    okS = S["is_delivered"] & (hd >= 0) & (hd < n)
    mi_s = np.where(okS, cal.month_index[np.clip(hd, 0, cal.n_days - 1)], -1)
    nm = len(cal.months)
    for ci, c in enumerate(res.world.carriers):
        for ri, r in enumerate(res.world.regions):
            m = okS & (S["carrier"] == ci) & (S["region"] == ri)
            if not m.any():
                continue
            p50 = np.full(nm, np.nan)
            p90 = np.full(nm, np.nan)
            for mm in np.unique(mi_s[m]):
                x = tdays[m & (mi_s == mm)]
                if len(x) >= 5:
                    p50[mm], p90[mm] = np.percentile(x, [50, 90])
            mon[f"transit_days_p50.{c['code']}.{r['code']}"] = p50
            mon[f"transit_days_p90.{c['code']}.{r['code']}"] = p90
    # --- argent (euros, échelle entreprise)
    carrier = np.bincount(hd[S["handover"] >= 0], weights=S["cost"][S["handover"] >= 0], minlength=n)[:n] / sc
    C = W["costs"]
    key_i = res.world.seg_index.get("B2B-KEY", -1)
    exp_i = res.world.sl_index.get("EXPRESS", -1)
    late_key = inc & ~ok & (O["seg"] == key_i) & (dday < n)
    pen_rate = np.where(O["sl"] == exp_i, float(C.get("penalty_key_late_express_eur", 0)),
                        float(C.get("penalty_key_late_standard_eur", 0)))
    penalties = np.bincount(dday[late_key], weights=pen_rate[late_key], minlength=n)[:n] / sc
    revenue = np.bincount(O["day"][live], weights=O["fee"][live], minlength=n)[:n] / sc
    overtime_eur = ot_tot * wage * prem
    fixed = np.zeros(n)
    for fx in W["costs"].get("fixed", []):
        a = max(cal.day_of(fx["start"]), 0)
        if a < n:
            fixed[a:] += float(fx.get("eur_month", 0.0)) * 12.0 / 365.25
            fixed[a] += float(fx.get("one_time_eur", 0.0))
    # activités non modélisées heure par heure (stockage, services, refacturation ; personnel hors préparation,
    # sites, siège) : forfaits mensuels « équivalent entreprise entière », identiques dans tout contrefactuel
    per_day = 12.0 / 365.25
    revenue = revenue + float(C.get("fixed_revenue_eur_month", 0.0)) * per_day
    structure = np.full(n, float(C.get("structure_eur_month", 0.0)) * per_day)
    comps = {"labour": labour, "temps": temps_cost, "overtime": overtime_eur, "carrier": carrier,
             "penalties": penalties, "fixed": fixed, "structure": structure}
    total = np.zeros(n)
    for k, v in comps.items():
        put(f"cost_by_component.{k}", v)
        total += v
    put("cost_total", total)
    put("penalties", penalties)
    put("revenue", revenue)
    put("margin", revenue - total)
    dates = [str(d) for d in cal.dates[:n]]
    nmon = int(cal.month_index[n - 1]) + 1
    return {
        "dates": dates,
        "values": {k: _clean(v[:n]) for k, v in vals.items()},
        "months": cal.months[:nmon],
        "monthly": {k: _clean(v[:nmon]) for k, v in mon.items()},
    }


def _clean(a) -> list:
    a = np.asarray(a, dtype=float)
    return [None if not np.isfinite(x) else round(float(x), 4) for x in a]
