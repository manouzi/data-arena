"""Persistance (aucune perte de progression) et règles de déverrouillage du moteur de mission."""
import datetime as dt
import sqlite3
import subprocess
import sys
import textwrap

import pytest

from arena.engine.content import Content, ContentError, validate_inbox, validate_mission
from arena.engine.missions import Conflict, MissionEngine
from arena.engine.store import MIGRATIONS, Store, backup_database


def engine_for(settings, clock=None):
    store = Store(settings.sqlite_path, **({"clock": clock} if clock else {}))
    return MissionEngine(settings, Content(settings.content_dir, settings.sealed_dir), store), store


# -- persistance ------------------------------------------------------------------------

def test_redemarrage_conserve_tout(settings):
    eng, store = engine_for(settings)
    run = eng.start_run("mission-test")
    rid = run["id"]
    store.add_hypothesis(rid, "H", "ouverte", "")
    store.log_query(rid, "SELECT 1", elapsed_ms=1, row_count=1, save_as="ma requête")
    store.set_notes(rid, "notes importantes")
    eng.next_hint(rid)
    store.close()
    eng2, store2 = engine_for(settings)
    st = eng2.state(rid)
    assert st["notes"]["text_md"] == "notes importantes"
    assert len(st["hypotheses"]) == 1 and st["queries"][0]["name"] == "ma requête"
    assert len(st["hints_used"]) == 1
    assert store2.version == len(MIGRATIONS)


def test_processus_tue_sans_fermeture(settings):
    """Chaque écriture est validée immédiatement : un arrêt brutal (os._exit) ne perd rien."""
    import arena.engine
    from pathlib import Path
    root = str(Path(arena.engine.__file__).resolve().parents[2])
    code = textwrap.dedent(f"""
        import os, sys
        sys.path.insert(0, {root!r})
        from arena.engine.store import Store
        s = Store({str(settings.sqlite_path)!r})
        r = s.create_run('mission-test', 'monde-test', 'test')
        s.add_hypothesis(r['id'], 'écrite avant la mort', 'ouverte', '')
        print(r['id'], flush=True)
        os._exit(9)
    """)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 9, out.stderr
    rid = out.stdout.strip()
    store = Store(settings.sqlite_path)
    assert store.get_run(rid) is not None
    assert [h["text_md"] for h in store.list_hypotheses(rid)] == ["écrite avant la mort"]


def test_migrations_idempotentes(settings):
    s = Store(settings.sqlite_path)
    s.migrate(); s.migrate()
    n = sqlite3.connect(settings.sqlite_path).execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]
    assert n == len(MIGRATIONS)
    mode = sqlite3.connect(settings.sqlite_path).execute("PRAGMA journal_mode").fetchone()[0]
    assert mode == "wal"


def test_sauvegardes_rotation(settings):
    s = Store(settings.sqlite_path)
    s.create_run("mission-test", "monde-test", "test")
    s.close()
    bdir = settings.var_dir / "backups"
    for i in range(13):
        backup_database(settings.sqlite_path, bdir, keep=10, stamp=f"20270101-0000{i:02d}")
    files = sorted(p.name for p in bdir.iterdir())
    assert len(files) == 10 and files[0] == "arena-20270101-000003.sqlite"
    # la copie est une base valide qui contient la tentative
    assert sqlite3.connect(bdir / files[-1]).execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


def test_preuve_sans_justification_refusee(settings):
    s = Store(settings.sqlite_path)
    r = s.create_run("mission-test", "monde-test", "test")
    with pytest.raises(ValueError):
        s.save_submission_and_evaluation(r["id"], {}, lambda a, sid, now: {"skills": []},
                                         lambda res: [{"skill": "sql", "score": 1.0, "source": "auto", "evidence_md": ""}])
    # transaction annulée : ni soumission, ni statut « soumise »
    assert s.submissions(r["id"]) == [] and s.get_run(r["id"])["status"] == "en_cours"


# -- déverrouillages ---------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = dt.datetime(2027, 1, 1, 9, 0, tzinfo=dt.timezone.utc)

    def __call__(self):
        self.t += dt.timedelta(seconds=1)
        return self.t.isoformat(timespec="microseconds")


def ids(st):
    return [m["id"] for m in st["inbox"]]


