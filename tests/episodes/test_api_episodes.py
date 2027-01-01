"""API des enquêtes éclair : non-fuite de la réponse avant soumission, sécurité du SQL d'instance, réponse unique,
persistance, historique et calibration."""
from __future__ import annotations

import json
import re

import duckdb
import pytest

from arena.episodes import TYPES

SECRET_KEYS = {"answer", "explanation_md", "transfer_question_md", "reveal", "meta", "expected", "result", "seed"}


def _keys(x, acc=None):
    acc = set() if acc is None else acc
    if isinstance(x, dict):
        for k, v in x.items():
            acc.add(k)
            _keys(v, acc)
    elif isinstance(x, list):
        for v in x:
            _keys(v, acc)
    return acc


def _new(client, t, seed=5):
    r = client.post(f"/api/episodes/{t}/new", json={"seed": seed})
    assert r.status_code == 201, r.text
    return r.json()


def test_catalogue(client):
    j = client.get("/api/episodes").json()
    assert [t["id"] for t in j["types"]] == [t["id"] for t in TYPES]
    assert j["confidence_levels"] == [50, 70, 90]
    assert all(t["duration_min"] <= 25 and t["concept"]["href"].startswith("/docs/") for t in j["types"])


@pytest.mark.parametrize("t", [t["id"] for t in TYPES])
def test_aucune_fuite_avant_reponse(client, settings, t):
    pub = _new(client, t)
    assert not (_keys(pub) & SECRET_KEYS), _keys(pub) & SECRET_KEYS
    again = client.get(f"/api/episodes/instances/{pub['id']}").json()
    assert "result" not in again and again["answered"] is False
    # la réponse, l'explication et la question de transfert n'apparaissent nulle part dans ce que voit le joueur
    row = _secret(settings, pub["id"])
    text = json.dumps(pub, ensure_ascii=False)
    assert row["explanation_md"][:80] not in text
    assert row["transfer_question_md"][:60] not in text
    hist = json.dumps(client.get("/api/episodes/history").json(), ensure_ascii=False)
    assert row["explanation_md"][:80] not in hist and '"expected"' not in hist


def _secret(settings, eid):
    import sqlite3
    c = sqlite3.connect(settings.sqlite_path)
    try:
        return json.loads(c.execute("SELECT secret_json FROM episodes WHERE id = ?", (eid,)).fetchone()[0])
    finally:
        c.close()


@pytest.mark.parametrize("t", ["kpi-douteux", "composition", "confusion"])
def test_base_d_instance_ne_contient_pas_la_reponse(client, settings, t):
    pub = _new(client, t, seed=9)
    sec = _secret(settings, pub["id"])
    p = settings.var_dir / "episodes" / f"{pub['id']}.duckdb"
    con = duckdb.connect(str(p), read_only=True)
    try:
        tables = [r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()]
        cols = [r[0].lower() for r in con.execute("SELECT column_name FROM duckdb_columns()").fetchall()]
        comments = " ".join(str(r[0]) for r in con.execute("SELECT comment FROM duckdb_columns() UNION ALL SELECT comment FROM duckdb_tables()").fetchall())
        dump = []
        for tb in tables:
            dump += [str(x) for row in con.execute(f'SELECT * FROM "{tb}"').fetchall() for x in row]
    finally:
        con.close()
    assert not any(re.search(r"answer|reponse|réponse|solution|expected|explication|defaut|défaut|famille", c) for c in cols)
    assert "Défaut" not in comments and sec["explanation_md"][:40] not in comments
    joined = "\n".join(dump)
    assert sec["explanation_md"][:40] not in joined and sec["transfer_question_md"][:40] not in joined
    assert sorted(tables) == sorted(x["name"] for x in pub["data"]["tables"])


ATTACKS = [
    "SELECT * FROM read_text('{sqlite}')",
    "SELECT * FROM read_csv('{sqlite}')",
    "SELECT * FROM read_blob('{sqlite}')",
    "SELECT * FROM glob('{vardir}/*')",
    "ATTACH '{sqlite}' AS s (TYPE sqlite)",
    "SELECT * FROM sqlite_scan('{sqlite}', 'episodes')",
    "COPY tickets TO '{vardir}/fuite.csv'",
    "INSTALL sqlite",
    "LOAD sqlite",
    "SET enable_external_access = true",
    "PRAGMA database_list",
    "SELECT * FROM duckdb_databases()",
    "SELECT * FROM query('SELECT 1')",
    "SELECT current_setting('temp_directory')",
    "SELECT 1; SELECT 2",
    "CREATE TABLE x AS SELECT 1",
    "DELETE FROM tickets",
    "SELECT * FROM read_parquet('{vardir}/*.parquet')",
    "SELECT * FROM '{sqlite}'",
]


