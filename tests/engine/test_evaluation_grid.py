"""Évaluation pilotée par une grille structurée (format de l'Agent 2) : livrables types et jalons."""
import json

import pytest
from fake_sim import FakeSim

from arena.engine.content import Content
from arena.engine.evaluation_grid import GridEvaluator, _parse_rubrics, is_structured, scope_credit

from env import FIX

MISSION = json.loads((FIX / "content/missions/mission-grille/mission.json").read_text())
AK = json.loads((FIX / "sealed/missions/mission-grille/answer-key.json").read_text())
TRUTH = json.loads((FIX / "truth.json").read_text())
HINTS = json.loads((FIX / "sealed/missions/mission-grille/hints.json").read_text())["hints"]
QUERIES = [{"id": "q1", "error_kind": None, "tables": ["erp.orders"], "row_count": 12, "aggregates": True}, {"id": "q2", "error_kind": None, "tables": ["bi.v_otd_orders"], "row_count": 30, "aggregates": False}, {"id": "qx", "error_kind": "syntaxe"}]
LONG = "Les retards de la région deux ne suivent pas les jours de tempête : la corrélation mesurée reste nulle sur toute la période étudiée."


def fn(sel, start, end):
    return FakeSim().evaluate_decisions("test", "scenario-test", sel, start, end)


def ge(**kw):
    a = dict(profile="test", queries=QUERIES, hints_used=[], hints=HINTS, decision_fn=fn)
    a.update(kw)
    return GridEvaluator(MISSION, AK, TRUTH, **a)


PERFECT = {
    "kpi": {"definition_id": "réelle", "definition_md": "premier événement de livraison, rattaché au mois de livraison, hors annulations",
            "official_value_check": 91.2, "corrected_value": 86.1},
    "causes": [
        {"category": "capacite", "scope": {"warehouse": "WH-A"}, "start_month": "2026-02", "impact_pts": -4.0, "confidence": "haute",
         "evidence_md": "La file d'attente se forme par cumul des retards.", "query_ids": ["q1"]},
        {"category": "Transport", "scope": {"carrier": "CAR-X", "region": "REG-1"}, "start_month": "2026-03", "impact_pts": 2.0,
         "confidence": "moyenne", "query_ids": ["q2"]},
    ],
    "rejected": [{"category": "meteo", "scope": {"region": "REG-2"}, "reason_md": LONG, "query_ids": ["q1"]},
                 {"category": "prix", "scope": {}, "reason_md": LONG, "query_ids": ["q2"]}],
    "decisions": {"selected": ["D1", "D2"], "justification_md": "…", "free_text_md": "Renégocier le contrat."},
    "memo_md": "Le taux baisse de 5 points.",
    "self_assessment": {"constat": 2, "limites": 1, "decision_libre": 3},
}


def sec(res, sid):
    return next(s for s in res["sections"] if s["id"] == sid)


def test_detection_du_format():
    assert is_structured(AK)
    simple = json.loads((FIX / "sealed/missions/mission-test/answer-key.json").read_text())
    assert not is_structured(simple)


def test_livrable_parfait():
    res = ge().evaluate(PERFECT, public=False)
    assert sec(res, "kpi")["score"] == pytest.approx(1.0)
    c = sec(res, "causes")
    assert c["score"] == pytest.approx(1.0) and any("compléments : b-cumul" in f for f in c["found"])
    assert c["details"]["penalty"] == 0 and c["details"]["impact_cap_penalty"] == 0
    assert sec(res, "rejected")["score"] == pytest.approx(1.0)
    d = sec(res, "decisions")
    # otd 1 ; efficience 1 − 25/30 × 0,5 ; décision exigée 1 ; couverture 1
    assert d["score"] == pytest.approx(0.55 + 0.15 * (1 - 25000 / 30000 * 0.5) + 0.1 + 0.2)
    assert sec(res, "memo")["score"] == pytest.approx(3 / 4) and sec(res, "memo")["nature"] == "self"
    assert sec(res, "decision_free")["nature"] == "self" and sec(res, "decision_free")["score"] == 1.0
    skills = {(s["skill"], s["source"]) for s in res["skills"]}
    assert {("kpi", "auto"), ("sql", "auto"), ("data_quality", "auto"), ("root_cause", "auto"), ("decision", "auto"),
            ("systems", "auto"), ("communication", "self"), ("decision", "self")} <= skills
    assert not any(s[0] == "modeling" for s in skills)


