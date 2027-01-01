"""Non-fuite des secrets : aucune route ne renvoie grille, indices, corrigé, vue scellée ou vérité avant soumission.

Méthode : des « canaris » (chaînes uniques) sont plantés dans chaque fichier scellé des fixtures ; on appelle
**toutes** les routes déclarées par l'application (énumérées automatiquement) et on vérifie qu'aucun canari n'apparaît.
"""
import re

import pytest
from env import CANARIES
from fastapi.testclient import TestClient
from starlette.routing import Mount, Route

from arena.api.app import create_app

SKIP = {("POST", "/api/runs/{run_id}/hints"), ("POST", "/api/runs/{run_id}/submit")}  # révélations volontaires, testées à part


@pytest.fixture
def ctx(settings, fake_sim):
    app = create_app(settings)
    with TestClient(app) as c:
        rid = c.post("/api/missions/mission-test/runs").json()["run_id"]
        # un peu d'activité pour débloquer le maximum de contenu non scellé
        qid = c.post("/api/sql/query", json={"run_id": rid, "sql": "SELECT 1", "save_as": "x"}).json()["query_id"]
        for i in range(4):
            c.post("/api/sql/query", json={"run_id": rid, "sql": f"SELECT {i}"})
        hid = c.post(f"/api/runs/{rid}/hypotheses", json={"text_md": "h"}).json()["id"]
        yield app, c, {"run_id": rid, "world_id": "monde-test", "mission_id": "mission-test", "doc_id": "doc-a",
                       "qid": "Q1", "mid": "M1", "hid": hid, "milestone_id": "m-kpi", "rest": "x"}, qid


BODIES = {
    "/api/sql/query": {"sql": "SELECT 1"},
    "/api/runs/{run_id}/hypotheses": {"text_md": "t"},
    "/api/runs/{run_id}/hypotheses/{hid}": {"status": "ouverte"},
    "/api/runs/{run_id}/notes": {"text_md": "n"},
    "/api/runs/{run_id}/milestones/{milestone_id}/check": {"answer": 50},
    "/api/lab/run": {"model": "ecole"},
    "/api/lab/compare": {"model": "ecole", "scenarios": [{"label": "a", "overrides": {}}]},
    "/api/runs/{run_id}/queries/{qid}": {"name": "n"},
}


def _assert_clean(text: str, where: str):
    for c in CANARIES:
        assert c not in text, f"{c} exposé par {where}"


def test_aucune_route_ne_fuit_avant_soumission(ctx):
    app, c, params, qid = ctx
    seen = 0
    for route in app.routes:
        if not isinstance(route, Route) or not route.path.startswith("/api"):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            if (method, route.path) in SKIP:
                continue
            p = dict(params)
            if route.path == "/api/runs/{run_id}/queries/{qid}":
                p["qid"] = qid
            url = re.sub(r"\{(\w+)(?::path)?\}", lambda m: p[m.group(1)], route.path)
            for extra in ("", f"?run_id={params['run_id']}&level=2"):
                if method in {"GET", "DELETE"}:
                    r = c.request(method, url + extra)
                else:
                    r = c.request(method, url + extra, json=BODIES.get(route.path, {}))
                _assert_clean(r.text, f"{method} {url}{extra} → {r.status_code}")
                seen += 1
    assert seen > 50
    # le rapport et l'évaluation restent fermés
    assert c.get(f"/api/runs/{params['run_id']}/evaluation").status_code == 409
    _assert_clean(c.get(f"/api/runs/{params['run_id']}/report.html").text, "rapport")


def test_reponses_des_questions_pas_avant_d_etre_posees(ctx):
    _, c, p, _ = ctx
    st = c.get(f"/api/runs/{p['run_id']}").text
    assert "REPONSE-Q1" not in st and "REPONSE-Q2" not in st
    assert "REPONSE-Q1" not in c.get("/api/missions/mission-test").text


def test_indices_un_seul_a_la_fois(ctx):
    _, c, p, _ = ctx
    r = c.post(f"/api/runs/{p['run_id']}/hints").text
    assert "CANARI-INDICE-1" in r and "CANARI-INDICE-2" not in r and "CANARI-INDICE-3" not in r
    st = c.get(f"/api/runs/{p['run_id']}").json()
    assert st["hints_remaining"] == 2
    text = str(st)
    assert "CANARI-INDICE-2" not in text and "CANARI-INDICE-3" not in text


def test_chemins_detournes_vers_sealed_ou_data(ctx, settings):
    app, c, p, _ = ctx
    mounts = [r.path for r in app.routes if isinstance(r, Mount)]
    assert set(mounts) <= {"/docs", "/shared", ""}
    for url in ["/../sealed/missions/mission-test/answer-key.json", "/%2e%2e/sealed/missions/mission-test/hints.json",
                "/docs/../../../sealed/missions/mission-test/debrief.md", "/docs/%2e%2e/%2e%2e/%2e%2e/data/test/truth.json",
                "/..%2f..%2f..%2fdata/test/truth.json", "/api/worlds/monde-test/documents/..%2f..%2f..%2f..%2fsealed",
                "/api/worlds/..%2f..%2fsealed/documents", "/api/missions/..%2f..%2fsealed%2fmissions%2fmission-test",
                "/sealed/missions/mission-test/answer-key.json", "/data/test/truth.json", "/var/arena.sqlite",
                "/api/worlds/monde-test/documents/doc-a%00.json"]:
        r = c.get(url)
        _assert_clean(r.text, url)
        assert r.status_code in {400, 404}, (url, r.status_code)


def test_apres_soumission_le_corrige_devient_accessible(ctx):
    _, c, p, _ = ctx
    from env import complete_deliverable
    assert c.post(f"/api/runs/{p['run_id']}/submit", json={"memo_md": "m"}).status_code == 422  # incomplet : rien n'est révélé
    assert "CANARI-CORRIGE" not in c.get(f"/api/runs/{p['run_id']}/evaluation").text
    assert c.post(f"/api/runs/{p['run_id']}/submit", json={"confirm_reveal": True, "deliverable": complete_deliverable()}).status_code == 200
    full = c.get(f"/api/runs/{p['run_id']}/evaluation").text
    assert "CANARI-CORRIGE" in full
