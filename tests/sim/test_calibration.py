"""Calibration du scénario scellé (profil demo, graine de référence) : ordres de grandeur attendus."""
import numpy as np
import pytest

from arena.sim import kpi, logistics, truth
from conftest import SEED


@pytest.fixture(scope="module")
def otd(res_demo):
    m = kpi.monthly(res_demo, kpi.otd_flags(res_demo, kpi.order_measures(res_demo)))
    return {d: {mo: v["otd_pct"] for mo, v in m[d]["global"].items()} for d in kpi.DEFINITIONS}


def test_2025_stable(otd):
    v = [otd["official"][f"2025-{k:02d}"] for k in range(1, 11)]
    assert 92.5 < np.mean(v) < 95.0
    assert min(v) > 91.5


def test_creux_du_pic_q4_2025(otd):
    oct_, nov, dec = (otd["official"][m] for m in ("2025-10", "2025-11", "2025-12"))
    assert dec < nov < oct_ - 1.5
    assert 82.0 < dec < 89.0


def test_mai_2026(otd):
    assert 79.0 <= otd["official"]["2026-05"] <= 82.0
    assert 82.0 <= otd[kpi.TRUE_DEF]["2026-05"] <= 84.5
    gap = otd[kpi.TRUE_DEF]["2026-05"] - otd["official"]["2026-05"]
    assert 1.5 < gap < 3.5


def test_trois_definitions_distinctes(otd):
    mo = "2026-04"
    vals = [otd[d][mo] for d in kpi.DEFINITIONS]
    assert len({round(x, 1) for x in vals}) == 3


def test_fausses_pistes_transitoires(cfg_demo, res_demo):
    rh = {r["id"]: r for r in truth.red_herrings(cfg_demo, SEED, "2025-01-01", "2026-05-31", res_demo)}
    assert set(rh) == {"rh_wh_sud_manager", "rh_storm_littoral", "rh_wms_est_upgrade",
                       "rh_returns_small_appliances", "rh_stockouts_jan", "rh_peak_2025"}
    for k in ("rh_storm_littoral", "rh_wms_est_upgrade", "rh_stockouts_jan", "rh_returns_small_appliances"):
        assert rh[k]["transient"], k
        assert abs(rh[k]["effect_true_pts"]["2026-05"]) < 0.5, k
    assert rh["rh_storm_littoral"]["peak_effect_true_pts"] < -0.5


def test_evaluation_appariee(cfg_demo):
    r = logistics.evaluate_decisions(cfg_demo, ["D6"], n_seeds=3, workers=1)
    assert r["delta"]["otd_true"]["median"] == pytest.approx(0.0, abs=1e-9)
    assert r["delta"]["otd_official"]["median"] > 1.0
    assert {"median", "p10", "p90"} <= set(r["metrics"]["otd_true"])
    assert r["baseline"]["otd_true"]["median"] > 0


def _margin_pct(res, prefix):
    s = logistics.series(res)
    idx = [i for i, m in enumerate(s["months"]) if m.startswith(prefix)]
    rev = sum(s["monthly"]["revenue"][i] for i in idx)
    cost = sum(s["monthly"]["cost_total"][i] for i in idx)
    return 100.0 * (rev - cost) / rev, rev


def test_economie_plausible(res_demo, cfg_ecole):
    """Marge opérationnelle 2025 de quelques pourcents, chiffre d'affaires « entreprise entière » ≈ 118 M€."""
    m, rev = _margin_pct(res_demo, "2025")
    assert 2.0 < m < 7.0
    assert 105e6 < rev < 130e6
    e = logistics.simulate(cfg_ecole, outputs="series")
    me, _ = _margin_pct(e, "2026")
    assert 1.0 < me < 8.0


def test_economie_independante_du_profil(cfg_demo):
    """Les montants sont exprimés à l'échelle de l'entreprise : même ordre de grandeur quel que soit le profil."""
    a = logistics.simulate(cfg_demo, start="2025-03-01", end="2025-05-31", outputs="series")
    b = logistics.simulate(logistics.load_config("normal", "orvane-otd"), start="2025-03-01", end="2025-05-31", outputs="series")
    ra, rb = sum(a.series["monthly"]["revenue"]), sum(b.series["monthly"]["revenue"])
    ca, cb = sum(a.series["monthly"]["cost_total"]), sum(b.series["monthly"]["cost_total"])
    assert ra == pytest.approx(rb, rel=0.02) and ca == pytest.approx(cb, rel=0.02)
