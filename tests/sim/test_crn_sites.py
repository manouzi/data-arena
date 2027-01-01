"""Nombres aléatoires communs entre sites : un levier d'effectif d'un site ne touche pas les autres sites."""
import numpy as np

from arena.sim import logistics


def _site_series(res, code):
    v = res.series["values"]
    return {k: v[k] for k in v if k.endswith("." + code) or f".{code}." in k}


def test_effectif_d_un_site_ne_change_pas_l_autre(cfg_ecole):
    a = logistics.simulate(cfg_ecole, outputs="series")
    for lev, val in (("headcount.WH-A.MATIN", 24), ("headcount.WH-A.MATIN", 40), ("headcount.WH-A.SOIR", 4)):
        b = logistics.simulate(cfg_ecole, overrides={lev: val}, outputs="series")
        sa, sb = _site_series(a, "WH-B"), _site_series(b, "WH-B")
        assert sa and sa.keys() == sb.keys()
        for k in sa:
            assert np.array_equal(np.array(sa[k], dtype=float), np.array(sb[k], dtype=float), equal_nan=True), (lev, k)
        # l'autre site change bien
        assert a.series["values"]["present_headcount.WH-A.MATIN"] != b.series["values"]["present_headcount.WH-A.MATIN"] \
            or a.series["values"]["present_headcount.WH-A.SOIR"] != b.series["values"]["present_headcount.WH-A.SOIR"]


def test_memes_absents_quand_l_effectif_augmente(cfg_ecole):
    """Ajouter des postes à une équipe ne modifie pas le sort des postes existants (même taux d'absence)."""
    a = logistics.simulate(cfg_ecole, overrides={"fatigue_gain": 0.0}, outputs="series")
    b = logistics.simulate(cfg_ecole, overrides={"fatigue_gain": 0.0, "headcount.WH-A.SOIR": 16}, outputs="series")
    k = ("WH-A", "SOIR")
    n = 0
    for sa, sb in zip(a.hr["absent_slots"][k], b.hr["absent_slots"][k]):
        if sa is None or sb is None:
            continue
        assert set(sa.tolist()) <= set(sb.tolist())
        n += 1
    assert n > 50
