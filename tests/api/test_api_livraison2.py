"""Livraison 2 : mode autoritaire, soumission complète et confirmée, brouillon serveur, reprise, quota des jalons,
preuves SQL, impacts gonflés, décisions sans diagnostic, liens de progression, chemins masqués."""
import json

import pytest
from env import CANARIES, complete_deliverable
from fastapi.testclient import TestClient

from arena.api.app import create_app


@pytest.fixture
def client(settings, fake_sim):
    with TestClient(create_app(settings)) as c:
        yield c


def sub(c, rid, d=None, **kw):
    body = {"confirm_reveal": True} | kw
    if d is not None:
        body["deliverable"] = d
    return c.post(f"/api/runs/{rid}/submit", json=body)


def q(c, rid, sql):
    return c.post("/api/sql/query", json={"run_id": rid, "sql": sql}).json()


# 1. mode autoritaire ---------------------------------------------------------------------------------------

def test_premiere_soumission_evaluee_puis_entrainement(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    ev = sub(client, rid, complete_deliverable()).json()
    assert ev["mode"] == "evaluated"
    n = sum(s["evidence_count"] for s in client.get("/api/progress").json()["skills"])
    new = client.post("/api/missions/mission-test/runs").json()  # plus de tentative ouverte : nouvelle tentative
    assert new["mode"] == "training" and new["resumed"] is False
    ev2 = sub(client, new["run_id"], complete_deliverable()).json()
    assert ev2["mode"] == "training" and "exclue" in ev2["mode_note"]
    assert sum(s["evidence_count"] for s in client.get("/api/progress").json()["skills"]) == n
    hist = client.get(f"/api/runs/{new['run_id']}/evaluation").json()
    assert hist["mode"] == "training" and hist["history"][0]["score_auto"] is not None


# 2. soumission complète et confirmée -----------------------------------------------------------------------

def test_soumission_vide_refusee_sans_rien_reveler(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    r = client.post(f"/api/runs/{rid}/submit", json={})
    assert r.status_code == 422
    fields = [m["field"] for m in r.json()["missing"]]
    assert fields == ["kpi.official_value_check", "kpi.corrected_value", "kpi.definition_md", "causes",
                      "decisions.selected", "decisions.justification_md", "memo_md", "confirm_reveal"]
    assert all(c not in r.text for c in CANARIES)
    assert client.get(f"/api/runs/{rid}/evaluation").status_code == 409
    assert client.get(f"/api/runs/{rid}").json()["status"] == "en_cours"
    # causes sans périmètre ou sans impact : non comptées
    d = complete_deliverable(causes=[{"category": "capacite", "scope": {}, "impact_pts": 3},
                                     {"category": "transport", "scope": {"carrier": "CAR-X"}}])
    assert [m["field"] for m in sub(client, rid, d).json()["missing"]] == ["causes"]
    d = complete_deliverable(memo_md="Trop court.")
    assert [m["field"] for m in sub(client, rid, d).json()["missing"]] == ["memo_md"]
    assert sub(client, rid, complete_deliverable()).status_code == 200


def test_evaluation_sans_parametres_internes(client):
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    ev = sub(client, rid, complete_deliverable()).json()
    text = json.dumps(ev, ensure_ascii=False)
    for internal in ("per_cause", "reference_gain_pts", "components", "min_reason_words", "impact_cap_penalty", "poids",
                     "truth_id", "matching_md"):
        assert internal not in text, internal


# 4. brouillon serveur -----------------------------------------------------------------------------------------

def test_brouillon_serveur_et_soumission_du_brouillon(client, settings):
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    assert client.get(f"/api/runs/{rid}/draft").json() == {"deliverable": {}, "self_assessment": {}, "version": 0, "updated_at": None,
                                                           "checked": {}, "foreign_query_ids": [], "foreign_query_message": None}
    d = complete_deliverable()
    # la grille n'est pas exposée par l'API avant soumission (Agent 4) : identifiants lus côté moteur
    from arena.engine.content import Content
    from arena.engine.evaluation import self_assessment_criteria
    ak = Content(settings.content_dir, settings.sealed_dir).answer_key("mission-grille")
    crit = [x["id"] for x in self_assessment_criteria(ak) if x["section"] == "memo"]
    assert "self_assessment_criteria" not in client.get(f"/api/missions/mission-grille?run_id={rid}").json()
    put = client.put(f"/api/runs/{rid}/draft", json={"deliverable": d, "self_assessment": {crit[0]: 2, crit[1]: 1}}).json()
    assert put["version"] == 1 and put["updated_at"] and put["self_assessment"] == {crit[0]: 2, crit[1]: 1}
    assert client.put(f"/api/runs/{rid}/draft", json={"deliverable": {"causes": "x"}}).status_code == 422
    # la vérification sans réponse porte sur le brouillon et enregistre sa version
    chk = client.post(f"/api/runs/{rid}/milestones/G4/check", json={}).json()
    assert chk["draft_version"] == 1
    # le brouillon change ensuite (décisions) : l'évaluation le signale
    d2 = json.loads(json.dumps(d))
    d2["decisions"]["selected"] = ["D1", "D2"]
    assert client.put(f"/api/runs/{rid}/draft", json={"deliverable": d2, "self_assessment": {crit[0]: 2, crit[1]: 1}}).json()["version"] == 2
    ev = sub(client, rid).json()  # sans « deliverable » : le brouillon stocké est soumis
    assert ev["deliverable_source"] == "draft" and ev["draft_version"] == 2
    cs = ev["checked_state"]
    assert cs["differs_from_last_checked"] is True and cs["last_checked_draft_version"] == 1
    assert cs["milestones"][0]["milestone_id"] == "G4" and cs["milestones"][0]["changed_since_check"] is True
    # auto-évaluation enregistrée et restituée
    memo = next(s for s in ev["sections"] if s["id"] == "memo")
    assert memo["available"] and memo["score"] is not None
    assert ev["self_assessment"] == {crit[0]: 2, crit[1]: 1}
    assert client.get(f"/api/runs/{rid}/evaluation").json()["latest"]["self_assessment"] == {crit[0]: 2, crit[1]: 1}


def test_auto_evaluation_formes_acceptees(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    d = complete_deliverable()
    ev = sub(client, rid, d, self_assessment={"memo": {"memo_clarte": 3}, "transfer": {"transfert_mecanisme": 2}}).json()
    assert ev["self_assessment"] == {"memo_clarte": 3, "transfert_mecanisme": 2}


# 5. reprise ------------------------------------------------------------------------------------------------------

# 6. oracle des jalons ------------------------------------------------------------------------------------------

def test_jalon_des_causes_sans_statut_par_cause(client):
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    # bonne catégorie ou fausse catégorie sur le même périmètre : réponse identique (G2 ne regarde que les périmètres)
    good = {"causes": [{"category": "capacite", "scope": {"warehouse": "WH-A"}}, {"category": "x", "scope": {"warehouse": "WH-Z"}}]}
    bad = {"causes": [{"category": "meteo", "scope": {"warehouse": "WH-A"}}, {"category": "x", "scope": {"warehouse": "WH-Z"}}]}
    a = client.post(f"/api/runs/{rid}/milestones/G2/check", json={"answer": good}).json()
    b = client.post(f"/api/runs/{rid}/milestones/G2/check", json={"answer": bad}).json()
    assert (a["ok"], a["partial"], a["message_md"]) == (b["ok"], b["partial"], b["message_md"])
    # G3 : une seule cause déclarée ne peut pas être sondée
    r = client.post(f"/api/runs/{rid}/milestones/G3/check", json={"answer": {"causes": good["causes"][:1]}})
    assert r.status_code == 409
    r = client.post(f"/api/runs/{rid}/milestones/G3/check", json={"answer": good}).json()
    assert r["partial"] is False and "{" not in r["message_md"]


# 7. preuves, impacts gonflés, décisions sans diagnostic ------------------------------------------------------------

def test_requete_triviale_ne_vaut_pas_preuve(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    trivial = [q(client, rid, s)["query_id"] for s in ("SELECT 1", "SELECT * FROM ref.calendar LIMIT 5", "DESCRIBE erp.orders",
                                                       "SELECT * FROM erp.orders LIMIT 1")]
    good = q(client, rid, "SELECT count(*) FROM tms.shipments WHERE region_id = 'REG-2'")["query_id"]
    logged = {x["id"]: x for x in client.get(f"/api/runs/{rid}/queries").json()}
    assert logged[good]["evidence"] is True and not any(logged[t]["evidence"] for t in trivial)
    rej = {"category": "meteo", "scope": {"region": "REG-2"}, "reason_md": "La météo n'explique rien : " + "mot " * 20}
    d = complete_deliverable(rejected=[rej | {"query_ids": trivial}])
    ev = sub(client, rid, d).json()
    assert next(s for s in ev["sections"] if s["id"] == "rejected")["score"] == 0
    rid2 = client.post("/api/missions/mission-test/runs", json={"new": True}).json()["run_id"]
    good2 = q(client, rid2, "SELECT count(*) FROM tms.shipments WHERE region_id = 'REG-2'")["query_id"]
    ev2 = sub(client, rid2, complete_deliverable(rejected=[rej | {"query_ids": [good2]}])).json()
    assert next(s for s in ev2["sections"] if s["id"] == "rejected")["score"] == 1.0


def test_impacts_gonfles_annulent_l_essentiel(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    base = complete_deliverable()
    qid = q(client, rid, "SELECT warehouse_id, count(*) FROM erp.orders GROUP BY 1")["query_id"]
    for c in base["causes"]:
        c["query_ids"] = [qid]
    ok = sub(client, rid, base).json()
    infl = json.loads(json.dumps(base))
    for c in infl["causes"]:
        c["impact_pts"] *= 10
    bad = sub(client, rid, infl).json()
    s_ok = next(s for s in ok["sections"] if s["id"] == "causes")["score"]
    s_bad = next(s for s in bad["sections"] if s["id"] == "causes")["score"]
    assert s_ok > 0.5 and s_bad <= 0.25 * s_ok


def test_decisions_sans_diagnostic_sont_un_pari(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    d = complete_deliverable(causes=[{"category": "prix", "scope": {"region": "REG-9"}, "impact_pts": 1},
                                     {"category": "prix", "scope": {"region": "REG-8"}, "impact_pts": 1}])
    ev = sub(client, rid, d).json()
    dec = next(s for s in ev["sections"] if s["id"] == "decisions")
    assert dec["details"]["diagnosis_factor"] == pytest.approx(0.3) and any("pari" in n for n in dec["notes"])


# 8. liens de progression ----------------------------------------------------------------------------------------

def test_recommandations_sans_lien_mort(client, settings):
    site = settings.docs_site_dir
    (site / "03-entreprises").mkdir(parents=True, exist_ok=True)
    (site / "03-entreprises" / "construire-un-kpi.html").write_text("<!DOCTYPE html>", encoding="utf-8")
    prog = client.get("/api/progress").json()
    assert prog["recommendations"]
    for r in prog["recommendations"]:
        if r["doc"]:
            assert client.get(r["doc"]).status_code == 200, r["doc"]
        if r.get("lab_url"):
            assert r["lab_url"] == "/#/labo"


def test_toutes_les_ressources_du_portail_reel_existent():
    """Chaque compétence a au moins une page candidate qui existe dans les sources du portail."""
    from pathlib import Path

    from arena.engine.progress import RESOURCES
    src = Path(__file__).resolve().parents[2] / "docs" / "portal" / "src"
    if not src.is_dir():
        pytest.skip("portail absent")
    for skill, r in RESOURCES.items():
        ok = [rel for rel in r["docs"] if (src / rel).is_file() or (rel.endswith("/index.html") and any((src / rel.split("/")[0]).glob("*.html")))]
        assert ok, skill


# 9. chemins du disque -------------------------------------------------------------------------------------------

def test_chemin_de_la_base_masque(client, settings):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    for sql in ("SELECT * FROM duckdb_databases()", "SELECT path FROM (SELECT * FROM duckdb_databases())",
                "SELECT current_setting('temp_directory')", "SELECT * FROM duckdb_settings()", "SELECT * FROM pragma_database_list",
                "EXPLAIN SELECT * FROM duckdb_databases()", "SELECT * FROM query('SELECT 1')"):
        r = client.post("/api/sql/query", json={"run_id": rid, "sql": sql})
        assert r.status_code == 400, sql
        assert str(settings.root) not in r.text and "/home/" not in r.text, sql
    r = client.post("/api/sql/query", json={"sql": "SELECT * FROM 'x.csv'"})
    assert str(settings.root) not in r.text


# ---- livraison 2, cycle 2 --------------------------------------------------------------------------------------

def test_une_seule_tentative_evaluee_par_mission(client):
    r1 = client.post("/api/missions/mission-test/runs", json={"mode": "evaluated"})
    assert r1.status_code == 201 and r1.json()["mode"] == "evaluated" and r1.json()["resumed"] is False
    rid1 = r1.json()["run_id"]
    # pas de tentative d'entraînement tant que l'évaluée n'est pas soumise
    r = client.post("/api/missions/mission-test/runs", json={"new": True})
    assert r.status_code == 409 and "Terminez d'abord votre tentative évaluée" in r.json()["detail"]
    assert sub(client, rid1, complete_deliverable()).json()["mode"] == "evaluated"
    r3 = client.post("/api/missions/mission-test/runs", json={"new": True, "mode": "evaluated"}).json()
    assert r3["mode"] == "training"
    # l'entraînement soumis ne rétrograde jamais l'évaluée (historique, portfolio)
    assert sub(client, r3["run_id"], complete_deliverable()).json()["mode"] == "training"
    assert sub(client, rid1, complete_deliverable()).json()["mode"] == "training"  # 2e soumission de l'évaluée
    runs = {r["run_id"]: r for r in client.get("/api/missions/mission-test/runs").json()}
    assert runs[rid1]["mode"] == "evaluated" and runs[rid1]["evaluation_mode"] == "evaluated" and runs[rid1]["evaluated_score"]
    assert runs[r3["run_id"]]["mode"] == "training"
    hist = {h["run_id"]: h["mode"] for h in client.get("/api/progress").json()["history"]}
    assert hist[rid1] == "evaluated"


def test_reprise_de_la_tentative_ouverte(client):
    r1 = client.post("/api/missions/mission-test/runs")
    r2 = client.post("/api/missions/mission-test/runs")
    assert r1.status_code == 201 and r2.status_code == 200
    assert r2.json()["resumed"] is True and r2.json()["run_id"] == r1.json()["run_id"]
    sub(client, r1.json()["run_id"], complete_deliverable())
    r3 = client.post("/api/missions/mission-test/runs", json={"new": True})
    assert r3.status_code == 201 and r3.json()["run_id"] != r1.json()["run_id"]
    assert client.post("/api/missions/mission-test/runs").json()["run_id"] == r3.json()["run_id"]
    lst = client.get("/api/missions/mission-test/runs").json()
    assert {x["run_id"] for x in lst} == {r1.json()["run_id"], r3.json()["run_id"]}
    assert client.get("/api/missions/inconnue/runs").status_code == 404


def test_quota_des_jalons_par_mission_toutes_tentatives(client):
    two = {"causes": [{"scope": {"warehouse": "WH-A"}}, {"scope": {"warehouse": "WH-Z"}}]}
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    for _ in range(3):
        assert client.post(f"/api/runs/{rid}/milestones/G2/check", json={"answer": two}).status_code == 200
    sub(client, rid, complete_deliverable())
    rid2 = client.post("/api/missions/mission-grille/runs", json={"new": True}).json()["run_id"]
    for _ in range(2):
        r = client.post(f"/api/runs/{rid2}/milestones/G2/check", json={"answer": two}).json()
    assert r["attempts"] == 5 and r["quota_scope"] == "mission"
    r = client.post(f"/api/runs/{rid2}/milestones/G2/check", json={"answer": two})
    assert r.status_code == 409 and "toutes tentatives" in r.json()["detail"]
    ms = {x["id"]: x for x in client.get(f"/api/runs/{rid2}/milestones").json()}
    assert ms["G2"]["attempts"] == 5 and ms["G2"]["attempts_this_run"] == 2


def _causes_score(ev):
    return next(s for s in ev["sections"] if s["id"] == "causes")["score"]


def test_cause_sans_preuve_valide_garde_au_plus_la_moitie(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    good = q(client, rid, "SELECT warehouse_id, count(*) FROM erp.orders GROUP BY 1")["query_id"]
    trivial = q(client, rid, "SELECT 1")["query_id"]
    scores = {}
    for label, ids in (("valide", [good]), ("triviale", [trivial]), ("inexistante", ["q-nexistepas"]), ("aucune", [])):
        d = complete_deliverable()
        for c in d["causes"]:
            c["query_ids"] = ids
        scores[label] = _causes_score(sub(client, rid, d).json())
    assert scores["valide"] > 0.5
    # preuve faible de la tentative : 50 % ; aucune preuve (rien, identifiant inconnu) : 20 %
    assert scores["triviale"] == pytest.approx(scores["valide"] * 0.5, abs=0.02)
    for k in ("inexistante", "aucune"):
        assert scores[k] == pytest.approx(scores["valide"] * 0.2, abs=0.02), k


def test_ecarter_une_vraie_cause_est_penalise(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    qid = q(client, rid, "SELECT warehouse_id, count(*) FROM erp.orders GROUP BY 1")["query_id"]
    d = complete_deliverable()
    for c in d["causes"]:
        c["query_ids"] = [qid]
    base = sub(client, rid, d).json()
    reason = "Cette piste ne tient pas d'après nos requêtes sur les volumes : " + "mot " * 20
    # tout écarter, y compris les catégories des vraies causes (sans périmètre)
    d2 = json.loads(json.dumps(d))
    d2["rejected"] = [{"category": cat, "scope": {}, "reason_md": reason, "query_ids": [qid]} for cat in ("capacite", "transport")]
    ev = sub(client, rid, d2).json()
    assert ev["score"]["auto"] < base["score"]["auto"]
    assert any("vraie cause" in n for s in ev["sections"] for n in s["notes"])


def test_conflit_de_brouillon_entre_onglets(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    v1 = client.put(f"/api/runs/{rid}/draft", json={"deliverable": {"memo_md": "A"}, "base_version": 0}).json()["version"]
    assert v1 == 1
    # onglet 2 écrit sur la version 1
    assert client.put(f"/api/runs/{rid}/draft", json={"deliverable": {"memo_md": "B plus récent"}, "base_version": 1}).json()["version"] == 2
    # onglet 1, resté sur la version 1 : refus, l'état courant est renvoyé
    r = client.put(f"/api/runs/{rid}/draft", json={"deliverable": {"memo_md": "A périmé"}, "base_version": 1})
    assert r.status_code == 409 and r.json()["current_version"] == 2
    assert r.json()["current_draft"]["deliverable"]["memo_md"] == "B plus récent"
    # même contrôle par l'en-tête If-Match ; sans version, écriture inconditionnelle (compatibilité)
    assert client.put(f"/api/runs/{rid}/draft", json={"deliverable": {"memo_md": "C"}}, headers={"If-Match": '"1"'}).status_code == 409
    assert client.put(f"/api/runs/{rid}/draft", json={"deliverable": {"memo_md": "C"}}, headers={"If-Match": "2"}).json()["version"] == 3
    assert client.get(f"/api/runs/{rid}/draft").json()["deliverable"]["memo_md"] == "C"


def test_signal_modifie_par_section(client):
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    d = complete_deliverable()
    client.put(f"/api/runs/{rid}/draft", json={"deliverable": d})
    assert client.get(f"/api/runs/{rid}/draft").json()["checked"] == {}  # jamais vérifié : rien à signaler
    client.post(f"/api/runs/{rid}/milestones/G2/check", json={})
    client.post(f"/api/runs/{rid}/milestones/G4/check", json={})
    chk = client.get(f"/api/runs/{rid}/draft").json()["checked"]
    assert set(chk) == {"causes", "decisions"} and not any(x["changed_since_check"] for x in chk.values())
    # modifier les impacts ne touche pas ce que G2 regarde (les périmètres) ; le mémo n'a jamais été vérifié
    d2 = json.loads(json.dumps(d))
    d2["causes"][0]["impact_pts"] = 9
    d2["memo_md"] += " Ajout."
    chk = client.put(f"/api/runs/{rid}/draft", json={"deliverable": d2}).json()["checked"]
    assert chk["causes"]["changed_since_check"] is False and "memo" not in chk
    # changer un périmètre et les décisions : signalé pour ces sections seulement
    d2["causes"][0]["scope"] = {"warehouse": "WH-B"}
    d2["decisions"]["selected"] = ["D1", "D2"]
    chk = client.put(f"/api/runs/{rid}/draft", json={"deliverable": d2}).json()["checked"]
    assert chk["causes"]["milestones"] == {"G2": True} and chk["decisions"]["changed_since_check"] is True
    ev = sub(client, rid).json()
    assert ev["checked_state"]["sections"]["causes"]["changed_since_check"] is True


# ---- livraison 2, cycle 3 --------------------------------------------------------------------------------------

def test_affirmer_puis_ecarter_les_vraies_causes_est_une_contradiction(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    qid = q(client, rid, "SELECT warehouse_id, count(*) FROM erp.orders GROUP BY 1")["query_id"]
    d = complete_deliverable()
    for c in d["causes"]:
        c["query_ids"] = [qid]
    base = sub(client, rid, d).json()["score"]["auto"]
    reason = "Cette piste ne tient pas d'après nos requêtes sur les volumes : " + "mot " * 20
    d2 = json.loads(json.dumps(d))
    d2["rejected"] = [{"category": c["category"], "scope": c["scope"], "reason_md": reason, "query_ids": [qid]} for c in d["causes"]]
    ev = sub(client, rid, d2).json()
    causes = next(s for s in ev["sections"] if s["id"] == "causes")
    assert causes["details"]["contradictions"] == 2
    assert any("contradiction" in m for m in causes["missed"]) and any("affirmée" in n for n in causes["notes"])
    assert ev["score"]["auto"] < 0.7 * base, (ev["score"]["auto"], base)
    # écarter une autre catégorie, ou un autre périmètre, n'est pas une contradiction
    d3 = json.loads(json.dumps(d))
    d3["rejected"] = [{"category": "capacite", "scope": {"warehouse": "WH-C"}, "reason_md": reason, "query_ids": [qid]}]
    c3 = next(s for s in sub(client, rid, d3).json()["sections"] if s["id"] == "causes")
    assert c3["details"]["contradictions"] == 0


def test_requetes_d_une_autre_tentative_signalees(client):
    rid1 = client.post("/api/missions/mission-test/runs").json()["run_id"]
    q1 = q(client, rid1, "SELECT warehouse_id, count(*) FROM erp.orders GROUP BY 1")["query_id"]
    sub(client, rid1, complete_deliverable())
    rid2 = client.post("/api/missions/mission-test/runs", json={"new": True}).json()["run_id"]
    q2 = q(client, rid2, "SELECT warehouse_id, count(*) FROM erp.orders GROUP BY 1")["query_id"]
    d = complete_deliverable()
    d["causes"][0]["query_ids"] = [q1, q2]
    d["causes"][1]["query_ids"] = [q1, "q-inventee"]
    client.put(f"/api/runs/{rid2}/draft", json={"deliverable": d})
    dr = client.get(f"/api/runs/{rid2}/draft").json()
    assert dr["foreign_query_ids"] == [q1, "q-inventee"] and "n'appartiennent pas" in dr["foreign_query_message"]
    ev = sub(client, rid2).json()
    assert ev["foreign_query_ids"] == [q1, "q-inventee"] and ev["foreign_query_message"]
    dr = client.put(f"/api/runs/{rid2}/draft", json={"deliverable": complete_deliverable()}).json()
    assert "foreign_query_ids" not in dr or dr["foreign_query_ids"] == []


def test_prochaine_action_suit_l_etat_reel(client):
    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    st = client.get(f"/api/runs/{rid}").json()
    seq = [st["next_action"]["code"]]
    for m in st["inbox"]:
        client.post(f"/api/runs/{rid}/messages/{m['id']}/read")
    # de nouveaux messages peuvent arriver ; on les lit jusqu'à épuisement
    for _ in range(5):
        st = client.get(f"/api/runs/{rid}").json()
        unread = [m for m in st["inbox"] if not m["read"]]
        if not unread:
            break
        for m in unread:
            client.post(f"/api/runs/{rid}/messages/{m['id']}/read")
    seq.append(client.get(f"/api/runs/{rid}").json()["next_action"]["code"])
    q(client, rid, "SELECT count(*) FROM erp.orders")
    st = client.get(f"/api/runs/{rid}").json()
    if any(not m["read"] for m in st["inbox"]):
        for m in st["inbox"]:
            client.post(f"/api/runs/{rid}/messages/{m['id']}/read")
    seq.append(client.get(f"/api/runs/{rid}").json()["next_action"]["code"])
    client.post(f"/api/runs/{rid}/hypotheses", json={"text_md": "H", "status": "ouverte"})
    st = client.get(f"/api/runs/{rid}").json()
    for m in st["inbox"]:
        client.post(f"/api/runs/{rid}/messages/{m['id']}/read")
    na = client.get(f"/api/runs/{rid}").json()["next_action"]
    seq.append(na["code"])
    assert seq[0] == "lire_messages" and seq[1] == "explorer" and seq[2] == "formuler" and seq[3] in {"jalon", "soumettre"}
    assert client.get(f"/api/runs/{rid}").json()["resume"]["next_action"] == na
    sub(client, rid, complete_deliverable())
    assert client.get(f"/api/runs/{rid}").json()["next_action"]["code"] == "lire_evaluation"