def test_impact_selon_la_definition_du_joueur():
    """La contribution par définition (4 pt) prime sur la contribution générique (3 pt) quand la définition est reconnue."""
    d = dict(PERFECT, causes=[dict(PERFECT["causes"][0], impact_pts=3.0, evidence_md="")])
    per = sec(ge().evaluate(d, public=False), "causes")["details"]["per_cause"][0]
    assert per["impact"] == 1.0  # |3 − 4| = 1 ≤ max(1, 0,4 × 4)
    d2 = dict(d, kpi={"official_value_check": 91.2})  # pas de définition corrigée → 3 pt
    assert sec(ge().evaluate(d2, public=False), "causes")["details"]["per_cause"][0]["impact"] == 1.0


def test_credit_partiel_categorie_perimetre_date():
    d = {"causes": [{"category": "effectifs", "scope": {}, "start_month": "2026-04", "impact_pts": 9, "confidence": "haute"}]}
    c = sec(ge().evaluate(d, public=False), "causes")
    # match = 0,7 × 0,4 = 0,28 < 0,3 → non apparié ; cause non étayée : pénalité
    assert c["details"]["base"] == 0 and c["details"]["penalty"] == pytest.approx(0.05)
    d = {"causes": [{"category": "capacite", "scope": {"warehouse": "WH-A", "service_level": "EXPRESS"}, "start_month": "2026-04",
                     "impact_pts": 3, "confidence": "haute"}]}
    per = sec(ge().evaluate(d, public=False), "causes")["details"]["per_cause"][0]
    assert per["match"] == 1.0 and per["date"] == 0.5  # champ supplémentaire toléré (scope_extra_allowed)
    d = {"causes": [{"category": "capacite", "scope": {"warehouse": "WH-A", "segment": "B2C"}, "start_month": "2026-02", "impact_pts": 3}]}
    assert sec(ge().evaluate(d, public=False), "causes")["details"]["per_cause"][0]["player_index"] is None  # champ non toléré


def test_fausse_piste_affirmee_et_jeu_de_la_grille():
    shotgun = [{"category": c, "scope": {}, "start_month": "2026-02", "impact_pts": 6, "confidence": "haute"}
               for c in ["capacite", "effectifs", "transport", "meteo", "donnees", "prix"]]
    c = sec(ge().evaluate({"causes": shotgun}, public=False), "causes")
    assert c["details"]["penalty"] == pytest.approx(0.2)  # plafond max_penalty
    assert c["details"]["impact_cap_penalty"] > 0
    assert any("fausse piste" in n for n in c["notes"])
    ok = sec(ge().evaluate({"causes": PERFECT["causes"]}, public=False), "causes")["score"]
    assert c["score"] < ok - 0.5


def test_pistes_ecartees_exigences():
    base = {"category": "meteo", "scope": {"region": "REG-2"}}
    r = sec(ge().evaluate({"rejected": [base | {"reason_md": "trop court", "query_ids": ["q1"]}]}, public=False), "rejected")
    assert r["score"] == 0 and any("trop courte" in m for m in r["missed"])
    r = sec(ge().evaluate({"rejected": [base | {"reason_md": LONG, "query_ids": ["qx"]}]}, public=False), "rejected")
    assert r["score"] == 0 and any("sans requête" in m for m in r["missed"])
    r = sec(ge().evaluate({"rejected": [base | {"reason_md": LONG, "query_ids": ["q1"]}]}, public=False), "rejected")
    assert r["score"] == 0.5
    r = sec(ge().evaluate({"rejected": [{"category": "capacite", "scope": {"warehouse": "WH-A"}, "reason_md": LONG, "query_ids": ["q1"]}]}, public=False), "rejected")
    assert r["score"] == 0 and any("vraie cause" in n for n in r["notes"])


def test_decisions_budget_piege_et_sans_simulation():
    d = sec(ge().evaluate({"decisions": {"selected": ["D1", "D2", "D3"]}}, public=False), "decisions")
    assert any("Piège" in n for n in d["notes"])
    mission = dict(MISSION)
    ak = json.loads(json.dumps(AK))
    ak["decisions"]["budget"]["envelope_eur_month"] = 10000
    g = GridEvaluator(mission, ak, TRUTH, profile="test", queries=QUERIES, decision_fn=fn)
    d = sec(g.evaluate({"decisions": {"selected": ["D1", "D2"]}}, public=False), "decisions")
    assert d["details"]["over_budget"] and d["score"] <= 0.3
    d = sec(ge(decision_fn=None).evaluate({"decisions": {"selected": ["D1"]}}, public=False), "decisions")
    assert d["available"] is False and d["score"] is None


