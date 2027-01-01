"""Exactitude de l'évaluation sur des livrables types : parfait, partiel, faux, approche alternative valide,
tentatives de « jeu de la grille ». Risque couvert : noter faux, donc enseigner faux."""
import json

import pytest
from fake_sim import FakeSim

from arena.engine.evaluation import Evaluator, scope_match
from arena.engine.truth import render

from env import FIX

MISSION = json.loads((FIX / "content/missions/mission-test/mission.json").read_text())
AK = json.loads((FIX / "sealed/missions/mission-test/answer-key.json").read_text())
TRUTH = json.loads((FIX / "truth.json").read_text())
QUERIES = [{"id": "q-ok-1", "error_kind": None, "tables": ["erp.orders"], "row_count": 12, "aggregates": True}, {"id": "q-ok-2", "error_kind": None, "tables": ["tms.shipments"], "row_count": 40, "aggregates": False}, {"id": "q-err", "error_kind": "syntaxe"}]


def decision_fn(sel, start, end):
    return FakeSim().evaluate_decisions("test", "scenario-test", sel, start, end)


def ev(**kw):
    args = dict(profile="test", queries=QUERIES, hints_used=[], decision_fn=decision_fn)
    args.update(kw)
    return Evaluator(MISSION, AK, TRUTH, **args)


PERFECT = {
    "kpi": {"definition_id": "livraison_reelle", "definition_md": "OTD sur la date de livraison effective", "official_value_check": 91.2,
            "corrected_value": 86.1, "month": "2026-05"},
    "causes": [
        {"category": "capacite", "scope": {"warehouse": "WH-A"}, "start_month": "2026-02", "impact_pts": 3.0, "confidence": "haute",
         "evidence_md": "…", "query_ids": ["q-ok-1"]},
        {"category": "transport", "scope": {"carrier": "CAR-X", "region": "REG-1"}, "start_month": "2026-03", "impact_pts": 2.0,
         "confidence": "moyenne", "evidence_md": "…", "query_ids": ["q-ok-2"]},
    ],
    "rejected": [{"category": "meteo", "scope": {"region": "REG-2"}, "reason_md": "pas de corrélation", "query_ids": ["q-ok-1"]}],
    "decisions": {"selected": ["D1", "D2"], "justification_md": "…"},
    "memo_md": "La baisse vient de deux causes. " * 5,
    "transfer_md": "Vu dans un centre d'appels.",
    "self_assessment": {"memo_clarte": 3, "memo_chiffres": 2, "transfert_mecanisme": 2},
}


def section(res, sid):
    return next(s for s in res["sections"] if s["id"] == sid)


def test_livrable_parfait():
    res = ev().evaluate(PERFECT, public=False)
    for sid in ("kpi", "causes", "rejected"):
        assert section(res, sid)["score"] == pytest.approx(1.0), section(res, sid)
    dec = section(res, "decisions")
    assert dec["score"] == pytest.approx(1.0)  # +4,5 pt ≥ référence 4 ; 25 k€ ≤ 30 k€
    assert res["score"]["auto"] == pytest.approx(100.0)
    memo = section(res, "memo")
    assert memo["nature"] == "self" and memo["score"] == pytest.approx(5 / 6, abs=1e-3)
    assert section(res, "transfer")["nature"] == "self"
    # auto et self ne sont jamais fusionnés
    assert res["score"]["self"] is not None and res["score"]["auto"] != res["score"]["self"]


def test_competences_toujours_avec_preuve():
    res = ev().evaluate(PERFECT, public=False)
    skills = {(s["skill"], s["source"]): s for s in res["skills"]}
    assert ("kpi", "auto") in skills and ("root_cause", "auto") in skills and ("sql", "auto") in skills
    assert ("communication", "self") in skills and ("business", "self") in skills and ("systems", "self") in skills
    assert ("communication", "auto") not in skills  # le mémo n'est jamais noté « auto »
    assert ("modeling", "auto") not in skills and ("modeling", "self") not in skills  # rien ne le prouve
    for s in res["skills"]:
        assert s["evidence_md"] and 0 <= s["score"] <= 1 and s["source"] in {"auto", "self"}


