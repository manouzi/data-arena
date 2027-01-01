"""Pont unique entre le produit et le moteur de simulation ``arena.sim`` (Agent 1).

Pourquoi un pont : l'API ne dépend pas des détails du moteur, se lance même s'il est absent
(repli explicite : ``SimUnavailable`` → HTTP 503 avec un message clair), et les tests
peuvent injecter un moteur factice (``set_backend``).

Interface attendue côté ``arena.sim`` (import paresseux, première trouvée) :

- ``arena.sim.logistics.load_config(profile=..., scenario=...)``
- ``arena.sim.logistics.levers(cfg)`` → liste de leviers ``{id, label, type, default, min, max, options, unit, ...}``
- ``arena.sim.logistics.simulate(cfg, seed=, start=, end=, overrides=, outputs="series")`` → ``{"dates": [...], "values": {...}}``
- ``arena.sim.evaluate_decisions(...)`` ou ``arena.sim.logistics.evaluate_decisions(...)`` :
  appelée avec ``profile=, scenario=, decisions=[ids], start=, end=`` ; doit renvoyer un dict
  ``{"baseline": {métrique: valeur}, "scenario": {métrique: valeur}, ...}`` ; une valeur peut être une distribution
  ``{"median", "p10", "p90"}`` (paramètre facultatif ``seeds`` transmis si la fonction l'accepte) (``with_decisions`` accepté
  à la place de ``scenario``). Métriques lues : ``otd`` (en points de % ou fraction), ``cost_eur_month``
  (ou ``cost_total``), ``penalties``, ``overtime_hours``.
- facultatif : ``arena.sim.logistics.lab_models()`` → ``[{id, label, scenario, requires_mission?}]``.
"""
from __future__ import annotations

import importlib
import inspect
import threading
from typing import Any, Protocol


class SimUnavailable(RuntimeError):
    pass


class SimBackend(Protocol):  # pragma: no cover - documentation de l'interface
    def lab_models(self) -> list[dict] | None: ...
    def levers(self, profile: str, scenario: str) -> list[dict]: ...
    def simulate(self, profile: str, scenario: str, seed: int, start: str, end: str, overrides: dict | None) -> dict: ...
    def evaluate_decisions(self, profile: str, scenario: str, decisions: list[str], start: str, end: str) -> dict: ...


class RealBackend:
    """Adaptateur vers ``arena.sim`` (import paresseux)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mod: Any = None
        self._cfg_cache: dict[tuple[str, str], Any] = {}

    def _logistics(self):
        with self._lock:
            if self._mod is None:
                try:
                    self._mod = importlib.import_module("arena.sim.logistics")
                except Exception as e:  # ImportError ou erreur du module
                    raise SimUnavailable(
                        "Le moteur de simulation (arena.sim) n'est pas disponible dans cette installation : "
                        f"{type(e).__name__}: {e}"
                    ) from None
            return self._mod

    def _cfg(self, profile: str, scenario: str):
        key = (profile, scenario)
        if key not in self._cfg_cache:
            self._cfg_cache[key] = self._logistics().load_config(profile=profile, scenario=scenario)
        return self._cfg_cache[key]

    def lab_models(self) -> list[dict] | None:
        mod = self._logistics()
        fn = getattr(mod, "lab_models", None)
        return list(fn()) if callable(fn) else None

    def levers(self, profile: str, scenario: str) -> list[dict]:
        return list(self._logistics().levers(self._cfg(profile, scenario)))

    def simulate(self, profile, scenario, seed, start, end, overrides):
        mod = self._logistics()
        res = mod.simulate(self._cfg(profile, scenario), seed=seed, start=start, end=end,
                           overrides=overrides or None, outputs="series")
        # arena.sim renvoie un objet SimResult : ses agrégats {dates, values, months, monthly} sont dans .series
        # (ou via logistics.series(res)). Sans cette conversion, l'API sérialisait la représentation texte de l'objet.
        if not isinstance(res, dict):
            fn = getattr(mod, "series", None)
            res = fn(res) if callable(fn) else getattr(res, "series", res)
        return res

    def evaluate_decisions(self, profile, scenario, decisions, start, end, seeds=None):
        fn = None
        try:
            fn = getattr(importlib.import_module("arena.sim"), "evaluate_decisions", None)
        except Exception:
            fn = None
        if not callable(fn):
            fn = getattr(self._logistics(), "evaluate_decisions", None)
        if not callable(fn):
            raise SimUnavailable("arena.sim ne fournit pas evaluate_decisions.")
        try:
            params = inspect.signature(fn).parameters
        except (TypeError, ValueError):
            params = {}
        if "cfg" in params and "selected_ids" in params:
            # signature effective d'arena.sim (Agent 1) : evaluate_decisions(cfg, selected_ids, seeds=, profile=)
            # La période évaluée (juin–août) est lue dans la configuration du scénario.
            kw2: dict = {}
            if seeds is not None and "seeds" in params:
                kw2["seeds"] = list(seeds)
            if "profile" in params:
                kw2["profile"] = profile
            return _adapt_sim_eval(fn(self._cfg(profile, scenario), list(decisions), **kw2))
        kw = dict(profile=profile, scenario=scenario, decisions=list(decisions), start=start, end=end)
        if seeds is not None:
            try:
                if "seeds" in inspect.signature(fn).parameters:
                    kw["seeds"] = list(seeds)
            except (TypeError, ValueError):
                pass
        return fn(**kw)


def _adapt_sim_eval(res: Any) -> Any:
    """arena.sim renvoie {baseline, metrics, delta} (médiane et p10–p90 par indicateur) : on expose ``metrics`` sous le
    nom attendu par l'évaluation (``scenario``) et le surcoût budgétaire apparié sous ``extra_cost_eur_month``."""
    if not isinstance(res, dict) or "metrics" not in res or "scenario" in res:
        return res
    out = dict(res)
    out["scenario"] = res["metrics"]
    bc = (res["metrics"] or {}).get("budget_cost_eur_month")
    if isinstance(bc, dict) and isinstance(bc.get("median"), (int, float)):
        out["extra_cost_eur_month"] = float(bc["median"])
    return out


