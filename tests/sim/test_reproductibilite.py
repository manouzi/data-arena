"""Reproductibilité et nombres aléatoires communs (CRN)."""
import numpy as np

from arena.sim import kpi, logistics
from conftest import SEED


def test_meme_graine_meme_empreinte(cfg_demo):
    a = logistics.simulate(cfg_demo, seed=SEED, start="2026-01-01", end="2026-05-31", outputs="series")
    b = logistics.simulate(cfg_demo, seed=SEED, start="2026-01-01", end="2026-05-31", outputs="series")
    assert logistics.fingerprint(a) == logistics.fingerprint(b)


def test_graine_differente_empreinte_differente(cfg_demo):
    a = logistics.simulate(cfg_demo, seed=SEED, start="2026-04-01", end="2026-05-31", outputs="series")
    b = logistics.simulate(cfg_demo, seed=SEED + 1, start="2026-04-01", end="2026-05-31", outputs="series")
    assert logistics.fingerprint(a) != logistics.fingerprint(b)


def test_d6_ne_change_que_la_mesure(cfg_demo):
    """D6 (dédoublonnage du suivi) : le monde physique est identique, seul l'OTD officiel bouge."""
    d6 = next(d for d in cfg_demo.params["decisions"] if d["id"] == "D6")
    ov = dict(d6["overrides"]) | {"_effective_from": "2026-04-01"}
    a = logistics.simulate(cfg_demo, seed=SEED, start="2026-01-01", end="2026-05-31", outputs="series")
    b = logistics.simulate(cfg_demo, seed=SEED, start="2026-01-01", end="2026-05-31", overrides=ov, outputs="series")
    assert logistics.fingerprint(a) == logistics.fingerprint(b)
    va, vb = a.series["monthly"], b.series["monthly"]
    assert va["otd_true"] == vb["otd_true"]
    mo = a.series["months"].index("2026-05")
    assert vb["otd_official"][mo] > va["otd_official"][mo] + 1.0


def test_levier_inactif_avant_date_effet(cfg_demo):
    """Un levier daté ne modifie rien avant sa date d'effet (mêmes tirages)."""
    a = logistics.simulate(cfg_demo, seed=SEED, start="2026-01-01", end="2026-05-31", outputs="series")
    b = logistics.simulate(cfg_demo, seed=SEED, start="2026-01-01", end="2026-05-31",
                           overrides={"pickup_hours.WH-NOR": [12.5, 19, 21], "_effective_from": "2026-05-01"},
                           outputs="series")
    m = kpi.otd_flags(a, kpi.order_measures(a))[kpi.TRUE_DEF]
    n = kpi.otd_flags(b, kpi.order_measures(b))[kpi.TRUE_DEF]
    early = a.orders["promise"] < a.cal.day_of("2026-04-28")
    assert np.array_equal(m[1][early], n[1][early])
    assert not np.array_equal(m[1], n[1])


def test_engine_version(res_demo, tmp_path):
    import json
    assert logistics.ENGINE_VERSION
    cfg = logistics.load_config("demo", "ecole")
    r = logistics.simulate(cfg, start="2026-01-01", end="2026-02-28")
    t = logistics.write_truth(r, cfg, tmp_path / "truth.json", decisions_eval=False)
    assert json.loads((tmp_path / "truth.json").read_text())["engine_version"] == logistics.ENGINE_VERSION
    assert t["engine_version"] == logistics.ENGINE_VERSION
