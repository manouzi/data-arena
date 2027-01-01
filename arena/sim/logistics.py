"""API publique du moteur logistique (CONTRACTS §3).

    from arena.sim import logistics
    cfg = logistics.load_config(profile="demo", scenario="orvane-otd")
    res = logistics.simulate(cfg, seed=20260603, start="2025-01-01", end="2026-05-31", overrides=None, outputs="tables")
    logistics.write_duckdb(res, "data/demo/arena.duckdb")
    logistics.write_truth(res, cfg, "data/demo/truth.json")
    logistics.levers(cfg)
    logistics.evaluate_decisions(cfg, ["D1", "D5"], seed=20260603)
"""
from __future__ import annotations

import hashlib

import numpy as np

from . import engine, params, series as _series
from .engine import ENGINE_VERSION  # noqa: F401
from .params import Config, PROFILES  # noqa: F401

DEFAULT_SEED = 20260603


def load_config(profile: str = "demo", scenario: str = "orvane-otd", scale: float | None = None) -> Config:
    return params.load_config(profile, scenario, scale)


def levers(cfg: Config) -> list[dict]:
    return params.levers(cfg)


def simulate(cfg: Config, seed: int = DEFAULT_SEED, start: str | None = None, end: str | None = None,
             overrides: dict | None = None, outputs: str = "tables"):
    """Simule le monde. ``outputs="series"`` : agrégats seuls (rapide) ; ``"tables"`` : tout pour l'écriture DuckDB."""
    if outputs not in ("tables", "series"):
        raise ValueError("outputs doit valoir 'tables' ou 'series'")
    per = cfg.params.get("period", {})
    start = start or per.get("start", "2025-01-01")
    end = end or per.get("end", "2026-05-31")
    P = params.resolve(cfg, overrides, start)
    res = engine.simulate(cfg, P, int(seed), start, end, overrides, outputs)
    if outputs == "series":
        res.series = _series.compute(res)
    return res


def series(res) -> dict:
    if res.series is None:
        res.series = _series.compute(res)
    return res.series


def write_duckdb(res, path) -> dict:
    from . import tables
    info = tables.write(res, path)
    res.db_info = info
    return info


def write_truth(res, cfg: Config, path, **kw) -> dict:
    from . import truth
    return truth.write(res, cfg, path, **kw)


def evaluate_decisions(cfg: Config, selected_ids: list[str], seed: int = DEFAULT_SEED, seeds: list[int] | None = None, **kw) -> dict:
    from . import truth
    return truth.evaluate_decisions(cfg, selected_ids, seed=seed, seeds=seeds, **kw)


def fingerprint(res) -> str:
    """Empreinte des « octets logiques » : tableaux triés des commandes, expéditions et effectifs."""
    h = hashlib.sha256()
    O, S = res.orders, res.shipments
    for k in ("day", "seg", "cust", "wh", "sl", "created", "promise", "cancel", "release", "picked", "n_lines", "carrier"):
        h.update(np.ascontiguousarray(O[k]).tobytes())
    for k in ("order", "handover", "delivered", "dup", "dup_ts", "cost"):
        h.update(np.ascontiguousarray(S[k]).tobytes())
    for k in sorted(res.hr["present"]):
        h.update(np.ascontiguousarray(res.hr["present"][k]).tobytes())
    return h.hexdigest()
