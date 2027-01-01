"""Moteur de simulation factice, déterministe, pour tester le pont simbridge sans arena.sim."""
from __future__ import annotations

import datetime as dt

LEVERS = [
    {"id": "staff_extra", "label": "Préparateurs supplémentaires", "type": "int", "default": 0, "min": 0, "max": 10, "unit": "ETP"},
    {"id": "premium_carrier", "label": "Transporteur premium", "type": "bool", "default": False},
    {"id": "priority", "label": "Règle de priorité", "type": "enum", "default": "fifo", "options": ["fifo", "express_first"]},
]
GAINS = {"D1": 3.0, "D2": 1.5, "D3": -1.0}
COSTS = {"D1": 20000.0, "D2": 5000.0, "D3": 0.0}


class FakeSim:
    def __init__(self):
        self.calls = {"simulate": 0, "evaluate": 0}

    def lab_models(self):
        return [{"id": "ecole", "label": "Entrepôt école", "scenario": "ecole"},
                {"id": "monde", "label": "Monde test", "scenario": "scenario-test", "requires_mission": "mission-test"}]

    def levers(self, profile, scenario):
        return LEVERS

    def simulate(self, profile, scenario, seed, start, end, overrides):
        self.calls["simulate"] += 1
        ov = overrides or {}
        d0, d1 = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
        dates = [(d0 + dt.timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]
        base = 0.85 + (seed % 7) / 1000
        otd = [min(1.0, base + 0.01 * ov.get("staff_extra", 0) + (0.02 if ov.get("premium_carrier") else 0) + 0.0001 * (i % 5)) for i in range(len(dates))]
        cost = [1000.0 + 150 * ov.get("staff_extra", 0) + (300 if ov.get("premium_carrier") else 0) for _ in dates]
        return {"dates": dates, "values": {"otd_true": otd, "cost_total": cost, "backlog_eod": {"WH-A": [10.0 for _ in dates]}}}

    def evaluate_decisions(self, profile, scenario, decisions, start, end):
        self.calls["evaluate"] += 1
        gain = sum(GAINS.get(d, 0.0) for d in decisions)
        cost = sum(COSTS.get(d, 0.0) for d in decisions)
        return {"baseline": {"otd": 0.86, "cost_eur_month": 100000.0, "penalties": 5000.0, "overtime_hours": 100.0},
                "scenario": {"otd": 0.86 + gain / 100, "cost_eur_month": 100000.0 + cost, "penalties": 5000.0 - 100 * gain,
                             "overtime_hours": 100.0 + (50 if "D1" in decisions else 0)}}