def test_declencheurs(settings):
    clock = Clock()
    eng, store = engine_for(settings, clock)
    rid = eng.start_run("mission-test")["id"]
    st = eng.state(rid)
    assert ids(st) == ["M1"]
    assert [q["id"] for q in st["questions"]["available"]] == ["Q1"]
    # after_message : la lecture de M1 débloque M3
    eng.read_message(rid, "M1")
    assert "M3" in ids(eng.state(rid))
    # after_queries (requêtes réussies seulement)
    store.log_query(rid, "SELEC", elapsed_ms=None, error_kind="syntaxe", error_message="x")
    store.log_query(rid, "SELECT 1", elapsed_ms=1, row_count=1)
    assert "M2" not in ids(eng.state(rid))
    store.log_query(rid, "SELECT 2", elapsed_ms=1, row_count=1)
    assert "M2" in ids(eng.state(rid))
    # after_question
    ans = eng.ask(rid, "Q1")
    assert ans["answer_md"] == "REPONSE-Q1"
    assert "M4" in ids(eng.state(rid))
    # after_document
    eng.read_document(rid, "monde-test", "doc-a")
    assert "M5" in ids(eng.state(rid))
    # after_hypotheses : une suppression ne re-verrouille pas
    h = store.add_hypothesis(rid, "h", "ouverte", "")
    store.delete_hypothesis(h["id"])
    assert "M7" in ids(eng.state(rid))
    # day : jour 1 = lendemain du début
    assert "M6" not in ids(eng.state(rid))
    clock.t += dt.timedelta(days=1)
    assert "M6" in ids(eng.state(rid))
    # Q2 après 3 requêtes réussies
    with pytest.raises(Conflict):
        eng.ask(rid, "Q2")
    store.log_query(rid, "SELECT 3", elapsed_ms=1, row_count=1)
    assert eng.ask(rid, "Q2")["answer_md"] == "REPONSE-Q2"


def test_after_message_sans_lecture_explicite(settings):
    """Sans marquer M1 comme lu, une action ultérieure du joueur suffit à débloquer M3."""
    eng, store = engine_for(settings, Clock())
    rid = eng.start_run("mission-test")["id"]
    assert "M3" not in ids(eng.state(rid))
    store.log_query(rid, "SELECT 1", elapsed_ms=1, row_count=1)
    assert "M3" in ids(eng.state(rid))


def test_indices_un_par_un_dans_l_ordre(settings):
    eng, _ = engine_for(settings)
    rid = eng.start_run("mission-test")["id"]
    got = [eng.next_hint(rid) for _ in range(3)]
    assert [h["id"] for h in got] == ["H1", "H2", "H3"]
    assert [h["remaining"] for h in got] == [2, 1, 0]
    with pytest.raises(Conflict):
        eng.next_hint(rid)


def test_niveaux_vue_systeme(settings):
    eng, store = engine_for(settings)
    rid = eng.start_run("mission-test")["id"]
    v = eng.system_view("monde-test", 2, rid)
    assert v["level"] == 0 and {n["id"] for n in v["nodes"]} == {"n-cmd", "n-prep"}
    for i in range(3):
        store.log_query(rid, f"SELECT {i}", elapsed_ms=1, row_count=1)
    assert eng.system_view_level(rid) == 0
    store.add_hypothesis(rid, "h", "ouverte", "")
    v = eng.system_view("monde-test", None, rid)
    assert v["level"] == 1 and "n-effectifs" in {n["id"] for n in v["nodes"]}
    assert "CANARI-VUE2" not in str(v)
    store.mark_submitted(rid)
    v = eng.system_view("monde-test", None, rid)
    assert v["level"] == 2 and "CANARI-VUE2" in str(v)


