"""Plausibilité de la file de préparation (entrepôt école) : loi de Little et saturation."""
import numpy as np
import pytest

from arena.sim import logistics


def _queue_stats(res, wi=0):
    O, H = res.orders, res.hr
    m = (O["wh"] == wi) & (O["picked"] >= 0)
    w = O["n_lines"][m].astype(float)
    wait_h = (O["picked"][m] - O["release"][m]) / 60.0
    W = float((w * wait_h).sum() / w.sum())
    T = res.n_days * 24
    lam = w.sum() / T
    L = float(H["hourly_backlog"][wi, :T].mean())
    cap, srv = H["hourly_cap"][wi, :T], H["hourly_served"][wi, :T]
    util = float(srv[cap > 0].sum() / cap[cap > 0].sum())
    return L, lam * W, W, util


@pytest.fixture(scope="module")
def sweep(cfg_ecole):
    out = {}
    for vm in (0.8, 1.0, 1.2, 1.3, 1.4):
        res = logistics.simulate(cfg_ecole, overrides={"volume_multiplier": vm}, outputs="series")
        out[vm] = _queue_stats(res)
    return out


def test_loi_de_little(sweep):
    """En régime stable, en-cours moyen ≈ débit × délai moyen (écart dû à l'échantillonnage horaire)."""
    for vm, (L, lamW, _, util) in sweep.items():
        if util < 0.95:
            assert L / lamW == pytest.approx(1.0, abs=0.12), vm


def test_attente_non_lineaire_pres_de_la_saturation(sweep):
    utils = [sweep[v][3] for v in sorted(sweep)]
    waits = [sweep[v][2] for v in sorted(sweep)]
    assert all(np.diff(utils) > 0) and all(np.diff(waits) > 0)
    # de 0,8 à 1,0 de volume : +25 % de charge ; de 1,3 à 1,4 : +8 % de charge mais attente multipliée
    assert waits[1] / waits[0] < 1.6
    assert waits[4] / waits[3] > 3.0
    assert sweep[1.4][3] > 0.97


def test_ecole_sans_cause_cachee(cfg_ecole):
    P = cfg_ecole.params
    assert P["causes"] == [] and P["red_herrings"] == []
    assert len(P["world"]["warehouses"]) <= 2
