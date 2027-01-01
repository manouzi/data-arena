"""Mission à grille structurée par l'API : options de décision masquées, jalons tracés, précision, reprise, version du moteur."""
import json

import pytest
from env import CANARIES, complete_deliverable
from fastapi.testclient import TestClient

from arena.api.app import create_app


@pytest.fixture
def client(settings, fake_sim):
    (settings.data_dir / settings.profile / "manifest.json").write_text(json.dumps({"engine_version": "sim-9.9"}), encoding="utf-8")
    with TestClient(create_app(settings)) as c:
        yield c


def clean(text):
    return not any(c in text for c in CANARIES)


def test_parcours_grille(client):
    m = client.get("/api/missions/mission-grille").json()
    assert m["decision_options"] == [] and m["decision_options_locked"] and m["decision_options_count"] == 3
    assert [x["check_kind"] for x in m["milestones"]] == ["grid"] * 5 and clean(json.dumps(m))
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    st = client.get(f"/api/runs/{rid}").json()
    assert st["engine_version"] == "sim-9.9" and st["decision_options_locked"] and st["decision_options"] == []
    assert st["resume"]["next_milestone"] == "G1" and st["resume"]["last_milestone"] is None

    # question : la précision n'arrive qu'avec la réponse
    assert "PRECISION-G1" not in json.dumps(st)
    ans = client.post(f"/api/runs/{rid}/questions/q01").json()
    assert ans["precision"] == "PRECISION-G1"

    # jalon G2 : moins de causes que le seuil → refus sans consommer de vérification
    r = client.post(f"/api/runs/{rid}/milestones/G2/check", json={"answer": {"causes": [{"scope": {"warehouse": "WH-A"}}]}})
    assert r.status_code == 409 and "au moins 2 causes" in r.json()["detail"]
    # puis échec agrégé (aucun statut « partiel » par cause), puis réussite : messages de la grille remplis
    r = client.post(f"/api/runs/{rid}/milestones/G2/check",
                    json={"answer": {"causes": [{"scope": {"warehouse": "WH-A"}}, {"scope": {"warehouse": "WH-Z"}}]}}).json()
    assert r["ok"] is False and r["partial"] is False and r["message_md"] == "1 périmètre(s) sur 2 correspondent." and clean(json.dumps(r))
    assert client.get(f"/api/runs/{rid}").json()["decision_options_locked"]
    r = client.post(f"/api/runs/{rid}/milestones/G2/check",
                    json={"answer": {"causes": [{"scope": {"warehouse": "WH-A"}}, {"scope": {"carrier": "CAR-X"}}]}}).json()
    assert r["ok"] is True and r["message_md"] == "2 périmètres correspondent." and r["attempts"] == 2 and r["max_attempts"] == 5
    st = client.get(f"/api/runs/{rid}").json()
    assert not st["decision_options_locked"] and [d["id"] for d in st["decision_options"]] == ["D1", "D2", "D3"]
    assert [d["id"] for d in client.get(f"/api/missions/mission-grille?run_id={rid}").json()["decision_options"]] == ["D1", "D2", "D3"]
    assert st["resume"]["last_milestone"]["id"] == "G2" and st["resume"]["last_milestone"]["ok"] is True
    ms = {x["id"]: x for x in client.get(f"/api/runs/{rid}/milestones").json()}
    assert ms["G2"]["done"] and ms["G2"]["section"] == "causes"
    for _ in range(3):
        client.post(f"/api/runs/{rid}/milestones/G1/check", json={"answer": {"kpi": {"official_value_check": 10}}})
    client.post(f"/api/runs/{rid}/milestones/G1/check", json={"answer": {"kpi": {"official_value_check": 10}}})
    client.post(f"/api/runs/{rid}/milestones/G1/check", json={"answer": {"kpi": {"official_value_check": 10}}})
    assert client.post(f"/api/runs/{rid}/milestones/G1/check", json={"answer": {"kpi": {"official_value_check": 91.2}}}).status_code == 409

    # soumission : évaluation structurée, corrigé avec |abs
    qid = client.post("/api/sql/query", json={"run_id": rid, "sql": "SELECT warehouse_id, count(*) FROM erp.orders GROUP BY 1"}).json()["query_id"]
    d = complete_deliverable()
    d["causes"][0]["query_ids"] = [qid]
    d["decisions"]["free_text_md"] = "Idée libre."
    ev = client.post(f"/api/runs/{rid}/submit", json={"confirm_reveal": True, "deliverable": d,
                                                      "self_assessment": {"constat": 2, "limites": 2, "decision_libre": 2}}).json()
    assert ev["grid_format"] == "structured" and ev["engine_version"] == "sim-9.9" and ev["mode"] == "evaluated"
    assert {s["id"] for s in ev["sections"]} >= {"kpi", "causes", "rejected", "decisions", "memo", "decision_free"}
    full = client.get(f"/api/runs/{rid}/evaluation").json()
    assert "Impact : 3,0 pt" in full["debrief_md"]

    # grille d'auto-évaluation du mémo : exposée seulement avec une tentative soumise, puis notée après coup
    crit = client.get(f"/api/missions/mission-grille?run_id={rid}").json()["self_assessment_criteria"]
    assert crit and all({"id", "label", "max"} <= set(c) for c in crit)
    assert "self_assessment_criteria" not in client.get("/api/missions/mission-grille").json()
    r = client.put(f"/api/runs/{rid}/self-assessment", json={"self_assessment": {c["id"]: c["max"] for c in crit}})
    assert r.status_code == 200 and r.json()["section"]["id"] == "memo" and r.json()["section"]["score"] == 1.0
    memo = next(s for s in client.get(f"/api/runs/{rid}/evaluation").json()["latest"]["sections"] if s["id"] == "memo")
    assert memo["score"] == 1.0 and memo["available"] is not False


def test_auto_evaluation_refusee_avant_soumission(client):
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    assert "self_assessment_criteria" not in client.get(f"/api/missions/mission-grille?run_id={rid}").json()
    assert client.put(f"/api/runs/{rid}/self-assessment", json={"self_assessment": {"constat": 2}}).status_code == 409


def test_grille_sans_fuite_avant_soumission(client):
    rid = client.post("/api/missions/mission-grille/runs").json()["run_id"]
    for url in [f"/api/runs/{rid}", "/api/missions/mission-grille", f"/api/runs/{rid}/milestones", f"/api/runs/{rid}/report.html",
                "/api/missions", "/api/progress"]:
        assert clean(client.get(url).text), url
    r = client.post(f"/api/runs/{rid}/milestones/G3/check", json={"answer": {"causes": []}})
    assert clean(r.text)
