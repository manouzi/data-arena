"""Laboratoire : modèles disponibles, validation des leviers, exécution et comparaison à même seed, cache LRU."""
from __future__ import annotations

import json
import threading
from collections import OrderedDict
from typing import Any

from . import simbridge

# Registre par défaut, utilisé si arena.sim ne publie pas lab_models().
DEFAULT_MODELS = [
    {"id": "ecole", "label": "Entrepôt école", "scenario": "ecole",
     "description": "Petit entrepôt pédagogique pour éprouver goulots, délais et optimisation locale."},
    {"id": "orvane", "label": "Monde Orvane", "scenario": "orvane-otd", "requires_mission": "orvane-otd",
     "description": "Le modèle complet de la mission Orvane, ouvert après soumission de la mission."},
]
DEFAULT_SEED = 20260603
DEFAULT_WINDOW = ("2026-06-01", "2026-11-30")
MAX_SCENARIOS = 4


class LabError(ValueError):
    pass


class LRU:
    def __init__(self, size: int = 32):
        self.size = size
        self._d: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Any:
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                self.hits += 1
                return self._d[key]
            self.misses += 1
            return None

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._d[key] = value
            self._d.move_to_end(key)
            while len(self._d) > self.size:
                self._d.popitem(last=False)


class Lab:
    def __init__(self, profile: str, submitted_missions: callable):
        self.profile = profile
        self.submitted_missions = submitted_missions
        self.cache = LRU(32)

    def _registry(self) -> list[dict]:
        try:
            models = simbridge.lab_models()
        except simbridge.SimUnavailable:
            models = None
        return models or DEFAULT_MODELS

    def models(self) -> dict:
        done = self.submitted_missions()
        sim_ok = simbridge.available()
        out = []
        for m in self._registry():
            req = m.get("requires_mission")
            unlocked = not req or req in done
            entry = {k: m.get(k) for k in ("id", "label", "description", "requires_mission")}
            entry["available"] = unlocked and sim_ok
            entry["locked_reason"] = None if unlocked else "Soumettez d'abord la mission associée."
            if unlocked and sim_ok:
                try:
                    entry["levers"] = simbridge.levers(self.profile, m["scenario"])
                except Exception as e:
                    entry["available"] = False
                    entry["locked_reason"] = f"Leviers indisponibles : {e}"
            out.append(entry)
        return {"simulation_available": sim_ok, "models": out, "default_seed": DEFAULT_SEED,
                "default_window": {"start": DEFAULT_WINDOW[0], "end": DEFAULT_WINDOW[1]}}

    def _model(self, model_id: str) -> dict:
        m = next((x for x in self._registry() if x["id"] == model_id), None)
        if m is None:
            raise LabError(f"Modèle inconnu : {model_id}")
        req = m.get("requires_mission")
        if req and req not in self.submitted_missions():
            raise PermissionError("Ce modèle s'ouvre après soumission de la mission associée.")
        return m

    def validate_overrides(self, model: dict, overrides: dict | None) -> dict:
        if not overrides:
            return {}
        if not isinstance(overrides, dict):
            raise LabError("« overrides » doit être un objet {levier: valeur}.")
        levers = {lv["id"]: lv for lv in simbridge.levers(self.profile, model["scenario"])}
        clean = {}
        for k, v in overrides.items():
            lv = levers.get(k)
            if lv is None:
                raise LabError(f"Levier inconnu : {k}")
            t = lv.get("type")
            if t == "bool":
                if not isinstance(v, bool):
                    raise LabError(f"{k} : vrai/faux attendu.")
            elif t in ("int", "float"):
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    raise LabError(f"{k} : nombre attendu.")
                if t == "int" and int(v) != v:
                    raise LabError(f"{k} : entier attendu.")
                if lv.get("min") is not None and v < lv["min"] or lv.get("max") is not None and v > lv["max"]:
                    raise LabError(f"{k} : valeur hors bornes [{lv.get('min')}, {lv.get('max')}].")
            elif t == "enum":
                if v not in (lv.get("options") or []):
                    raise LabError(f"{k} : valeur parmi {lv.get('options')}.")
            clean[k] = v
        return clean

    def run(self, model_id: str, overrides: dict | None, seed: int | None, start: str | None, end: str | None) -> dict:
        model = self._model(model_id)
        ov = self.validate_overrides(model, overrides)
        seed = int(seed if seed is not None else DEFAULT_SEED)
        start, end = start or DEFAULT_WINDOW[0], end or DEFAULT_WINDOW[1]
        key = json.dumps([self.profile, model["scenario"], seed, start, end, ov], sort_keys=True)
        hit = self.cache.get(key)
        cached = hit is not None
        if hit is None:
            hit = to_jsonable(simbridge.simulate(self.profile, model["scenario"], seed, start, end, ov))
            self.cache.put(key, hit)
        return {"model": model_id, "seed": seed, "start": start, "end": end, "overrides": ov,
                "series": hit, "summary": summarize(hit), "cached": cached}

    def compare(self, model_id: str, scenarios: list[dict], seed: int | None, start: str | None, end: str | None,
                include_baseline: bool = True) -> dict:
        if not isinstance(scenarios, list) or not scenarios:
            raise LabError("« scenarios » : liste non vide attendue [{label, overrides}].")
        if len(scenarios) > MAX_SCENARIOS:
            raise LabError(f"Au plus {MAX_SCENARIOS} scénarios par comparaison.")
        seed = int(seed if seed is not None else DEFAULT_SEED)
        items = ([{"label": "Référence (aucun changement)", "overrides": {}}] if include_baseline else []) + scenarios
        results = []
        for i, sc in enumerate(items):
            if not isinstance(sc, dict):
                raise LabError("Chaque scénario est un objet {label, overrides}.")
            r = self.run(model_id, sc.get("overrides") or {}, seed, start, end)
            results.append({"label": sc.get("label") or f"Scénario {i}", **r})
        base = results[0]["summary"]
        for r in results:
            r["delta_vs_first"] = {k: (round(v - base[k], 6) if isinstance(v, (int, float)) and isinstance(base.get(k), (int, float)) else None)
                                   for k, v in r["summary"].items()}
        return {"model": model_id, "seed": seed, "same_seed": True, "results": results}


def summarize(series: Any) -> dict:
    """Moyenne de chaque série scalaire (valeurs numériques en liste) : base des deltas de comparaison."""
    out: dict[str, float] = {}
    values = series.get("values", series) if isinstance(series, dict) else {}

    def walk(prefix: str, v: Any) -> None:
        if isinstance(v, list) and v and all(isinstance(x, (int, float)) or x is None for x in v):
            xs = [float(x) for x in v if x is not None]
            if xs:
                out[prefix] = round(sum(xs) / len(xs), 6)
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else str(k), x)

    if isinstance(values, dict):
        for k, v in values.items():
            if k != "dates":
                walk(k, v)
    return out


def to_jsonable(v: Any) -> Any:
    """Convertit récursivement les tableaux et scalaires numpy, dates, etc. en types JSON."""
    import datetime as _dt
    import math
    if hasattr(v, "tolist") and not isinstance(v, (str, bytes)):
        v = v.tolist()
    if isinstance(v, dict):
        return {str(k): to_jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [to_jsonable(x) for x in v]
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.isoformat()
    if v is None or isinstance(v, (str, int, bool)):
        return v
    return str(v)
