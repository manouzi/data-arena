"""Parcours complet d'un joueur par l'API (TestClient) : démarrer → enquêter → soumettre → corrigé → progression → labo."""
import pytest
from fastapi.testclient import TestClient

from arena.api.app import create_app
from env import LONG_JUSTIF, LONG_MEMO


@pytest.fixture
def client(settings, fake_sim):
    app = create_app(settings)
    with TestClient(app) as c:
        yield c


def q(client, rid, sql, **kw):
    return client.post("/api/sql/query", json={"run_id": rid, "sql": sql, **kw})


def test_parcours_complet(client, fake_sim):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["data_ready"] and h["profile"] == "test" and h["simulation_available"]
    assert client.get("/api/worlds").json()[0]["id"] == "monde-test"
    assert client.get("/api/worlds/monde-test").json()["name"] == "Atelier Test"
    docs = client.get("/api/worlds/monde-test/documents").json()
    assert [d["id"] for d in docs] == ["doc-a", "doc-b"] and docs[1]["title"] == "Procédure B"
    cat = {m["id"]: m for m in client.get("/api/missions").json()}
    assert cat["mission-test"]["runs"] == 0 and "mission-grille" in cat
    m = client.get("/api/missions/mission-test").json()
    assert m["transfer_question"]["question_md"].startswith("Où avez-vous")
    assert all("check" not in ms for ms in m["milestones"]) and m["milestones"][1]["options"] == ["WH-A", "WH-B", "WH-C"]

    rid = client.post("/api/missions/mission-test/runs").json()["run_id"]
    st = client.get(f"/api/runs/{rid}").json()
    assert st["status"] == "en_cours" and [x["id"] for x in st["inbox"]] == ["M1"]

    # document lu avec run_id → déclencheur after_document
    assert client.get(f"/api/worlds/monde-test/documents/doc-a?run_id={rid}").json()["body_md"].startswith("# Note A")
    assert "M5" in [x["id"] for x in client.get(f"/api/runs/{rid}").json()["inbox"]]

    # SQL : succès, erreur pédagogique, journal
    r = q(client, rid, "SELECT warehouse_id, count(*) AS n FROM erp.orders GROUP BY 1 ORDER BY 1", save_as="volumes par entrepôt")
    assert r.status_code == 200
    body = r.json()
    assert body["columns"] == ["warehouse_id", "n"] and body["row_count"] == 3 and body["query_id"]
    q_ok1 = body["query_id"]
    bad = q(client, rid, "SELECT * FROM orders")
    assert bad.status_code == 400
    err = bad.json()
    assert err["error"]["kind"] == "table_inconnue" and "erp.orders" in err["error"]["hint"] and err["query_id"]
    q_ok2 = q(client, rid, "SELECT count(*) FROM tms.shipments WHERE region_id = 'REG-2'").json()["query_id"]
    q(client, rid, "SELECT 1")
    journal = client.get(f"/api/runs/{rid}/queries").json()
    assert len(journal) == 4 and sum(1 for x in journal if not x["ok"]) == 1
    assert [x["name"] for x in client.get(f"/api/runs/{rid}/queries?saved_only=true").json()] == ["volumes par entrepôt"]
    assert client.patch(f"/api/runs/{rid}/queries/{q_ok2}", json={"name": "REG-2"}).json()["saved"] is True
    # sans run_id : exécutée, non journalisée
    assert client.post("/api/sql/query", json={"sql": "SELECT 1"}).json()["query_id"] is None

    # schéma
    sch = client.get("/api/sql/schema").json()
    assert sch["max_rows"] == 10000 and any(s["name"] == "bi" for s in sch["schemas"])

    # hypothèses CRUD
    hyp = client.post(f"/api/runs/{rid}/hypotheses", json={"text_md": "Capacité WH-A", "status": "ouverte"}).json()
    assert client.patch(f"/api/runs/{rid}/hypotheses/{hyp['id']}", json={"status": "confirmee", "evidence_md": "q1"}).json()["status"] == "confirmée"
    assert client.patch(f"/api/runs/{rid}/hypotheses/{hyp['id']}", json={"status": "peut-être"}).status_code == 422
    h2 = client.post(f"/api/runs/{rid}/hypotheses", json={"text_md": "Météo", "status": "écartée"}).json()
    assert client.delete(f"/api/runs/{rid}/hypotheses/{h2['id']}").json()["deleted"]
    assert len(client.get(f"/api/runs/{rid}/hypotheses").json()) == 1
    assert client.get(f"/api/runs/{rid}/hypotheses/{h2['id']}").status_code == 404

    # notes
    assert client.put(f"/api/runs/{rid}/notes", json={"text_md": "piste transport"}).json()["text_md"] == "piste transport"
    assert client.get(f"/api/runs/{rid}/notes").json()["text_md"] == "piste transport"

    # questions
    st = client.get(f"/api/runs/{rid}").json()
    assert {x["id"] for x in st["questions"]["available"]} == {"Q1", "Q2"}  # Q2 après 3 requêtes réussies
    assert client.post(f"/api/runs/{rid}/questions/Q1").json()["answer_md"] == "REPONSE-Q1"
    assert client.post(f"/api/runs/{rid}/questions/QX").status_code == 404
    assert client.post(f"/api/runs/{rid}/messages/M1/read").json()["read"]
    assert client.post(f"/api/runs/{rid}/messages/M9/read").status_code == 404
    assert st["system_view_level"] == 1
    assert client.get(f"/api/worlds/monde-test/system-view?level=2&run_id={rid}").json()["level"] == 1

    # indice et jalon
    assert client.post(f"/api/runs/{rid}/hints").json()["id"] == "H1"
    assert client.post(f"/api/runs/{rid}/milestones/m-kpi/check", json={"answer": 91.2}).json()["ok"] is True

    # avant soumission : pas d'évaluation
    assert client.get(f"/api/runs/{rid}/evaluation").status_code == 409

    deliverable = {
        "kpi": {"definition_id": "livraison_reelle", "definition_md": "date de livraison effective", "official_value_check": 91.2,
                "corrected_value": 86.1, "month": "2026-05"},
        "causes": [{"category": "Capacité de préparation", "scope": {"warehouse": "WH-A"}, "start_month": "2026-02", "impact_pts": 3,
                    "confidence": "haute", "evidence_md": "…", "query_ids": [q_ok1]},
                   {"category": "donnees", "scope": {"warehouse": "WH-B"}, "start_month": "2026-01", "impact_pts": 0.5,
                    "confidence": "basse", "evidence_md": "…", "query_ids": [q_ok1]}],
        "rejected": [{"category": "meteo", "scope": {"region": "REG-2"}, "reason_md": "…", "query_ids": [q_ok2]}],
        "decisions": {"selected": ["D1"], "justification_md": LONG_JUSTIF},
        "memo_md": LONG_MEMO, "transfer_md": "Dans une usine.",
        "self_assessment": {"memo_clarte": 2, "memo_chiffres": 3, "transfert_mecanisme": 1},
    }
    assert client.post(f"/api/runs/{rid}/submit", json={"causes": "pas une liste", "confirm_reveal": True}).status_code == 422
    # sans confirmation explicite : rien n'est révélé
    r = client.post(f"/api/runs/{rid}/submit", json={"deliverable": deliverable})
    assert r.status_code == 422 and [m["field"] for m in r.json()["missing"]] == ["confirm_reveal"]
    assert client.get(f"/api/runs/{rid}/evaluation").status_code == 409
    res = client.post(f"/api/runs/{rid}/submit", json={"deliverable": deliverable, "confirm_reveal": True})
    assert res.status_code == 200, res.text
    ev = res.json()
    assert ev["attempt"] == 1 and ev["debrief_available"]
    secs = {s["id"]: s for s in ev["sections"]}
    assert secs["kpi"]["score"] == 1.0 and secs["rejected"]["score"] == 1.0
    assert 0.4 < secs["causes"]["score"] < 0.7  # C1 trouvée (libellé de catégorie accepté), C2 manquée, une cause non étayée
    # décisions modulées par le diagnostic : × max(0,3 ; score des causes)
    assert secs["decisions"]["score"] == pytest.approx(0.75 * secs["causes"]["score"], abs=1e-3) and fake_sim.calls["evaluate"] == 1
    assert secs["decisions"]["details"]["diagnosis_factor"] == pytest.approx(secs["causes"]["score"], abs=1e-3)
    # aucun paramètre interne de notation dans l'évaluation servie
    assert "per_cause" not in secs["causes"]["details"] and "reference_gain_pts" not in secs["decisions"]["details"]
    assert ev["self_assessment"]["memo_clarte"] == 2 and ev["deliverable_source"] == "body"
    assert ev["hints_used"] == [{"id": "H1", "tier": 1}]

    full = client.get(f"/api/runs/{rid}/evaluation").json()
    assert "91,2 %" in full["debrief_md"] and "CANARI-CORRIGE" in full["debrief_md"]
    assert len(full["hints_all"]) == 3
    assert client.get(f"/api/worlds/monde-test/system-view?run_id={rid}").json()["level"] == 2

    # deuxième tentative : historique conservé
    deliverable["causes"].append({"category": "transport", "scope": {"carrier": "CAR-X"}, "start_month": "2026-03", "impact_pts": 2,
                                  "confidence": "moyenne", "query_ids": [q_ok2]})
    ev2 = client.post(f"/api/runs/{rid}/submit", json=deliverable | {"confirm_reveal": True}).json()  # forme historique
    assert ev2["attempt"] == 2 and ev2["score"]["auto"] > ev["score"]["auto"]
    assert ev["mode"] == "evaluated" and ev2["mode"] == "training" and "exclue" in ev2["mode_note"]
    hist = client.get(f"/api/runs/{rid}/evaluation").json()["history"]
    assert [(x["attempt"], x["mode"]) for x in hist] == [(1, "evaluated"), (2, "training")]

    # progression : preuves datées, jamais de compétence sans preuve
    prog = client.get("/api/progress").json()
    sk = {s["skill"]: s for s in prog["skills"]}
    assert sk["kpi"]["evidence_count"] == 1 and sk["kpi"]["status"] == "maitrisee"  # la tentative d'entraînement ne compte pas
    assert sk["modeling"]["status"] == "non_evaluee" and sk["modeling"]["evidence"] == []
    assert sk["communication"]["level_auto"] is None and sk["communication"]["status"] in {"declaree", "a_retravailler"}
    assert all(e["evidence_md"] for s in prog["skills"] for e in s["evidence"])
    assert prog["history"][0]["status"] == "soumise"

    # rapport portfolio
    rep = client.get(f"/api/runs/{rid}/report.html")
    assert rep.status_code == 200 and rep.headers["content-type"].startswith("text/html")
    assert "Évaluation (tentative 2)" in rep.text and "<script" not in rep.text and "http" not in rep.text.split("<main>")[1]

    # laboratoire : le modèle du monde s'ouvre après soumission
    models = {m["id"]: m for m in client.get("/api/lab/models").json()["models"]}
    assert models["ecole"]["available"] and models["monde"]["available"]
    r1 = client.post("/api/lab/run", json={"model": "ecole", "overrides": {"staff_extra": 2}, "seed": 7,
                                           "start": "2026-06-01", "end": "2026-06-10"}).json()
    assert len(r1["series"]["dates"]) == 10 and not r1["cached"]
    again = client.post("/api/lab/run", json={"model": "ecole", "overrides": {"staff_extra": 2}, "seed": 7,
                                              "start": "2026-06-01", "end": "2026-06-10"}).json()
    assert again["cached"] and again["series"] == r1["series"]
    cmp_ = client.post("/api/lab/compare", json={"model": "monde", "seed": 7, "start": "2026-06-01", "end": "2026-06-10",
                                                 "scenarios": [{"label": "+2 ETP", "overrides": {"staff_extra": 2}},
                                                               {"label": "premium", "overrides": {"premium_carrier": True}}]}).json()
    assert cmp_["same_seed"] and [r["seed"] for r in cmp_["results"]] == [7, 7, 7]
    assert cmp_["results"][1]["delta_vs_first"]["otd_true"] == pytest.approx(0.02)
    bad = client.post("/api/lab/run", json={"model": "ecole", "overrides": {"staff_extra": 99}})
    assert bad.status_code == 422 and "bornes" in bad.json()["detail"]
    assert client.post("/api/lab/run", json={"model": "ecole", "overrides": {"inconnu": 1}}).status_code == 422
    assert client.post("/api/lab/run", json={"model": "nope"}).status_code == 422


