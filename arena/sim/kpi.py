"""Mesures du taux de livraison à temps (OTD) selon plusieurs définitions, calculées en numpy.

Toutes les mesures sont **censurées** à une date d'observation : un événement postérieur n'existe pas
encore dans les systèmes. Trois définitions de référence :

- ``official`` : date = MAX des événements DELIVERED (doublons compris) ; mois de rattachement = mois de
  livraison ; commandes non livrées exclues (c'est la définition du tableau de bord) ;
- ``first_delivered_by_delivery_month`` : date = première livraison de chaque expédition (doublons
  neutralisés), même rattachement et mêmes exclusions que l'officielle ;
- ``first_delivered_by_promise_month_incl_open`` : rattachement au mois de la date promise ; une commande
  non livrée dont la date promise est dépassée compte comme en retard ; celles dont la promesse n'est pas
  échue sont exclues (recommandée).

Commandes annulées toujours exclues. Une commande scindée est livrée quand sa dernière expédition l'est.
"""
from __future__ import annotations

import numpy as np

DEFINITIONS = ("official", "first_delivered_by_delivery_month", "first_delivered_by_promise_month_incl_open")
TRUE_DEF = "first_delivered_by_promise_month_incl_open"
NEG = -1


def order_measures(res, cutoff_day: int | None = None, dedup_from_day: int | None = None) -> dict:
    """Dates de livraison vues à la date d'observation (minutes locales, -1 = pas d'événement visible)."""
    O, S = res.orders, res.shipments
    n = len(O["day"])
    c = (cutoff_day if cutoff_day is not None else res.n_days) * 1440
    if dedup_from_day is None:
        dd = res.params["world"].get("measurement", {}).get("official_dedup_from")
        dedup_from_day = res.cal.day_of(dd) if dd else None
    vis = S["is_delivered"] & (S["delivered"] < c)
    first_s = np.where(vis, S["delivered"], NEG)
    dup_vis = S["dup"] & (S["dup_ts"] < c)
    last_s = np.where(dup_vis, np.maximum(S["dup_ts"], first_s), first_s)
    if dedup_from_day is not None:
        last_s = np.where(vis & (S["delivered"] // 1440 >= dedup_from_day), first_s, last_s)
    off = np.full(n, NEG, dtype=np.int64)
    np.maximum.at(off, S["order"], last_s)
    fd_any = np.full(n, NEG, dtype=np.int64)
    np.maximum.at(fd_any, S["order"], first_s)
    undel = np.zeros(n, dtype=bool)
    np.logical_or.at(undel, S["order"], ~vis)
    fd_all = np.where(undel, NEG, fd_any)
    return {"official": off, "first_any": fd_any, "first_all": fd_all, "cutoff_day": c // 1440}


def otd_flags(res, meas: dict) -> dict:
    """Pour chaque définition : (inclus, à l'heure, jour de rattachement) par commande."""
    O = res.orders
    live = ~O["cancel"]
    prom = O["promise"]
    out = {}
    for name, arr in (("official", meas["official"]), ("first_delivered_by_delivery_month", meas["first_any"])):
        inc = live & (arr >= 0)
        dday = np.where(arr >= 0, arr // 1440, -1)
        out[name] = (inc, inc & (dday <= prom), dday)
    fa = meas["first_all"]
    cut = meas["cutoff_day"]
    delivered = fa >= 0
    dday = np.where(delivered, fa // 1440, -1)
    inc = live & (delivered | (prom < cut))
    out[TRUE_DEF] = (inc, inc & delivered & (dday <= prom), prom.copy())
    return out


def monthly(res, flags: dict, dims: dict | None = None, month_range: tuple[int, int] | None = None) -> dict:
    """Agrège par mois (et dimension) : {def: {"global": {mois: {otd_pct, n, on_time}}, "by_<dim>": {...}}}."""
    cal = res.cal
    months = cal.months
    if month_range is None:   # mois contenant au moins un jour simulé (la marge du calendrier est exclue)
        month_range = (0, int(cal.month_index[res.n_days - 1]) + 1)
    out = {}
    for name, (inc, ok, dday) in flags.items():
        dd = np.clip(dday, 0, cal.n_days - 1)
        mi = np.where(inc, cal.month_index[dd], -1)
        d = {"global": _agg(mi, ok, None, months, month_range)}
        for dn, (codes, labels) in (dims or {}).items():
            d[f"by_{dn}"] = {lab: _agg(np.where(codes == k, mi, -1), ok, None, months, month_range)
                             for k, lab in enumerate(labels)}
        out[name] = d
    return out


def _agg(mi, ok, _w, months, month_range):
    m = mi >= 0
    nm = len(months)
    n = np.bincount(mi[m], minlength=nm)
    k = np.bincount(mi[m], weights=ok[m].astype(float), minlength=nm)
    lo, hi = month_range if month_range else (0, nm)
    return {months[i]: {"otd_pct": round(100.0 * k[i] / n[i], 3), "n": int(n[i]), "on_time": int(k[i])}
            for i in range(lo, min(hi, nm)) if n[i] > 0}


def daily_rates(res, flags: dict, name: str, n_days: int) -> tuple[np.ndarray, np.ndarray]:
    inc, ok, dday = flags[name]
    m = inc & (dday >= 0) & (dday < n_days)
    n = np.bincount(dday[m], minlength=n_days)[:n_days]
    k = np.bincount(dday[m], weights=ok[m].astype(float), minlength=n_days)[:n_days]
    return n, k