def test_livrable_partiel_credit_partiel():
    d = {"kpi": {"definition_id": "autre", "definition_md": "", "official_value_check": 91.1, "corrected_value": 91.2},
         "causes": [{"category": "effectifs", "scope": {"warehouse": "WH-A"}, "start_month": "2026-04", "impact_pts": 6.5, "confidence": "haute"}],
         "decisions": {"selected": ["D2"]}, "memo_md": "court"}
    res = ev().evaluate(d, public=False)
    kpi = section(res, "kpi")
    assert kpi["score"] == pytest.approx(0.4)  # officiel juste, « corrigé » = officiel → 0
    causes = section(res, "causes")
    # C1 trouvée via catégorie alternative ; date +2 mois → 0,5 ; impact 6,5 vs 3 hors 2×tol → 0
    # crédit C1 = 0,5 + 0,125 + 0 = 0,625, poids 1,5/2,5 → 0,375 ; somme 6,5 = plafond 5 + 1,5 → pas de pénalité
    # aucune requête citée : la cause reconnue garde au plus 20 % de son crédit
    assert causes["details"]["base"] == pytest.approx(0.375 * 0.2)
    assert causes["details"]["impact_cap_penalty"] == 0
    assert 0.05 < causes["score"] < 0.1
    assert any("CAR-X" in m or "transport" in m for m in causes["missed"])
    # crédit des décisions modulé par le diagnostic : × max(0,3 ; score des causes)
    assert section(res, "decisions")["score"] == pytest.approx(1.5 / 4 * max(0.3, causes["score"]), abs=1e-4)
    assert section(res, "rejected")["score"] == 0


def test_livrable_faux():
    d = {"kpi": {"official_value_check": 80, "corrected_value": 70},
         "causes": [{"category": "prix", "scope": {}, "start_month": "2026-01", "impact_pts": 4, "confidence": "haute"},
                    {"category": "meteo", "scope": {"region": "REG-2"}, "start_month": "2026-03", "impact_pts": 2, "confidence": "haute"}],
         "rejected": [{"category": "capacite", "scope": {"warehouse": "WH-A"}, "reason_md": "…", "query_ids": ["q-ok-1"]}],
         "decisions": {"selected": ["D3"]}, "memo_md": "…"}
    res = ev().evaluate(d, public=False)
    assert section(res, "kpi")["score"] == 0
    causes = section(res, "causes")
    assert causes["score"] == 0
    assert any("fausse piste" in n for n in causes["notes"])
    assert section(res, "rejected")["score"] == 0  # a écarté une vraie cause
    assert any("vraie cause" in n for n in section(res, "rejected")["notes"])
    assert section(res, "decisions")["score"] == 0  # D3 dégrade l'OTD
    assert res["score"]["auto"] == 0


def test_approche_alternative_valide_kpi():
    """Une autre définition corrigée explicite (hors annulations) est acceptée, avec son propre crédit."""
    d = {"kpi": {"definition_id": "otd sans les annulations", "definition_md": "on exclut les commandes en annulation",
                 "official_value_check": 91.2, "corrected_value": 87.4}}
    k = section(ev().evaluate(d, public=False), "kpi")
    assert k["score"] == pytest.approx(0.4 + 0.6 * 0.9)
    # même valeur sans définition explicitée : reconnue mais moins créditée
    d2 = {"kpi": {"definition_id": "", "definition_md": "", "official_value_check": 91.2, "corrected_value": 86.0}}
    assert section(ev().evaluate(d2, public=False), "kpi")["score"] == pytest.approx(0.4 + 0.6 * 0.75)


def test_fractions_et_pourcentages_equivalents():
    d = {"kpi": {"definition_id": "livraison_reelle", "official_value_check": 0.912, "corrected_value": 0.861}}
    assert section(ev().evaluate(d, public=False), "kpi")["score"] == pytest.approx(1.0)


def test_jeu_de_la_grille_penalise():
    """Lister toutes les catégories avec de gros impacts ne doit pas rapporter plus qu'une réponse juste."""
    shotgun = [{"category": c, "scope": {"warehouse": "WH-A"} if c == "capacite" else {"carrier": "CAR-X"} if c == "transport" else {},
                "start_month": "2026-02", "impact_pts": 5, "confidence": "haute"}
               for c in ["capacite", "effectifs", "transport", "meteo", "donnees", "prix"]]
    res_shot = section(ev().evaluate({"causes": shotgun}, public=False), "causes")
    res_ok = section(ev().evaluate({"causes": PERFECT["causes"]}, public=False), "causes")
    assert res_shot["details"]["false_cause_penalty"] > 0.25
    assert res_shot["details"]["impact_cap_penalty"] > 0
    assert res_shot["score"] < res_ok["score"] - 0.4


