"""Moteur de simulation causal de Data Arena (``from arena.sim import logistics``)."""
from __future__ import annotations

import os
from pathlib import Path

from .engine import ENGINE_VERSION  # noqa: F401

_ROOT = Path(__file__).resolve().parents[2]


def cache_dir(profile: str) -> Path:
    """Dossier du cache disque des contrefactuels : ``$ARENA_DATA_DIR/<profil>/cache`` (défaut ``data/<profil>/cache``)."""
    base = Path(os.environ.get("ARENA_DATA_DIR") or (_ROOT / "data"))
    return base / profile / "cache"


def evaluate_decisions(profile: str = "demo", scenario: str = "orvane-otd", decisions=(), start: str | None = None,
                       end: str | None = None, seeds=None, eval_profile: str | None = None, use_cache: bool = True) -> dict:
    """Point d'entrée de l'API (arena/engine/simbridge.py) : évaluation à la demande des décisions, avec cache disque.

    ``start``/``end`` : fenêtre d'évaluation (défaut : ``evaluation_period`` du scénario). ``seeds`` : liste de graines
    ou nombre de graines (défaut 20). Le contrefactuel est calculé à l'échelle ``eval_profile`` (défaut ``demo``, ou
    ``$ARENA_EVAL_PROFILE``) : les écarts relatifs ne dépendent pas de l'échelle, le bruit est couvert par les graines.
    Le résultat contient aussi les clés lues par l'évaluateur : ``otd_gain_pts`` (médiane appariée de l'écart d'OTD
    réel), ``extra_cost_eur_month`` (coût budgétaire médian), ``scenario`` et ``baseline`` (médiane, p10, p90).
    """
    from . import logistics, truth
    ep = eval_profile or os.environ.get("ARENA_EVAL_PROFILE") or "demo"
    cfg = logistics.load_config(ep, scenario)
    kw = {}
    if isinstance(seeds, int) and not isinstance(seeds, bool):
        kw["n_seeds"] = int(seeds)
    elif seeds:
        kw["seeds"] = [int(x) for x in seeds]
    win = None
    if start or end:
        ev = cfg.params.get("evaluation_period", {"start": "2026-06-01", "end": "2026-08-31"})
        win = (start or ev["start"], end or ev["end"])
    r = truth.evaluate_decisions(cfg, list(decisions), profile=ep, window=win,
                                 cache_dir=cache_dir(profile) if use_cache else None, **kw)
    alias = {"cost_total_eur_month": "cost_eur_month", "penalties_eur_month": "penalties"}
    scen = dict(r["metrics"])
    base = dict(r["baseline"])
    for src, dst in alias.items():
        if src in scen:
            scen[dst] = scen[src]
            base[dst] = base[src]
    r["scenario"] = scen
    r["baseline"] = base
    r["otd_gain_pts"] = (r["delta"].get("otd_true") or {}).get("median")
    r["extra_cost_eur_month"] = (r["metrics"].get("budget_cost_eur_month") or {}).get("median")
    r["bands"] = {k: {"baseline": base.get(k), "scenario": scen.get(k), "delta": r["delta"].get(k)} for k in r["delta"]}
    return r