def test_labo_monde_verrouille_avant_soumission(client):
    models = {m["id"]: m for m in client.get("/api/lab/models").json()["models"]}
    assert models["ecole"]["available"] and not models["monde"]["available"] and "levers" not in models["monde"]
    assert client.post("/api/lab/run", json={"model": "monde"}).status_code == 403


def test_sans_moteur_de_simulation(settings, no_sim):
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/health").json()["simulation_available"] is False
        lm = c.get("/api/lab/models").json()
        assert lm["simulation_available"] is False and not any(m["available"] for m in lm["models"])
        assert c.post("/api/lab/run", json={"model": "ecole"}).status_code == 503
        rid = c.post("/api/missions/mission-test/runs").json()["run_id"]
        from env import complete_deliverable
        ev = c.post(f"/api/runs/{rid}/submit", json={"confirm_reveal": True, "deliverable": complete_deliverable()}).json()
        dec = next(s for s in ev["sections"] if s["id"] == "decisions")
        causes = next(s for s in ev["sections"] if s["id"] == "causes")
        assert dec["score"] == pytest.approx(0.6 * max(0.3, causes["score"]), abs=1e-3) and any("statique" in n for n in dec["notes"])


def test_donnees_absentes(settings, fake_sim):
    settings.duckdb_path().unlink()
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/health").json()["data_ready"] is False
        r = c.post("/api/sql/query", json={"sql": "SELECT 1"})
        assert r.status_code == 503 and "bin/arena generate" in r.json()["detail"]


def test_redemarrage_de_l_application(settings, fake_sim):
    with TestClient(create_app(settings)) as c:
        rid = c.post("/api/missions/mission-test/runs").json()["run_id"]
        c.post(f"/api/runs/{rid}/hypotheses", json={"text_md": "persistante"})
        c.put(f"/api/runs/{rid}/notes", json={"text_md": "n"})
    with TestClient(create_app(settings)) as c:
        st = c.get(f"/api/runs/{rid}").json()
        assert st["hypotheses"][0]["text_md"] == "persistante" and st["notes"]["text_md"] == "n"
    assert len(list((settings.var_dir / "backups").glob("arena-*.sqlite"))) >= 1


def test_statique_et_hote(client):
    assert "app test" in client.get("/").text
    assert "portail test" in client.get("/docs/").text
    assert client.get("/api/inexistante").status_code == 404
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