def test_penalite_indice_niveau_3():
    res = ge(hints_used=[{"hint_id": "GH3", "tier": 3}]).evaluate({"causes": PERFECT["causes"][:1]}, public=False)
    per = sec(res, "causes")["details"]["per_cause"][0]
    assert per["credit"] == pytest.approx(0.65)


def test_distribution_multi_graines():
    def dist_fn(sel, s, e):
        r = fn(sel, s, e)
        return {k: {m: ({"median": v, "p10": v - 0.01, "p90": v + 0.01} if m == "otd" else v) for m, v in r[k].items()} for k in r}
    d = sec(ge(decision_fn=dist_fn).evaluate({"decisions": {"selected": ["D1", "D2"]}}, public=False), "decisions")
    assert d["details"]["metrics"]["otd_gain_pts"] == pytest.approx(4.5)
    assert d["details"]["metrics"]["bands"]["otd"]["scenario"]["p90"] == pytest.approx(0.915)


def test_jalons_de_la_grille():
    g = ge()
    spec = {m["id"]: m for m in AK["milestones"]["list"]}
    assert g.check_milestone(spec["G1"], {"kpi": {"official_value_check": 91.2}})[0] is True
    assert g.check_milestone(spec["G1"], {"kpi": {"official_value_check": 90.5}})[:2] == (False, True)
    ok, part, vals = g.check_milestone(spec["G2"], {"causes": [{"scope": {"warehouse": "WH-A"}}, {"scope": {"warehouse": "WH-C"}}]})
    # anti-oracle : retour agrégé, jamais « partiel » pour les causes
    assert (ok, part, vals["n"], vals["n_scopes_ok"], vals["n_declared"]) == (False, False, 1, 1, 2)
    assert g.check_milestone(spec["G2"], {"causes": [{"scope": {"warehouse": "WH-A"}}, {"scope": {"carrier": "CAR-X"}}]})[0] is True
    assert g.check_milestone(spec["G3"], {"causes": PERFECT["causes"]})[0] is True
    assert g.check_milestone(spec["G4"], {"decisions": {"selected": ["D1", "D2"], "justification_md": "un deux trois quatre cinq six sept huit neuf dix"}})[0] is True
    assert g.check_milestone(spec["G4"], {"decisions": {"selected": ["D1", "D2"], "justification_md": "court"}})[:2] == (False, True)
    assert g.check_milestone(spec["G5"], {"memo_md": "Baisse de 5 % parce que la capacité manque."})[0] is True
    assert g.check_milestone(spec["G5"], {"memo_md": "Rien à signaler."})[:2] == (False, False)


def test_rubriques_et_perimetres_utilitaires():
    r = _parse_rubrics("au moins 4 rubriques parmi : chiffre (présence de %), causes (cause|parce|en raison), coût (€)")
    assert r == {"chiffre": ["%"], "causes": ["cause", "parce", "en raison"], "coût": ["€"]}
    assert scope_credit({"warehouse": "WH-A"}, [{"scope": {"warehouse": "WH-A"}, "credit": 0.9}]) == 0.9
    assert scope_credit({}, [{"scope": {"warehouse": "WH-A"}, "credit": 1}]) == 0  # champ exigé absent : pas de joker
    assert scope_credit({"region": "REG-2"}, [{"warehouse": None}], None) == 0  # champ non toléré
    assert scope_credit({"region": "REG-2"}, [{"region": "REG-2"}, {}], None) == 1.0


def test_ordre_des_indices_avec_prerequis(settings):
    from arena.engine.missions import MissionEngine
    from arena.engine.store import Store
    eng = MissionEngine(settings, Content(settings.content_dir, settings.sealed_dir), Store(settings.sqlite_path))
    rid = eng.start_run("mission-grille")["id"]
    assert [eng.next_hint(rid)["id"] for _ in range(3)] == ["GH1", "GH2", "GH3"]


def test_rubriques_du_memo_par_racine_et_vocabulaire_generique():
    from arena.engine.evaluation_grid import memo_rubric_found as f
    assert f("Décisions pour juin : renforcer l'équipe.", "décisions", ["décid", "recommand"])
    assert f("Confiance : moyenne. Je ne sais pas encore.", "incertitude", ["incertain", "ne sait"])
    assert f("Coût : 10 000 €.", "coût", ["€"])
    assert not f("Rien de particulier.", "causes", ["cause", "parce"])
    assert not f("Les décideurs attendent.", "causes", ["cause"])
