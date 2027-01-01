"""Convention d'attribution : Shapley sur C1–C3, somme exacte ; C4 = officiel − réel (mesure)."""
import itertools

import pytest

from arena.sim import truth
from conftest import SEED


def test_shapley_jeu_jouet():
    v = {frozenset(): 0.0, frozenset("a"): 1.0, frozenset("b"): 2.0, frozenset("ab"): 6.0}
    phi = truth.shapley(v, ["a", "b"])
    assert phi["a"] == pytest.approx(2.5) and phi["b"] == pytest.approx(3.5)
    assert sum(phi.values()) == pytest.approx(v[frozenset("ab")] - v[frozenset()])


@pytest.fixture(scope="module")
def contrib(cfg_demo):
    return truth.cause_contributions(cfg_demo, SEED, "2025-01-01", "2026-05-31")


def test_somme_exacte(contrib):
    ops = [c for c in contrib if not c.startswith("_") and c != "tracking_duplicates"]
    for mo in ("2026-03", "2026-04", "2026-05"):
        s = sum(contrib[c]["shapley"][mo] for c in ops)
        gap = contrib["_all"][mo] - contrib["_none"][mo]
        assert s == pytest.approx(gap, abs=0.005), mo


def test_ordres_de_grandeur(contrib):
    mo = "2026-05"
    assert -4.0 < contrib["cutoff_capacity"]["shapley"][mo] < -1.0
    assert -7.0 < contrib["express_mix"]["shapley"][mo] < -3.5
    assert -2.5 < contrib["carrier_switch_htr"]["shapley"][mo] < -0.8
    assert -3.0 < contrib["tracking_duplicates"]["shapley"][mo] < -1.5
    for c in ("cutoff_capacity", "express_mix", "carrier_switch_htr"):
        assert contrib[c]["shapley"]["2025-10"] == 0.0