_backend: Any = RealBackend()


def set_backend(backend: Any | None) -> None:
    """Injecte un moteur (tests) ; ``None`` rétablit l'adaptateur réel."""
    global _backend
    _backend = backend if backend is not None else RealBackend()


def get_backend() -> Any:
    return _backend


def available() -> bool:
    try:
        b = get_backend()
        if isinstance(b, RealBackend):
            b._logistics()
            return True
        probe = getattr(b, "available", None)
        return bool(probe()) if callable(probe) else True
    except SimUnavailable:
        return False


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except SimUnavailable:
        raise
    except (ImportError, AttributeError, NotImplementedError) as e:
        raise SimUnavailable(f"Moteur de simulation incomplet : {type(e).__name__}: {e}") from None


def lab_models() -> list[dict] | None:
    return _wrap(get_backend().lab_models)


def levers(profile: str, scenario: str) -> list[dict]:
    return _wrap(get_backend().levers, profile, scenario)


def simulate(profile: str, scenario: str, seed: int, start: str, end: str, overrides: dict | None) -> dict:
    return _wrap(get_backend().simulate, profile, scenario, seed, start, end, overrides)


def evaluate_decisions(profile: str, scenario: str, decisions: list[str], start: str, end: str,
                       seeds: list[int] | None = None) -> dict:
    """Contrefactuel des décisions. Avec ``seeds``, le moteur peut renvoyer pour chaque indicateur
    ``{"median", "p10", "p90"}`` et la référence « ne rien faire » appariée (mêmes graines) : les deux sont exposés."""
    b = get_backend()
    if seeds is not None:
        try:
            if "seeds" in inspect.signature(b.evaluate_decisions).parameters:
                return _wrap(b.evaluate_decisions, profile, scenario, decisions, start, end, seeds=seeds)
        except (TypeError, ValueError):
            pass
    return _wrap(b.evaluate_decisions, profile, scenario, decisions, start, end)


def engine_version(data_dir) -> str | None:
    """Version du moteur qui a produit les données (``data/<profil>/manifest.json`` : ``engine_version``)."""
    import json
    from pathlib import Path
    p = Path(data_dir) / "manifest.json"
    try:
        v = json.loads(p.read_text(encoding="utf-8")).get("engine_version")
        return str(v) if v is not None else None
    except (OSError, ValueError, AttributeError):
        return None