def test_jalons(settings):
    eng, store = engine_for(settings)
    rid = eng.start_run("mission-test")["id"]
    r = eng.check_milestone(rid, "m-kpi", 90.0)
    assert r["ok"] is False and r["message_md"] == "Votre recalcul ne correspond pas au chiffre officiel."
    assert eng.check_milestone(rid, "m-kpi", {"value": 0.913})["ok"] is True  # fraction acceptée, tolérance 0,3 pt
    assert eng.check_milestone(rid, "m-kpi", 1)["ok"] is True  # déjà validé : pas de nouvelle tentative décomptée
    assert eng.check_milestone(rid, "m-loc", "WH-B")["ok"] is False
    assert eng.check_milestone(rid, "m-loc", "wh-a")["ok"] is True
    rid2 = eng.start_run("mission-test")["id"]
    eng.check_milestone(rid2, "m-loc", "WH-B"); eng.check_milestone(rid2, "m-loc", "WH-C")
    with pytest.raises(Conflict):
        eng.check_milestone(rid2, "m-loc", "WH-A")  # plafond de tentatives : pas de force brute
    assert eng.check_milestone(rid, "m-act", None)["ok"] is False
    store.log_query(rid, "SELECT 1", elapsed_ms=1); store.log_query(rid, "SELECT 2", elapsed_ms=1)
    assert eng.check_milestone(rid, "m-act", None)["ok"] is True
    assert eng.check_milestone(rid, "m-memo", {"note": 2})["ok"] is None
    ms = {m["id"]: m for m in eng.milestones(rid)}
    assert all(m["done"] for m in ms.values())


# -- validation du contenu ---------------------------------------------------------------

def test_validation_stricte_messages_clairs(settings):
    with pytest.raises(ContentError, match="briefing_md"):
        validate_mission({"id": "x", "world": "w", "title": "t"}, "mission.json")
    with pytest.raises(ContentError, match="déclencheur inconnu"):
        validate_inbox({"messages": [{"id": "a", "from": "f", "subject": "s", "body_md": "b", "trigger": {"apres": 1}}]}, "inbox.json")
    with pytest.raises(ContentError, match="en double"):
        validate_inbox({"messages": [{"id": "a", "from": "f", "subject": "s", "body_md": "b"}] * 2}, "inbox.json")
    p = settings.content_dir / "missions" / "mission-test" / "mission.json"
    p.write_text("{ invalide", encoding="utf-8")
    with pytest.raises(ContentError, match="ligne 1"):
        Content(settings.content_dir, settings.sealed_dir).mission("mission-test")


def test_identifiants_de_chemin_refuses(settings):
    c = Content(settings.content_dir, settings.sealed_dir)
    for bad in ["../sealed", "..", "a/b", "", "%2e%2e"]:
        with pytest.raises(KeyError):
            c.document("monde-test", bad)
        with pytest.raises(KeyError):
            c.mission(bad)


def test_migration_v3_requalifie_les_tentatives_existantes(tmp_path):
    """Base v2 réelle (deux tentatives soumises « evaluated ») : après migration, une seule reste évaluée."""
    import sqlite3

    from arena.engine.store import MIGRATIONS
    p = tmp_path / "v2.sqlite"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL)")
    for i, script in enumerate(MIGRATIONS[:2], start=1):
        for stmt in [s for s in script.split(";") if s.strip()]:
            c.execute(stmt)
        c.execute("INSERT INTO schema_version VALUES (?, 'x')", (i,))
    for rid, created, sub in (("r1", "2026-01-01T00:00:00", "2026-01-01T01:00:00"), ("r2", "2026-01-02T00:00:00", "2026-01-02T01:00:00")):
        c.execute("INSERT INTO runs (id, mission_id, profile, status, created_at, updated_at, submitted_at) VALUES (?,?,?,?,?,?,?)",
                  (rid, "m", "test", "soumise", created, created, sub))
        c.execute("INSERT INTO submissions (id, run_id, attempt, deliverable_json, submitted_at, mode) VALUES (?,?,?,?,?,?)",
                  ("s" + rid, rid, 1, "{}", sub, "evaluated"))
    c.execute("INSERT INTO runs (id, mission_id, profile, status, created_at, updated_at) VALUES ('r3','m','test','en_cours',"
              "'2026-01-03T00:00:00','2026-01-03T00:00:00')")
    c.commit()
    c.close()
    s = Store(p)
    assert s.version == len(MIGRATIONS)  # v3 puis les migrations suivantes (v4 : enquêtes éclair)
    assert {r["id"]: r["mode"] for r in s.list_runs()} == {"r1": "evaluated", "r2": "training", "r3": "training"}
    assert {x["run_id"]: x["mode"] for x in s._all("SELECT run_id, mode FROM submissions")} == {"r1": "evaluated", "r2": "training"}
    assert s.open_run("m")["id"] == "r3" and s.create_run("m", None, "test")["mode"] == "training"
    s.close()
