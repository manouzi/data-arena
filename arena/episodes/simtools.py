"""Accès au moteur « école » pour les épisodes fondés sur des séries (goulot, loi de Little, prédire puis simuler).

Passe par ``arena.engine.simbridge`` (seul point de contact du produit avec ``arena.sim``). Le scénario est toujours
``ecole`` (aucune cause cachée) ; le profil ``demo`` suffit (les taux d'utilisation ne dépendent pas du profil).
"""
from __future__ import annotations

import datetime as _dt
from typing import Any

from arena.engine import simbridge

SCENARIO = "ecole"
PROFILE = "demo"
TEAMS = [("WH-A", "MATIN"), ("WH-A", "SOIR"), ("WH-B", "MATIN"), ("WH-B", "SOIR")]
SITE_LABEL = {"WH-A": "entrepôt A", "WH-B": "entrepôt B"}
TEAM_LABEL = {"MATIN": "matin", "SOIR": "soir"}


def simulate(seed: int, start: str, end: str, overrides: dict | None) -> dict:
    res = simbridge.simulate(PROFILE, SCENARIO, int(seed), start, end, overrides or None)
    if not isinstance(res, dict) or "values" not in res:
        raise simbridge.SimUnavailable("Le moteur de simulation n'a pas renvoyé de séries.")
    return res


def mean(v: list, a: int = 0, b: int | None = None) -> float:
    xs = [x for x in v[a:b] if x is not None]
    return sum(xs) / len(xs) if xs else 0.0


def util(series: dict, site: str, team: str, a: int = 0, b: int | None = None) -> float:
    """Utilisation moyenne d'une équipe (jours où elle travaille)."""
    return mean(series["values"][f"utilization.{site}.{team}"], a, b)


def rnd(v: list, d: int = 2) -> list:
    return [None if x is None else round(float(x), d) for x in v]


def monday_between(r, first: str, last: str) -> _dt.date:
    a, b = _dt.date.fromisoformat(first), _dt.date.fromisoformat(last)
    a += _dt.timedelta(days=(7 - a.weekday()) % 7)
    weeks = max(0, (b - a).days // 7)
    return a + _dt.timedelta(days=7 * r.randint(0, weeks))


def window(start: _dt.date, days: int) -> tuple[str, str]:
    return start.isoformat(), (start + _dt.timedelta(days=days - 1)).isoformat()


def panel(title: str, unit: str, dates: list, series: list[tuple[str, list]], note: str | None = None, digits: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"title": title, "unit": unit, "series": [{"label": lab, "values": rnd(v)} for lab, v in series]}
    if note:
        out["note"] = note
    if digits is not None:
        out["digits"] = digits
    return out