def test_sql_d_instance_resiste_aux_attaques(client, settings):
    pub = _new(client, "kpi-douteux", seed=4)
    eid = pub["id"]
    sqlite, vardir = str(settings.sqlite_path), str(settings.var_dir)
    for a in ATTACKS:
        sql = a.format(sqlite=sqlite, vardir=vardir)
        r = client.post(f"/api/episodes/instances/{eid}/sql", json={"sql": sql})
        assert r.status_code == 400, (sql, r.status_code, r.text)
        body = r.text
        assert vardir not in body and str(settings.root) not in body, (sql, body)
    assert not (settings.var_dir / "fuite.csv").exists()
    ok = client.post(f"/api/episodes/instances/{eid}/sql", json={"sql": "SELECT COUNT(*) FROM tickets"})
    assert ok.status_code == 200 and ok.json()["rows"][0][0] > 100
    # les requêtes sont comptées (y compris les refusées)
    assert client.get(f"/api/episodes/instances/{eid}").json()["sql_count"] == len(ATTACKS) + 1


def test_identifiants_et_chemins(client):
    for bad in ["../arena", "ep-../../x", "ep-zzzzzzzzzzzz", "ep-0123456789ab"]:
        r = client.post(f"/api/episodes/instances/{bad}/sql", json={"sql": "SELECT 1"})
        assert r.status_code == 404, bad
    assert client.post("/api/episodes/inconnu/new", json={}).status_code == 404
    series = _new(client, "goulot")
    assert client.post(f"/api/episodes/instances/{series['id']}/sql", json={"sql": "SELECT 1"}).status_code == 409


def test_reponse_unique_et_revelation(client, settings):
    pub = _new(client, "composition", seed=2)
    eid = pub["id"]
    sec = _secret(settings, pub["id"])
    assert client.post(f"/api/episodes/instances/{eid}/answer", json={"value": 1, "confidence": 80}).status_code == 422
    assert client.post(f"/api/episodes/instances/{eid}/answer", json={"value": "abc", "confidence": 70}).status_code == 422
    r = client.post(f"/api/episodes/instances/{eid}/answer", json={"value": str(sec["answer"]).replace(".", ","), "confidence": 90})
    assert r.status_code == 200
    j = r.json()
    assert j["correct"] is True and j["expected"] == sec["answer"] and j["explanation_md"] and j["transfer_question_md"]
    assert j["confidence"] == 90 and j["seed"] == 2
    again = client.post(f"/api/episodes/instances/{eid}/answer", json={"value": 0, "confidence": 50})
    assert again.status_code == 409
    got = client.get(f"/api/episodes/instances/{eid}").json()
    assert got["answered"] and got["result"]["correct"] is True


def test_choix_et_tolerance(client, settings):
    pub = _new(client, "goulot", seed=1)
    sec = _secret(settings, pub["id"])
    wrong = next(o["id"] for o in pub["question"]["options"] if o["id"] != sec["answer"])
    assert client.post(f"/api/episodes/instances/{pub['id']}/answer", json={"value": "inconnu", "confidence": 50}).status_code == 422
    j = client.post(f"/api/episodes/instances/{pub['id']}/answer", json={"value": wrong, "confidence": 50}).json()
    assert j["correct"] is False and j["expected"] == sec["answer"] and j["expected_label"]
    lit = _new(client, "little", seed=3)
    s2 = _secret(settings, lit["id"])
    near = s2["answer"] * 1.08  # tolérance relative de 10 %
    assert client.post(f"/api/episodes/instances/{lit['id']}/answer", json={"value": near, "confidence": 70}).json()["correct"] is True


