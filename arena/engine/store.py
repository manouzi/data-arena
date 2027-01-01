"""Persistance locale de la progression (SQLite de la bibliothèque standard).

- Fichier ``var/arena.sqlite`` en mode WAL, ``synchronous=FULL`` : chaque écriture est validée
  (commit) immédiatement ; tuer l'application ne perd rien de ce qui a été confirmé au joueur.
- Schéma versionné : table ``schema_version`` + liste ordonnée ``MIGRATIONS`` (on ajoute, on ne
  modifie jamais une migration publiée).
- Sauvegarde horodatée au démarrage (API ``backup`` de SQLite, cohérente même en WAL),
  conservation des N dernières.
"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable

MIGRATIONS: list[str] = [
    # v1 — schéma initial
    """
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        mission_id TEXT NOT NULL,
        world_id TEXT,
        profile TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'en_cours',      -- en_cours | soumise
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        submitted_at TEXT,
        notes_md TEXT NOT NULL DEFAULT '',
        notes_updated_at TEXT
    );
    CREATE TABLE queries (
        id TEXT PRIMARY KEY,
        run_id TEXT REFERENCES runs(id),
        sql TEXT NOT NULL,
        created_at TEXT NOT NULL,
        elapsed_ms INTEGER,
        row_count INTEGER,
        truncated INTEGER NOT NULL DEFAULT 0,
        columns_json TEXT,
        error_kind TEXT,
        error_message TEXT,
        saved INTEGER NOT NULL DEFAULT 0,
        name TEXT
    );
    CREATE INDEX queries_run ON queries(run_id, created_at);
    CREATE TABLE hypotheses (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        text_md TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'ouverte',
        evidence_md TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE notes_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES runs(id),
        text_md TEXT NOT NULL,
        saved_at TEXT NOT NULL
    );
    CREATE TABLE hints_used (
        run_id TEXT NOT NULL REFERENCES runs(id),
        hint_id TEXT NOT NULL,
        tier INTEGER,
        used_at TEXT NOT NULL,
        PRIMARY KEY (run_id, hint_id)
    );
    CREATE TABLE questions_asked (
        run_id TEXT NOT NULL REFERENCES runs(id),
        question_id TEXT NOT NULL,
        asked_at TEXT NOT NULL,
        PRIMARY KEY (run_id, question_id)
    );
    CREATE TABLE unlocked_messages (
        run_id TEXT NOT NULL REFERENCES runs(id),
        message_id TEXT NOT NULL,
        unlocked_at TEXT NOT NULL,
        read_at TEXT,
        PRIMARY KEY (run_id, message_id)
    );
    CREATE TABLE documents_read (
        run_id TEXT NOT NULL REFERENCES runs(id),
        doc_id TEXT NOT NULL,
        read_at TEXT NOT NULL,
        PRIMARY KEY (run_id, doc_id)
    );
    CREATE TABLE milestone_checks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES runs(id),
        milestone_id TEXT NOT NULL,
        answer_json TEXT NOT NULL,
        ok INTEGER,
        checked_at TEXT NOT NULL
    );
    CREATE TABLE submissions (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        attempt INTEGER NOT NULL,
        deliverable_json TEXT NOT NULL,
        submitted_at TEXT NOT NULL
    );
    CREATE TABLE evaluations (
        id TEXT PRIMARY KEY,
        submission_id TEXT NOT NULL REFERENCES submissions(id),
        run_id TEXT NOT NULL REFERENCES runs(id),
        attempt INTEGER NOT NULL,
        result_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE skill_evidence (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        skill TEXT NOT NULL,
        score REAL NOT NULL CHECK (score >= 0 AND score <= 1),
        source TEXT NOT NULL CHECK (source IN ('auto','self')),
        run_id TEXT NOT NULL REFERENCES runs(id),
        evaluation_id TEXT REFERENCES evaluations(id),
        section TEXT,
        evidence_md TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX skill_evidence_skill ON skill_evidence(skill, created_at);
    """,
    # v2 — version du moteur de données par tentative ; mode des soumissions (evaluated | training)
    """
    ALTER TABLE runs ADD COLUMN engine_version TEXT;
    ALTER TABLE submissions ADD COLUMN mode TEXT NOT NULL DEFAULT 'evaluated'
    """,
    # v3 — mode autoritaire par tentative, analyse des requêtes (preuves), brouillon serveur, jalons par mission.
    # Les données existantes sont requalifiées sans rien supprimer : seule la première soumission d'une mission
    # reste « evaluated » ; les tentatives créées après une soumission de la même mission deviennent « training ».
    """
    ALTER TABLE runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'evaluated';
    UPDATE runs SET mode = 'training' WHERE EXISTS (
        SELECT 1 FROM submissions s JOIN runs r2 ON r2.id = s.run_id
        WHERE r2.mission_id = runs.mission_id AND s.submitted_at < runs.created_at);
    UPDATE submissions SET mode = 'training' WHERE id <> (
        SELECT s2.id FROM submissions s2 JOIN runs r2 ON r2.id = s2.run_id
        WHERE r2.mission_id = (SELECT r3.mission_id FROM runs r3 WHERE r3.id = submissions.run_id)
        ORDER BY s2.submitted_at, s2.rowid LIMIT 1);
    UPDATE runs SET mode = 'training' WHERE mode = 'evaluated' AND id NOT IN (
        SELECT run_id FROM submissions WHERE mode = 'evaluated') AND mission_id IN (
        SELECT r.mission_id FROM submissions s JOIN runs r ON r.id = s.run_id WHERE s.mode = 'evaluated');
    ALTER TABLE queries ADD COLUMN tables_json TEXT;
    ALTER TABLE queries ADD COLUMN aggregates INTEGER;
    ALTER TABLE queries ADD COLUMN metadata INTEGER;
    ALTER TABLE milestone_checks ADD COLUMN mission_id TEXT;
    ALTER TABLE milestone_checks ADD COLUMN draft_version INTEGER;
    ALTER TABLE milestone_checks ADD COLUMN answer_hash TEXT;
    UPDATE milestone_checks SET mission_id = (SELECT mission_id FROM runs WHERE runs.id = milestone_checks.run_id);
    CREATE INDEX milestone_checks_mission ON milestone_checks(mission_id, milestone_id);
    CREATE TABLE drafts (
        run_id TEXT PRIMARY KEY REFERENCES runs(id),
        deliverable_json TEXT NOT NULL,
        self_assessment_json TEXT NOT NULL,
        version INTEGER NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    # v4 — enquêtes éclair (arena/episodes) : instances générées, réponse unique avec niveau de confiance, requêtes
    # du bac à sable d'instance. La partie secrète (réponse, explication) reste dans secret_json, jamais dans la base
    # DuckDB interrogée par le joueur.
    """
    CREATE TABLE episodes (
        id TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        seed INTEGER NOT NULL,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        public_json TEXT NOT NULL,
        secret_json TEXT NOT NULL,
        has_db INTEGER NOT NULL DEFAULT 0,
        sql_count INTEGER NOT NULL DEFAULT 0,
        answered_at TEXT,
        answer_json TEXT,
        confidence INTEGER,
        correct INTEGER,
        elapsed_s INTEGER
    );
    CREATE INDEX episodes_created ON episodes(created_at);
    CREATE TABLE episode_queries (
        id TEXT PRIMARY KEY,
        episode_id TEXT NOT NULL REFERENCES episodes(id),
        sql TEXT NOT NULL,
        created_at TEXT NOT NULL,
        elapsed_ms INTEGER,
        row_count INTEGER,
        error_kind TEXT
    );
    CREATE INDEX episode_queries_episode ON episode_queries(episode_id, created_at)
    """,
]


def section_hash(value: Any) -> str:
    """Empreinte stable d'un morceau de livrable (pour savoir s'il a changé depuis sa vérification)."""
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="microseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class Store:
    def __init__(self, path: Path, clock: Callable[[], str] = utcnow):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self.migrate()

    # -- infrastructure --------------------------------------------------------------
    def migrate(self) -> int:
        with self._lock:
            self._conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL)")
            row = self._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
            current = row[0] or 0
            for i, script in enumerate(MIGRATIONS, start=1):
                if i <= current:
                    continue
                self._conn.execute("BEGIN")
                try:
                    for stmt in [s for s in script.split(";") if s.strip()]:
                        self._conn.execute(stmt)
                    self._conn.execute("INSERT INTO schema_version VALUES (?, ?)", (i, utcnow()))
                    self._conn.execute("COMMIT")
                except Exception:
                    self._conn.execute("ROLLBACK")
                    raise
            return len(MIGRATIONS)

    @property
    def version(self) -> int:
        return self._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] or 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _x(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def _all(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def _one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self._all(sql, params)
        return rows[0] if rows else None

    def transaction(self):
        store = self

        class _Tx:
            def __enter__(self_inner):
                store._lock.acquire()
                store._conn.execute("BEGIN IMMEDIATE")

            def __exit__(self_inner, exc_type, exc, tb):
                try:
                    store._conn.execute("ROLLBACK" if exc_type else "COMMIT")
                finally:
                    store._lock.release()
                return False

        return _Tx()

    # -- runs ---------------------------------------------------------------------------
    def create_run(self, mission_id: str, world_id: str | None, profile: str, engine_version: str | None = None) -> dict:
        """Le mode est décidé ici, jamais par le client : « training » dès qu'une soumission de la mission existe
        (une évaluation et le corrigé ont pu être vus) ou qu'une autre tentative « evaluated » existe déjà."""
        rid = new_id("run")
        now = self.clock()
        with self.transaction():
            seen = self._conn.execute("SELECT 1 FROM submissions s JOIN runs r ON r.id = s.run_id WHERE r.mission_id = ? LIMIT 1",
                                      (mission_id,)).fetchone()
            other = self._conn.execute("SELECT 1 FROM runs WHERE mission_id = ? AND mode = 'evaluated' LIMIT 1", (mission_id,)).fetchone()
            mode = "training" if (seen or other) else "evaluated"  # une seule tentative « evaluated » par mission
            self._conn.execute("INSERT INTO runs (id, mission_id, world_id, profile, engine_version, mode, created_at, updated_at)"
                               " VALUES (?,?,?,?,?,?,?,?)", (rid, mission_id, world_id, profile, engine_version, mode, now, now))
        return self.get_run(rid)  # type: ignore[return-value]

    def get_run(self, run_id: str) -> dict | None:
        return self._one("SELECT * FROM runs WHERE id = ?", (run_id,))

    def list_runs(self, mission_id: str | None = None) -> list[dict]:
        if mission_id:
            return self._all("SELECT * FROM runs WHERE mission_id = ? ORDER BY created_at DESC", (mission_id,))
        return self._all("SELECT * FROM runs ORDER BY created_at DESC")

    def touch_run(self, run_id: str) -> None:
        self._x("UPDATE runs SET updated_at = ? WHERE id = ?", (self.clock(), run_id))

    def mark_submitted(self, run_id: str) -> None:
        now = self.clock()
        self._x("UPDATE runs SET status = 'soumise', submitted_at = COALESCE(submitted_at, ?), updated_at = ? WHERE id = ?",
                (now, now, run_id))

    def open_evaluated_run(self, mission_id: str) -> dict | None:
        """Tentative « evaluated » pas encore soumise (aucune autre tentative ne peut être créée tant qu'elle existe)."""
        return self._one("SELECT * FROM runs WHERE mission_id = ? AND mode = 'evaluated' AND status = 'en_cours' LIMIT 1", (mission_id,))

    def open_run(self, mission_id: str) -> dict | None:
        return self._one("SELECT * FROM runs WHERE mission_id = ? AND status = 'en_cours' ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                         (mission_id,))

    def mission_evaluated(self, mission_id: str) -> bool:
        """Vrai si la mission a déjà une soumission (donc une évaluation et un corrigé servis)."""
        return self._one("SELECT 1 AS x FROM submissions s JOIN runs r ON r.id = s.run_id WHERE r.mission_id = ? LIMIT 1",
                         (mission_id,)) is not None

    def submitted_missions(self) -> set[str]:
        return {r["mission_id"] for r in self._all("SELECT DISTINCT mission_id FROM runs WHERE status = 'soumise'")}

    # -- notes ---------------------------------------------------------------------------
    def set_notes(self, run_id: str, text_md: str) -> dict:
        now = self.clock()
        with self.transaction():
            self._conn.execute("UPDATE runs SET notes_md = ?, notes_updated_at = ?, updated_at = ? WHERE id = ?",
                               (text_md, now, now, run_id))
            self._conn.execute("INSERT INTO notes_history (run_id, text_md, saved_at) VALUES (?,?,?)", (run_id, text_md, now))
        return {"text_md": text_md, "updated_at": now}

    # -- requêtes ------------------------------------------------------------------------
    def log_query(self, run_id: str | None, sql: str, *, elapsed_ms: int | None, row_count: int | None = None,
                  truncated: bool = False, columns: list[str] | None = None, error_kind: str | None = None,
                  error_message: str | None = None, save_as: str | None = None, tables: list[str] | None = None,
                  aggregates: bool | None = None, metadata: bool | None = None) -> str:
        qid = new_id("q")
        self._x(
            "INSERT INTO queries (id, run_id, sql, created_at, elapsed_ms, row_count, truncated, columns_json, error_kind,"
            " error_message, saved, name, tables_json, aggregates, metadata) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (qid, run_id, sql, self.clock(), elapsed_ms, row_count, int(truncated),
             json.dumps(columns) if columns is not None else None, error_kind, error_message,
             int(bool(save_as)), save_as or None, json.dumps(tables) if tables is not None else None,
             None if aggregates is None else int(aggregates), None if metadata is None else int(metadata)),
        )
        if run_id:
            self.touch_run(run_id)
        return qid

    def list_queries(self, run_id: str, limit: int | None = None) -> list[dict]:
        sql = "SELECT * FROM queries WHERE run_id = ? ORDER BY created_at DESC, rowid DESC"
        rows = self._all(sql + (f" LIMIT {int(limit)}" if limit else ""), (run_id,))
        for r in rows:
            r["columns"] = json.loads(r.pop("columns_json")) if r.get("columns_json") else None
            tj = r.pop("tables_json", None)
            r["tables"] = json.loads(tj) if tj else ([] if r.get("aggregates") is not None else None)
            r["aggregates"] = None if r.get("aggregates") is None else bool(r["aggregates"])
            r["metadata"] = None if r.get("metadata") is None else bool(r["metadata"])
            r["truncated"] = bool(r["truncated"])
            r["saved"] = bool(r["saved"])
            r["ok"] = r["error_kind"] is None
        return rows

    def get_query(self, qid: str) -> dict | None:
        return self._one("SELECT * FROM queries WHERE id = ?", (qid,))

    def set_query_analysis(self, qid: str, tables: list[str], aggregates: bool, metadata: bool) -> None:
        self._x("UPDATE queries SET tables_json = ?, aggregates = ?, metadata = ? WHERE id = ?",
                (json.dumps(tables), int(aggregates), int(metadata), qid))

    def update_query(self, qid: str, *, saved: bool | None = None, name: str | None = None) -> None:
        if saved is not None:
            self._x("UPDATE queries SET saved = ? WHERE id = ?", (int(saved), qid))
        if name is not None:
            self._x("UPDATE queries SET name = ?, saved = 1 WHERE id = ?", (name, qid))

    def query_counts(self, run_id: str) -> dict:
        r = self._one("SELECT COUNT(*) AS total, SUM(CASE WHEN error_kind IS NULL THEN 1 ELSE 0 END) AS ok "
                      "FROM queries WHERE run_id = ?", (run_id,))
        return {"total": r["total"] or 0, "ok": r["ok"] or 0}  # type: ignore[index]

    # -- hypothèses ----------------------------------------------------------------------
    def add_hypothesis(self, run_id: str, text_md: str, status: str, evidence_md: str) -> dict:
        hid = new_id("h")
        now = self.clock()
        self._x("INSERT INTO hypotheses (id, run_id, text_md, status, evidence_md, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (hid, run_id, text_md, status, evidence_md, now, now))
        self.touch_run(run_id)
        return self.get_hypothesis(hid)  # type: ignore[return-value]

    def get_hypothesis(self, hid: str) -> dict | None:
        return self._one("SELECT id, run_id, text_md, status, evidence_md, created_at, updated_at FROM hypotheses "
                         "WHERE id = ? AND deleted = 0", (hid,))

    def list_hypotheses(self, run_id: str) -> list[dict]:
        return self._all("SELECT id, run_id, text_md, status, evidence_md, created_at, updated_at FROM hypotheses "
                         "WHERE run_id = ? AND deleted = 0 ORDER BY created_at, rowid", (run_id,))

    def count_hypotheses_created(self, run_id: str) -> int:
        """Compte aussi les hypothèses supprimées : l'activité ne se « dé-débloque » pas."""
        return self._one("SELECT COUNT(*) AS n FROM hypotheses WHERE run_id = ?", (run_id,))["n"]  # type: ignore[index]

    def update_hypothesis(self, hid: str, **fields: Any) -> dict | None:
        allowed = {k: v for k, v in fields.items() if k in {"text_md", "status", "evidence_md"} and v is not None}
        if allowed:
            sets = ", ".join(f"{k} = ?" for k in allowed)
            self._x(f"UPDATE hypotheses SET {sets}, updated_at = ? WHERE id = ? AND deleted = 0",
                    (*allowed.values(), self.clock(), hid))
        return self.get_hypothesis(hid)

    def delete_hypothesis(self, hid: str) -> bool:
        cur = self._x("UPDATE hypotheses SET deleted = 1, updated_at = ? WHERE id = ? AND deleted = 0", (self.clock(), hid))
        return cur.rowcount > 0

    # -- messagerie, questions, documents, indices ----------------------------------------
    def unlocked_messages(self, run_id: str) -> dict[str, dict]:
        return {r["message_id"]: r for r in self._all(
            "SELECT * FROM unlocked_messages WHERE run_id = ? ORDER BY unlocked_at, rowid", (run_id,))}

    def unlock_message(self, run_id: str, message_id: str) -> None:
        self._x("INSERT OR IGNORE INTO unlocked_messages (run_id, message_id, unlocked_at) VALUES (?,?,?)",
                (run_id, message_id, self.clock()))

    def mark_message_read(self, run_id: str, message_id: str) -> bool:
        cur = self._x("UPDATE unlocked_messages SET read_at = COALESCE(read_at, ?) WHERE run_id = ? AND message_id = ?",
                      (self.clock(), run_id, message_id))
        return cur.rowcount > 0

    def questions_asked(self, run_id: str) -> dict[str, str]:
        return {r["question_id"]: r["asked_at"] for r in self._all(
            "SELECT * FROM questions_asked WHERE run_id = ? ORDER BY asked_at, rowid", (run_id,))}

    def ask_question(self, run_id: str, qid: str) -> None:
        self._x("INSERT OR IGNORE INTO questions_asked (run_id, question_id, asked_at) VALUES (?,?,?)", (run_id, qid, self.clock()))
        self.touch_run(run_id)

    def documents_read(self, run_id: str) -> dict[str, str]:
        return {r["doc_id"]: r["read_at"] for r in self._all("SELECT * FROM documents_read WHERE run_id = ?", (run_id,))}

    def mark_document_read(self, run_id: str, doc_id: str) -> None:
        self._x("INSERT OR IGNORE INTO documents_read (run_id, doc_id, read_at) VALUES (?,?,?)", (run_id, doc_id, self.clock()))

    def hints_used(self, run_id: str) -> list[dict]:
        return self._all("SELECT * FROM hints_used WHERE run_id = ? ORDER BY used_at, rowid", (run_id,))

    def use_hint(self, run_id: str, hint_id: str, tier: int | None) -> None:
        self._x("INSERT OR IGNORE INTO hints_used (run_id, hint_id, tier, used_at) VALUES (?,?,?,?)",
                (run_id, hint_id, tier, self.clock()))
        self.touch_run(run_id)

    # -- jalons --------------------------------------------------------------------------
    def add_milestone_check(self, run_id: str, milestone_id: str, answer: Any, ok: bool | None,
                            draft_version: int | None = None, answer_hash: str | None = None) -> dict:
        now = self.clock()
        run = self.get_run(run_id) or {}
        self._x("INSERT INTO milestone_checks (run_id, milestone_id, answer_json, ok, checked_at, mission_id, draft_version, answer_hash)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (run_id, milestone_id, json.dumps(answer, ensure_ascii=False), None if ok is None else int(ok), now,
                 run.get("mission_id"), draft_version, answer_hash))
        self.touch_run(run_id)
        return {"milestone_id": milestone_id, "ok": ok, "checked_at": now, "draft_version": draft_version}

    def milestone_checks(self, run_id: str) -> list[dict]:
        rows = self._all("SELECT milestone_id, answer_json, ok, checked_at, draft_version, answer_hash FROM milestone_checks"
                         " WHERE run_id = ? ORDER BY id", (run_id,))
        for r in rows:
            r["answer"] = json.loads(r.pop("answer_json"))
            r["ok"] = None if r["ok"] is None else bool(r["ok"])
        return rows

    def milestone_checks_count(self, mission_id: str, milestone_id: str) -> int:
        """Vérifications d'un jalon, toutes tentatives de la mission confondues (quota anti-oracle)."""
        return self._one("SELECT COUNT(*) AS n FROM milestone_checks WHERE mission_id = ? AND milestone_id = ?",
                         (mission_id, milestone_id))["n"]  # type: ignore[index]

    # -- brouillon du livrable (côté serveur) ---------------------------------------------------
    def get_draft(self, run_id: str) -> dict:
        r = self._one("SELECT * FROM drafts WHERE run_id = ?", (run_id,))
        if not r:
            return {"deliverable": {}, "self_assessment": {}, "version": 0, "updated_at": None}
        return {"deliverable": json.loads(r["deliverable_json"]), "self_assessment": json.loads(r["self_assessment_json"]),
                "version": r["version"], "updated_at": r["updated_at"]}

    def put_draft(self, run_id: str, deliverable: dict, self_assessment: dict, base_version: int | None = None) -> dict:
        """``base_version`` : version sur laquelle le client a travaillé ; si le brouillon a changé depuis, rien n'est
        écrit et ``{"conflict": True, "current": brouillon courant}`` est renvoyé (deux onglets)."""
        now = self.clock()
        with self.transaction():
            row = self._conn.execute("SELECT version FROM drafts WHERE run_id = ?", (run_id,)).fetchone()
            current = row[0] if row else 0
            if base_version is not None and int(base_version) != current:
                return {"conflict": True, "current": self.get_draft(run_id)}
            version = current + 1
            self._conn.execute("INSERT INTO drafts (run_id, deliverable_json, self_assessment_json, version, updated_at) VALUES (?,?,?,?,?)"
                               " ON CONFLICT(run_id) DO UPDATE SET deliverable_json = excluded.deliverable_json,"
                               " self_assessment_json = excluded.self_assessment_json, version = excluded.version,"
                               " updated_at = excluded.updated_at",
                               (run_id, json.dumps(deliverable, ensure_ascii=False), json.dumps(self_assessment, ensure_ascii=False),
                                version, now))
            self._conn.execute("UPDATE runs SET updated_at = ? WHERE id = ?", (now, run_id))
        return {"deliverable": deliverable, "self_assessment": self_assessment, "version": version, "updated_at": now}

    # -- soumissions et évaluations --------------------------------------------------------
    def save_submission_and_evaluation(self, run_id: str, deliverable: dict, build_eval: Callable[[int, str, str], dict],
                                       evidence_of: Callable[[dict], list[dict]]) -> dict:
        """Enregistre soumission + évaluation + preuves de compétences en une seule transaction."""
        now = self.clock()
        with self.transaction():
            n = self._conn.execute("SELECT COUNT(*) FROM submissions WHERE run_id = ?", (run_id,)).fetchone()[0]
            attempt = n + 1
            run = self._conn.execute("SELECT mission_id, mode FROM runs WHERE id = ?", (run_id,)).fetchone()
            already = self._conn.execute("SELECT 1 FROM submissions s JOIN runs r ON r.id = s.run_id WHERE r.mission_id = ? LIMIT 1",
                                         (run["mission_id"],)).fetchone()
            # autoritaire : seule la toute première soumission de la mission, dans une tentative « evaluated », est évaluée
            mode = "evaluated" if (attempt == 1 and run["mode"] == "evaluated" and not already) else "training"
            sid = new_id("sub")
            eid = new_id("ev")
            result = build_eval(attempt, sid, now)
            result["evaluation_id"] = eid
            result["mode"] = mode
            if mode == "training":
                result["mode_note"] = ("Tentative d'entraînement : évaluée et affichée, mais exclue de la progression "
                                       "(seule la première soumission de la mission compte pour les compétences).")
            self._conn.execute("INSERT INTO submissions (id, run_id, attempt, deliverable_json, submitted_at, mode) VALUES (?,?,?,?,?,?)",
                               (sid, run_id, attempt, json.dumps(deliverable, ensure_ascii=False), now, mode))
            self._conn.execute("INSERT INTO evaluations (id, submission_id, run_id, attempt, result_json, created_at) VALUES (?,?,?,?,?,?)",
                               (eid, sid, run_id, attempt, json.dumps(result, ensure_ascii=False), now))
            for ev in (evidence_of(result) if mode == "evaluated" else []):
                if not ev.get("evidence_md"):
                    raise ValueError("Preuve de compétence sans justification : refusée.")
                self._conn.execute(
                    "INSERT INTO skill_evidence (skill, score, source, run_id, evaluation_id, section, evidence_md, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (ev["skill"], float(ev["score"]), ev["source"], run_id, eid, ev.get("section"), ev["evidence_md"], now))
            self._conn.execute("UPDATE runs SET status = 'soumise', submitted_at = COALESCE(submitted_at, ?), updated_at = ? WHERE id = ?",
                               (now, now, run_id))
            # le corrigé est désormais visible : les autres tentatives *ouvertes* deviennent des entraînements ; une tentative
            # déjà soumise garde son étiquette (une soumission d'entraînement ne rétrograde jamais l'évaluée)
            self._conn.execute("UPDATE runs SET mode = 'training' WHERE mission_id = ? AND id <> ? AND status = 'en_cours'",
                               (run["mission_id"], run_id))
            if mode == "training":  # l'étiquette « evaluated » reste acquise dès qu'une soumission évaluée existe
                self._conn.execute("UPDATE runs SET mode = 'training' WHERE id = ? AND NOT EXISTS (SELECT 1 FROM submissions"
                                   " WHERE run_id = ? AND mode = 'evaluated')", (run_id, run_id))
        return result

    def submissions(self, run_id: str) -> list[dict]:
        rows = self._all("SELECT * FROM submissions WHERE run_id = ? ORDER BY attempt", (run_id,))
        for r in rows:
            r["deliverable"] = json.loads(r.pop("deliverable_json"))
        return rows

    def submission(self, submission_id: str) -> dict | None:
        row = self._one("SELECT * FROM submissions WHERE id = ?", (submission_id,))
        if row:
            row["deliverable"] = json.loads(row.pop("deliverable_json"))
        return row

    def update_self_assessment(self, run_id: str, evaluation_id: str, result: dict, self_evidence: list[dict], section: str) -> None:
        """Auto-évaluation saisie après la soumission : remplace le résultat stocké et les preuves « self » de la section."""
        now = self.clock()
        with self.transaction():
            self._conn.execute("UPDATE evaluations SET result_json = ? WHERE id = ? AND run_id = ?",
                               (json.dumps(result, ensure_ascii=False), evaluation_id, run_id))
            for sk in {ev["skill"] for ev in self_evidence}:
                self._conn.execute("DELETE FROM skill_evidence WHERE evaluation_id = ? AND source = 'self' AND skill = ? AND (section = ? OR section IS NULL)",
                                   (evaluation_id, sk, section))
            for ev in self_evidence:
                self._conn.execute(
                    "INSERT INTO skill_evidence (skill, score, source, run_id, evaluation_id, section, evidence_md, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (ev["skill"], float(ev["score"]), "self", run_id, evaluation_id, section, ev["evidence_md"], now))

    def evaluations(self, run_id: str) -> list[dict]:
        rows = self._all("SELECT * FROM evaluations WHERE run_id = ? ORDER BY attempt", (run_id,))
        return [json.loads(r["result_json"]) for r in rows]

    def skill_evidence(self) -> list[dict]:
        """Preuves issues des seules soumissions « evaluated » (les entraînements ne comptent jamais)."""
        return self._all("SELECT e.skill, e.score, e.source, e.run_id, e.evaluation_id, e.section, e.evidence_md, e.created_at,"
                         " r.mission_id FROM skill_evidence e JOIN runs r ON r.id = e.run_id"
                         " JOIN evaluations ev ON ev.id = e.evaluation_id JOIN submissions s ON s.id = ev.submission_id"
                         " WHERE s.mode = 'evaluated' ORDER BY e.created_at, e.id")


def backup_database(src: Path, backups_dir: Path, keep: int = 10, stamp: str | None = None) -> Path | None:
    """Copie cohérente de la base (API backup de SQLite) ; conserve les ``keep`` dernières copies."""
    src = Path(src)
    if not src.is_file():
        return None
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest = backups_dir / f"arena-{stamp}.sqlite"
    s = sqlite3.connect(str(src))
    d = sqlite3.connect(str(dest))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    olds = sorted(backups_dir.glob("arena-*.sqlite"))
    for old in olds[:-keep] if keep > 0 else []:
        old.unlink(missing_ok=True)
    return dest