def test_piste_ecartee_exige_une_requete_reussie():
    base = {"category": "meteo", "scope": {"region": "REG-2"}, "reason_md": "…"}
    for qids in ([], ["q-err"], ["q-inconnue"]):
        r = section(ev().evaluate({"rejected": [base | {"query_ids": qids}]}, public=False), "rejected")
        assert r["score"] == 0 and any("sans requête" in m for m in r["missed"])
    r = section(ev().evaluate({"rejected": [base | {"query_ids": ["q-ok-2"]}]}, public=False), "rejected")
    assert r["score"] == 1.0


def test_decisions_hors_budget_et_simulation_absente():
    # D1+D2+D3 : gain 3,5 ; coût 25 k€ ≤ 30 k€ ; puis budget réduit
    mission = MISSION | {"budget_envelope_eur_month": 10000}
    e = Evaluator(mission, AK, TRUTH, profile="test", queries=QUERIES, decision_fn=decision_fn)
    dec = section(e.evaluate({"decisions": {"selected": ["D1", "D2"]}}, public=False), "decisions")
    assert dec["score"] == 0  # 25 k€ pour 10 k€ : dépassement > 100 %
    e2 = Evaluator(mission | {"budget_envelope_eur_month": 20000}, AK, TRUTH, profile="test", queries=QUERIES, decision_fn=decision_fn)
    # sans aucune cause déclarée : plancher du diagnostic (0,3)
    assert section(e2.evaluate({"decisions": {"selected": ["D1", "D2"]}}, public=False), "decisions")["score"] == pytest.approx(0.75 * 0.3)
    # sans moteur : barème statique de la grille, signalé
    st = section(ev(decision_fn=None).evaluate({"decisions": {"selected": ["D1", "D2"]}}, public=False), "decisions")
    assert st["score"] == pytest.approx(0.3) and any("statique" in n for n in st["notes"])
    ak = {k: v for k, v in AK.items() if k != "decisions"}
    e3 = Evaluator(MISSION, ak, TRUTH, profile="test", queries=QUERIES, decision_fn=None)
    s3 = section(e3.evaluate({"decisions": {"selected": ["D1"]}}, public=False), "decisions")
    assert s3["available"] is False and s3["score"] is None


def test_sans_verite_rien_n_est_note_auto():
    e = Evaluator(MISSION, AK, None, profile="test", queries=QUERIES, decision_fn=None)
    res = e.evaluate(PERFECT, public=False)
    assert res["warnings"]
    for sid in ("kpi", "causes", "rejected"):
        assert section(res, sid)["available"] is False
    assert not any(s["source"] == "auto" and s["skill"] in {"kpi", "root_cause"} for s in res["skills"])


def test_memo_non_auto_evalue_ne_donne_aucune_competence():
    d = dict(PERFECT, self_assessment={})
    res = ev().evaluate(d, public=False)
    assert section(res, "memo")["score"] is None
    assert not any(s["skill"] == "communication" for s in res["skills"])


def test_perimetre():
    assert scope_match({"warehouse": "WH-A"}, {"warehouse": "WH-A", "carrier": None}, None)[0] == 1.0
    assert scope_match({"warehouse": "WH-B"}, {"warehouse": "WH-A"}, None)[0] == 0.0
    assert scope_match({"warehouse": ["WH-A", "WH-B"]}, {"warehouse": "WH-A"}, None)[0] == 0.5
    assert scope_match({}, {"warehouse": None}, None)[0] == 1.0
    assert scope_match({"warehouse": "WH-A"}, {}, None)[0] == 0.7


def test_substitution_du_corrige():
    out = render((FIX / "sealed/missions/mission-test/debrief.md").read_text(), TRUTH)
    assert "91,2 %" in out and "-3,0 pt" in out and "[valeur indisponible : truth.nexiste.pas]" in out
