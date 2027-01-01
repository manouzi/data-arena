"""Exactitude des réponses : pour chaque type et 30 graines, la réponse du générateur est recalculée par une méthode
indépendante (SQL écrit ici pour les types à base de données ; nouvelle simulation directe par ``arena.sim`` pour les
types à séries), et l'instance est vérifiée soluble avec les seules données publiques.
"""
from __future__ import annotations

import datetime as _dt
from collections import Counter

import duckdb
import pytest

from arena.episodes import composition, confusion, goulot, kpi, little, predire
from arena.episodes.base import write_duckdb

SEEDS = range(30)


def _db(tmp_path, inst):
    p = tmp_path / f"{inst.type}-{inst.seed}.duckdb"
    write_duckdb(p, inst.tables)
    return duckdb.connect(str(p), read_only=True)


def _sim(meta_seed, start, end, overrides):
    from arena.sim import logistics
    cfg = logistics.load_config(profile="demo", scenario="ecole")
    return logistics.simulate(cfg, seed=meta_seed, start=start, end=end, overrides=overrides, outputs="series").series


def _mean(v, a=0, b=None):
    xs = [x for x in v[a:b] if x is not None]
    return sum(xs) / len(xs)


# -- (a) KPI douteux ------------------------------------------------------------------------------

REF_48H = """
WITH first_resolution AS (
    SELECT ticket_id, MIN(horodatage) AS ts
    FROM historique_statuts WHERE statut = 'RESOLU' GROUP BY ticket_id
), perimetre AS (
    SELECT t.ticket_id, t.ouvert_le
    FROM tickets t
    WHERE CAST(t.ouvert_le AS DATE) BETWEEN ? AND ? AND t.sans_objet = FALSE
      AND t.client_id NOT IN (SELECT client_id FROM clients WHERE compte_test)
)
SELECT COUNT(*) FILTER (WHERE f.ts IS NOT NULL AND date_diff('minute', p.ouvert_le, f.ts) <= 48 * 60) * 100.0 / COUNT(*)
FROM perimetre p LEFT JOIN first_resolution f USING (ticket_id)
"""


@pytest.mark.parametrize("seed", SEEDS)
def test_kpi_douteux_reponse_juste(tmp_path, seed):
    inst = kpi.generate(seed)
    m1 = _dt.date.fromisoformat(inst.meta["month"])
    m2 = (m1.replace(day=28) + _dt.timedelta(days=4)).replace(day=1) - _dt.timedelta(days=1)
    con = _db(tmp_path, inst)
    try:
        ref = con.execute(REF_48H, [m1, m2]).fetchone()[0]
        shown = con.execute(inst.data["dashboard_sql"]).fetchone()[0]
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    finally:
        con.close()
    assert abs(ref - inst.answer) <= 0.006, (inst.meta["family"], ref, inst.answer)
    assert abs(float(shown) - inst.data["dashboard_value"]) < 1e-9
    assert abs(float(shown) - inst.answer) >= kpi.MIN_GAP          # le défaut déplace vraiment le chiffre
    assert abs(float(shown) - inst.answer) > inst.question["tolerance"]
    assert tables == {"tickets", "clients", "historique_statuts"}
    assert kpi.FAMILY_LABEL[inst.meta["family"]] in inst.explanation_md
    assert kpi.FAMILY_LABEL[inst.meta["family"]] not in inst.prompt_md


def test_kpi_douteux_vocabulaire_sans_rapport_avec_la_logistique():
    interdits = ["livr", "transporteur", "connecteur", "suivi", "réémi", "réémet", "otd", "à l'heure", "commande", "entrepôt",
                 "doublons d'événements"]
    for s in range(12):
        inst = kpi.generate(s)
        texte = " ".join([inst.title, inst.prompt_md, inst.explanation_md, inst.transfer_question_md, str(inst.data),
                          str(inst.question)]).lower()
        assert not [m for m in interdits if m in texte], s


def test_kpi_douteux_toutes_les_familles_sont_tirees():
    fams = Counter(kpi.generate(s).meta["family"] for s in range(80))
    assert set(fams) == set(kpi.FAMILIES), fams


def test_generation_deterministe():
    a, b = kpi.generate(11), kpi.generate(11)
    assert a.answer == b.answer and a.data["dashboard_sql"] == b.data["dashboard_sql"]
    assert kpi.generate(12).answer != a.answer or kpi.generate(12).meta["family"] != a.meta["family"]