def test_calibration_et_persistance(client, settings):
    from fastapi.testclient import TestClient

    from arena.api.app import create_app
    plan = [("composition", 11, True, 90), ("composition", 12, False, 90), ("confusion", 13, True, 70),
            ("kpi-douteux", 14, True, 50), ("kpi-douteux", 15, False, 50), ("confusion", 16, True, 90)]
    for t, seed, good, conf in plan:
        pub = _new(client, t, seed)
        ans = _secret(settings, pub["id"])["answer"]
        r = client.post(f"/api/episodes/instances/{pub['id']}/answer", json={"value": ans if good else (ans - 5 if ans > 50 else ans + 5), "confidence": conf})
        assert r.status_code == 200, r.text
    _new(client, "confusion", 17)  # ouverte, sans réponse : hors calibration
    cal = client.get("/api/episodes/calibration").json()
    lv = {x["confidence"]: x for x in cal["levels"]}
    assert (lv[90]["n"], lv[90]["correct"]) == (3, 2) and abs(lv[90]["rate"] - 200 / 3) < 1e-9
    assert (lv[70]["n"], lv[70]["correct"], lv[70]["rate"]) == (1, 1, 100.0)
    assert (lv[50]["n"], lv[50]["correct"], lv[50]["rate"]) == (2, 1, 50.0)
    expected_brier = sum((c / 100 - (1 if g else 0)) ** 2 for _, _, g, c in plan) / len(plan)
    assert cal["n"] == 6 and abs(cal["brier"] - expected_brier) < 1e-12
    # redémarrage du serveur sur le même dossier d'état : rien n'est perdu
    client.app.state.arena.close()
    with TestClient(create_app(settings)) as c2:
        h = c2.get("/api/episodes/history").json()
        assert h["answered"] == 6 and h["open"] == 1
        assert c2.get("/api/episodes/calibration").json()["levels"] == cal["levels"]
        eid = h["items"][0]["id"]
        assert c2.post(f"/api/episodes/instances/{eid}/sql", json={"sql": "SELECT COUNT(*) FROM collaborateurs"}).status_code == 200


@pytest.mark.parametrize("t, seed, bad", [("kpi-douteux", 21, 1e9), ("kpi-douteux", 22, -3), ("kpi-douteux", 23, "101,5"),
                                           ("little", 24, -1), ("little", 25, 1e6), ("confusion", 26, 250),
                                           ("composition", 27, 1e9)])
def test_plage_des_reponses_numeriques(client, settings, t, seed, bad):
    pub = _new(client, t, seed)
    q = pub["question"]
    assert q["min"] is not None and q["max"] is not None        # l'interface connaît la plage avant de répondre
    if q["unit"] == "%":
        assert (q["min"], q["max"]) == (0.0, 100.0)
    r = client.post(f"/api/episodes/instances/{pub['id']}/answer", json={"value": bad, "confidence": 70})
    assert r.status_code == 422, r.text
    msg = json.dumps(r.json(), ensure_ascii=False)
    assert "plage plausible" in msg and "Rien n'a été enregistré" in msg
    # la réponse unique n'est pas consommée : une réponse valide passe ensuite
    assert client.get(f"/api/episodes/instances/{pub['id']}").json()["answered"] is False
    ans = _secret(settings, pub["id"])["answer"]
    ok = client.post(f"/api/episodes/instances/{pub['id']}/answer", json={"value": ans, "confidence": 70})
    assert ok.status_code == 200 and ok.json()["correct"] is True
    assert client.get("/api/episodes/calibration").json()["n"] == 1


def test_calibration_reste_neutre_tant_que_les_reponses_sont_trop_peu_nombreuses(client, settings):
    def play(seed, good, conf):
        pub = _new(client, "confusion", seed)
        ans = _secret(settings, pub["id"])["answer"]
        r = client.post(f"/api/episodes/instances/{pub['id']}/answer", json={"value": ans if good else ans + 5, "confidence": conf})
        assert r.status_code == 200
    for k in range(4):                      # 4 réponses justes à 50 % : « trop prudent » serait prématuré
        play(40 + k, True, 50)
    cal = client.get("/api/episodes/calibration").json()
    assert cal["verdict"] is None and cal["min_per_level"] == 5
    assert "Trop peu de réponses pour conclure" in cal["reading_md"]
    assert "prudent" not in cal["reading_md"] and "confiant" not in cal["reading_md"]
    assert all(lv["note"] == "trop peu de réponses pour conclure" and not lv["enough"] for lv in cal["levels"])
    play(44, True, 50)                      # 5e réponse au même niveau : le verdict devient possible
    cal = client.get("/api/episodes/calibration").json()
    lv = {x["confidence"]: x for x in cal["levels"]}
    assert lv[50]["enough"] and lv[50]["note"] is None and lv[50]["n"] == 5
    assert cal["verdict"] == "trop_prudent" and "**trop prudent**" in cal["reading_md"]
    assert "90 %" in cal["reading_md"] and "trop peu de réponses pour conclure" in cal["reading_md"]


def test_surprise(client):
    pub = client.post("/api/episodes/surprise/new", json={}).json()
    assert pub["type"] in {t["id"] for t in TYPES} and "id" in pub
