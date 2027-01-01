"""Interface en ligne de commande du moteur.

    uv run python -m arena.sim generate --profile demo --seed 20260603 --out data/demo
    uv run python -m arena.sim series --profile demo --months 6          # mesure du mode « series »
    uv run python -m arena.sim evaluate --profile demo D1 D5 D6          # contrefactuel des décisions
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

from . import logistics
from .engine import ENGINE_VERSION


def _rss_mib() -> float:
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    except Exception:  # noqa: BLE001
        return float("nan")


def cmd_generate(a) -> int:
    t0 = time.perf_counter()
    out = Path(a.out or f"data/{a.profile}")
    out.mkdir(parents=True, exist_ok=True)
    cfg = logistics.load_config(a.profile, a.scenario)
    res = logistics.simulate(cfg, seed=a.seed, outputs="tables")
    t_sim = time.perf_counter()
    info = logistics.write_duckdb(res, out / "arena.duckdb")
    t_db = time.perf_counter()
    truth = None
    if not a.no_truth:
        truth = logistics.write_truth(res, cfg, out / "truth.json", seeds_eval=a.eval_seeds, decisions_eval=a.with_decisions,
                                      cache_dir=(out / "cache") if a.with_decisions else None)
    t_tr = time.perf_counter()
    manifest = {
        "engine_version": ENGINE_VERSION, "profile": a.profile, "scale": cfg.scale, "scenario": cfg.scenario, "seed": a.seed,
        "period": {"start": res.start, "end": res.end}, "fingerprint": logistics.fingerprint(res),
        "timings_s": {"simulate": round(t_sim - t0, 2), "duckdb": round(t_db - t_sim, 2), "truth": round(t_tr - t_db, 2),
                      "total": round(t_tr - t0, 2), "engine_detail": {k: round(v, 3) for k, v in res.timings.items()}},
        "volumes": {"orders": int(len(res.orders["day"])), "orders_per_day": round(len(res.orders["day"]) / res.n_days, 1),
                    "tables": info["rows"]},
        "duckdb_bytes": info["bytes"], "duckdb_mib": round(info["bytes"] / 2**20, 1),
        "peak_rss_mib": round(_rss_mib(), 0), "python": platform.python_version(), "cpu_count": os.cpu_count(),
        "files": ["arena.duckdb"] + ([] if a.no_truth else ["truth.json"]),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in ("profile", "timings_s", "volumes", "duckdb_mib", "peak_rss_mib")}, ensure_ascii=False, indent=1))
    # Aucune valeur de vérité n'est affichée : la commande est lancée par le joueur (bin/arena start).
    # Les valeurs de calibrage se lisent dans truth.json (scellé) ou via les tests de tests/sim.
    return 0


def cmd_series(a) -> int:
    cfg = logistics.load_config(a.profile, a.scenario)
    import datetime as dt
    start = dt.date(2026, 1, 1)
    end = (start + dt.timedelta(days=int(a.months * 30.44))).isoformat()
    t0 = time.perf_counter()
    res = logistics.simulate(cfg, seed=a.seed, start=str(start), end=end, outputs="series")
    t1 = time.perf_counter()
    print(json.dumps({"seconds": round(t1 - t0, 3), "days": len(res.series["dates"]), "keys": len(res.series["values"])}))
    return 0


def cmd_evaluate(a) -> int:
    cfg = logistics.load_config(a.profile, a.scenario)
    from . import cache_dir
    r = logistics.evaluate_decisions(cfg, a.decisions, seed=a.seed, n_seeds=a.seeds, cache_dir=cache_dir(a.profile))
    print(json.dumps({k: r[k] for k in ("decisions", "metrics", "delta", "within_budget", "seconds") if k in r}, ensure_ascii=False, indent=1))
    return 0


def cmd_warm_cache(a) -> int:
    """Précalcule en cache disque la référence et les combinaisons de référence (à lancer en tâche de fond)."""
    from . import cache_dir, truth
    t0 = time.perf_counter()
    cfg = logistics.load_config("demo", a.scenario)
    sets = [list(rc["decisions"]) for rc in cfg.params.get("reference_combinations", [])]
    if a.singles:
        sets += [[d["id"]] for d in cfg.params.get("decisions", [])]
    for ids in sets:
        truth.evaluate_decisions(cfg, ids, n_seeds=a.seeds, cache_dir=cache_dir(a.profile))
    print(json.dumps({"sets": len(sets), "seconds": round(time.perf_counter() - t0, 1)}))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m arena.sim", description="Moteur de simulation de Data Arena")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="génère arena.duckdb, truth.json et manifest.json")
    g.add_argument("--profile", default="demo")
    g.add_argument("--scenario", default="orvane-otd")
    g.add_argument("--seed", type=int, default=logistics.DEFAULT_SEED)
    g.add_argument("--out", default=None)
    g.add_argument("--no-truth", action="store_true")
    g.add_argument("--with-decisions", action="store_true",
                   help="précalcule aussi l'évaluation des décisions (lent ; sinon calcul à la demande avec cache disque)")
    g.add_argument("--no-decisions", action="store_true", help="(par défaut ; conservé pour compatibilité)")
    g.add_argument("--eval-seeds", type=int, default=20)
    g.set_defaults(fn=cmd_generate)
    s = sub.add_parser("series", help="mesure le mode series")
    s.add_argument("--profile", default="demo")
    s.add_argument("--scenario", default="ecole")
    s.add_argument("--seed", type=int, default=logistics.DEFAULT_SEED)
    s.add_argument("--months", type=float, default=6)
    s.set_defaults(fn=cmd_series)
    e = sub.add_parser("evaluate", help="évalue des décisions par contrefactuel")
    e.add_argument("decisions", nargs="*")
    e.add_argument("--profile", default="demo")
    e.add_argument("--scenario", default="orvane-otd")
    e.add_argument("--seed", type=int, default=logistics.DEFAULT_SEED)
    e.add_argument("--seeds", type=int, default=20)
    e.set_defaults(fn=cmd_evaluate)
    w = sub.add_parser("warm-cache", help="précalcule le cache des contrefactuels de décisions")
    w.add_argument("--profile", default="demo", help="profil dont le dossier data/<profil>/cache reçoit le cache")
    w.add_argument("--scenario", default="orvane-otd")
    w.add_argument("--seeds", type=int, default=20)
    w.add_argument("--singles", action="store_true", help="aussi chaque décision seule")
    w.set_defaults(fn=cmd_warm_cache)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