# -- (e) composition --------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", SEEDS)
def test_composition_reponse_juste(tmp_path, seed):
    inst = composition.generate(seed)
    p1, p2 = inst.meta["periods"]
    con = _db(tmp_path, inst)
    try:
        rows = con.execute("SELECT periode, parcours, COUNT(*), AVG(reussi::INT) * 100 FROM candidats GROUP BY ALL").fetchall()
        glob = dict(con.execute("SELECT periode, AVG(reussi::INT) * 100 FROM candidats GROUP BY ALL").fetchall())
    finally:
        con.close()
    n = {(p, s): c for p, s, c, _ in rows}
    rate = {(p, s): t for p, s, _, t in rows}
    segs = sorted({s for _, s in n})
    N1, N2 = sum(n[(p1, s)] for s in segs), sum(n[(p2, s)] for s in segs)
    mix_const = sum(n[(p1, s)] / N1 * rate[(p2, s)] for s in segs)
    struct = sum((n[(p2, s)] / N2 - n[(p1, s)] / N1) * rate[(p2, s)] for s in segs)
    rate_eff = sum(n[(p1, s)] / N1 * (rate[(p2, s)] - rate[(p1, s)]) for s in segs)
    expected = mix_const if inst.meta["variant"] == "mix_constant" else struct
    assert abs(expected - inst.answer) <= 0.006
    assert abs(rate_eff + struct - (glob[p2] - glob[p1])) < 1e-9          # la convention publiée est exacte
    sign = 1 if inst.meta["direction"] == "paradoxe" else -1
    assert all(sign * (rate[(p2, s)] - rate[(p1, s)]) > 0 for s in segs)  # chaque segment va dans un sens…
    assert -sign * (glob[p2] - glob[p1]) >= 0.8                           # … et le global dans l'autre
    naive = glob[p2] if inst.meta["variant"] == "mix_constant" else glob[p2] - glob[p1]
    assert abs(naive - inst.answer) > inst.question["tolerance"]


# -- (f) confusion ----------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", SEEDS)
def test_confusion_reponse_juste(tmp_path, seed):
    inst = confusion.generate(seed)
    strat = "tranche_anciennete" if inst.meta["variant"] == "anciennete" else "agence"
    wrong = "agence" if strat == "tranche_anciennete" else "tranche_anciennete"
    con = _db(tmp_path, inst)

    def adjusted(col):
        rows = con.execute(f"SELECT {col}, formation_recue, SUM(factures_saisies), SUM(erreurs) FROM collaborateurs GROUP BY ALL").fetchall()
        cell = {(s, f): (l, e) for s, f, l, e in rows}
        strata = sorted({s for s, _ in cell})
        w = {s: cell[(s, True)][0] + cell[(s, False)][0] for s in strata if (s, True) in cell and (s, False) in cell}
        d = {s: 100 * cell[(s, True)][1] / cell[(s, True)][0] - 100 * cell[(s, False)][1] / cell[(s, False)][0] for s in w}
        return sum(d[s] * w[s] for s in w) / sum(w.values()), d

    try:
        adj, diffs = adjusted(strat)
        adj_wrong, _ = adjusted(wrong)
        naive = con.execute("SELECT 100.0 * SUM(erreurs) FILTER (WHERE formation_recue) / SUM(factures_saisies) FILTER (WHERE formation_recue)"
                            " - 100.0 * SUM(erreurs) FILTER (WHERE NOT formation_recue) / SUM(factures_saisies) FILTER (WHERE NOT formation_recue)"
                            " FROM collaborateurs").fetchone()[0]
    finally:
        con.close()
    assert abs(adj - inst.answer) <= 0.006
    assert abs(adj - inst.meta["effect"]) <= 0.1                      # l'effet généré est retrouvé
    assert max(abs(x - adj) for x in diffs.values()) <= 0.1           # même écart dans chaque strate
    assert abs(naive - inst.answer) >= 1.0                             # la comparaison brute est fausse
    assert abs(adj_wrong - inst.answer) > inst.question["tolerance"]   # stratifier sur le mauvais facteur ne suffit pas


@pytest.mark.parametrize("mod", [kpi, composition, confusion])
def test_reponses_dans_la_plage_annoncee(mod):
    for seed in range(12):
        q, a = (i := mod.generate(seed)).question, i.answer
        assert q["min"] <= a <= q["max"], (mod.TYPE, seed, a)
        if q["unit"] == "%":
            assert (q["min"], q["max"]) == (0.0, 100.0)


def test_confusion_lien_concept_vers_une_section_sur_la_causalite():
    import re
    from pathlib import Path
    href = confusion.generate(0).concept["href"]
    page, anchor = href.split("#")
    src = Path(__file__).resolve().parents[2] / "docs/portal/src" / page.removeprefix("/docs/")
    html = src.read_text(encoding="utf-8")
    m = re.search(rf'<h2 id="{anchor}">([^<]+)</h2>', html)
    assert m and "causalit" in m.group(1).lower()
    assert "causalit" in confusion.generate(0).concept["label"].lower()


# -- (b) goulot -------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", SEEDS)
def test_goulot_reponse_juste_et_soluble(seed):
    inst = goulot.generate(seed)
    m = inst.meta
    s = _sim(m["sim_seed"], m["start"], m["end"], m["overrides"])
    v = s["values"]
    util = {(w, t): _mean(v[f"utilization.{w}.{t}"]) for w in ("WH-A", "WH-B") for t in ("MATIN", "SOIR")}
    site_max = {w: max(util[(w, "MATIN")], util[(w, "SOIR")]) for w in ("WH-A", "WH-B")}
    # données publiques : ce sont bien celles de la simulation
    soj_panel = next(p for p in inst.data["panels"] if p["title"].startswith("Temps de séjour"))
    pub = {lab: _mean(x["values"]) for lab, x in zip(("WH-A", "WH-B"), soj_panel["series"])}
    assert abs(pub["WH-A"] - _mean(v["sojourn_hours.WH-A"])) < 0.01
    if inst.answer in ("prep-A", "prep-B"):
        site = "WH-" + inst.answer[-1]
        other = "WH-B" if site == "WH-A" else "WH-A"
        assert site_max[site] >= 0.85 and site_max[other] <= 0.75          # vérité cachée : une seule contrainte
        assert pub[site] >= 1.8 * pub[other]                                # soluble avec les séries visibles
    else:
        assert max(util.values()) <= 0.75                                   # vérité cachée : aucune équipe saturée
        assert 0.6 <= pub["WH-A"] / pub["WH-B"] <= 1.6                      # soluble : files comparables
        assert max(pub.values()) < 1.8 * min(pub.values())
    assert "utilization" not in str(inst.data) and "Taux d'utilisation" not in str(inst.data)
    assert "otd" not in str(inst.data).lower() and "transport" not in (inst.prompt_md + str(inst.data)).lower()


def test_goulot_les_trois_cas_sont_tires():
    assert {goulot.generate(s).answer for s in range(30)} == {"prep-A", "prep-B", "aucun"}


def test_goulot_repartition_des_reponses_sur_100_graines():
    c = Counter(goulot.generate(s).answer for s in range(100))
    assert set(c) == {"prep-A", "prep-B", "aucun"}
    assert max(c.values()) <= 60, c


@pytest.mark.parametrize("seed", SEEDS)
def test_goulot_explication_calculee_sur_le_tirage(seed):
    inst = goulot.generate(seed)
    m = inst.meta
    s = _sim(m["sim_seed"], m["start"], m["end"], m["overrides"])
    util = {(w, t): _mean(s["values"][f"utilization.{w}.{t}"]) for w in ("WH-A", "WH-B") for t in ("MATIN", "SOIR")}
    e = inst.explanation_md
    mentions = "zone de saturation" in e or "croît très vite" in e
    assert mentions == (max(util.values()) >= goulot.SATURATION), (util, e)
    assert "ne se vide plus en fin de semaine" not in e
    # aucune affirmation chiffrée de l'énoncé ne contredit les données : l'énoncé n'en contient plus
    assert "en-cours est le plus gros" not in inst.prompt_md
    assert "l'entrepôt a." not in e and "l'entrepôt b." not in e


# -- (c) Little -------------------------------------------------------------------------------------

# 1031, 1033, 1048 : graines où la variante « fenêtre » ne trouvait aucun tirage conforme (repli sur « unités »).
@pytest.mark.parametrize("seed", [*SEEDS, 1031, 1033, 1048])
def test_little_reponse_juste(seed):
    inst = little.generate(seed)
    m = inst.meta
    rows = inst.data["tables"][0]["rows"]
    wip = [r[1] for r in rows]
    lines = [r[2] for r in rows]
    orders = [r[3] for r in rows]
    s = _sim(m["sim_seed"], m["start"], m["end"], m["overrides"])
    v = s["values"]
    site = m["site"]
    if m["variant"] == "fenetre":
        est = (sum(wip[6:]) / 2) / (sum(lines[6:]) / 2 / 24)
        trap = (sum(wip[6:]) / 2) / (sum(lines) / 8 / 24)
        pairs = [(w, l) for w, l in zip(v[f"sojourn_hours.{site}"][42:], v[f"picked_lines.{site}"][42:]) if w is not None and l]
        measured = sum(w * l for w, l in pairs) / sum(l for _, l in pairs)
    elif m["variant"] == "unites":
        est = (sum(wip) / 8) / (sum(lines) / 8 / 24)
        trap = est / 24
        pairs = [(w, l) for w, l in zip(v[f"sojourn_hours.{site}"], v[f"picked_lines.{site}"]) if w is not None and l]
        measured = sum(w * l for w, l in pairs) / sum(l for _, l in pairs)
    else:
        raise AssertionError(m["variant"])
    tol = inst.question["tolerance"]
    assert abs(est - inst.answer) <= 0.002 * inst.answer                # même calcul depuis les données publiques
    assert abs(est - measured) <= 0.12 * measured                       # la loi de Little tient dans le simulateur
    assert abs(trap - inst.answer) > tol * inst.answer                  # le piège tombe hors tolérance


def test_little_les_deux_pieges_sont_tires_et_la_reponse_n_est_jamais_affichee():
    insts = [little.generate(s) for s in range(30)]
    assert {i.meta["variant"] for i in insts} == set(little.VARIANTS) == {"unites", "fenetre"}
    for i in insts:
        # la grandeur demandée (temps de séjour, en heures) n'est dans aucune colonne ni série publiée
        assert i.question["unit"] == "h"
        assert i.question["min"] <= i.answer <= i.question["max"]
        assert "Temps de séjour" not in str(i.data) and "sojourn" not in str(i.data)


# -- (d) prédire puis simuler ------------------------------------------------------------------------

@pytest.mark.parametrize("seed", SEEDS)
def test_predire_reponse_juste(seed):
    inst = predire.generate(seed)
    m = inst.meta
    key = predire.INDICATORS[m["indicator"]][0]
    s0 = _sim(m["sim_seed"], m["start"], m["end"], m["base_overrides"])
    s1 = _sim(m["sim_seed"], m["start"], m["end"], m["var_overrides"])
    a, b = _mean(s0["values"][key]), _mean(s1["values"][key])
    mode = predire.INDICATORS[m["indicator"]][3]
    d = b - a if mode == "pts" else (b - a) / abs(a) * 100
    q, f = predire.INDICATORS[m["indicator"]][4]
    expected = ("stable" if abs(d) < q else ("forte-hausse" if d >= f else "legere-hausse") if d > 0
                else ("forte-baisse" if d <= -f else "legere-baisse"))
    assert expected == inst.answer
    assert all(not (0.75 * t <= abs(d) <= 1.25 * t) for t in (q, f))   # jamais une affaire d'arrondi
    assert "décision" not in str(inst.data["panels"])                     # la variante n'est pas montrée avant la réponse
    assert inst.reveal and inst.reveal["panels"]


@pytest.mark.parametrize("seed", SEEDS)
def test_predire_explication_calculee_sur_le_tirage(seed):
    inst = predire.generate(seed)
    m = inst.meta
    s0 = _sim(m["sim_seed"], m["start"], m["end"], m["base_overrides"])
    s1 = _sim(m["sim_seed"], m["start"], m["end"], m["var_overrides"])
    teams = predire._relevant_teams(m["lever"])
    util = lambda s, k: _mean(s["values"][f"utilization.WH-{k[0]}.{'MATIN' if k.endswith('matin') else 'SOIR'}"])
    peak = max(max(util(s0, k), util(s1, k)) for k in teams)
    e = inst.explanation_md
    # la saturation n'est invoquée que si l'utilisation observée (référence ou décision) la justifie
    assert ("saturation" in e) == (peak >= predire.SATURATION), (peak, e)
    # les heures supplémentaires ne « amortissent » rien quand le levier les interdit
    if m["lever"] == "ot_max_hours":
        assert "absorbent une partie du choc" not in e and "autorisées ici" not in e
        assert "supprime un tampon" in e
    # chaque pourcentage d'utilisation cité est celui du tirage
    t = m["reasoning"]["team"]
    assert f"{round(util(s0, t) * 100):.0f} %" in e.replace("\u202f", " ")
    assert "petit retrait de capacité" not in e


def test_predire_plusieurs_classes():
    assert len({predire.generate(s).answer for s in range(30)}) >= 4
