"""Service des enquêtes éclair : création d'instances, bac à sable SQL d'instance, réponse, historique, calibration.

Garanties :

- la réponse, l'explication et la question de transfert sont stockées dans SQLite (``episodes.secret_json``), jamais dans
  la base DuckDB de l'instance ; elles ne sortent du serveur qu'après la réponse du joueur ;
- une seule réponse par instance (la première compte, la suite est refusée en 409) : la calibration ne se manipule pas en
  répondant plusieurs fois ;
- la base d'instance est interrogée par ``SqlBox`` (lecture seule, accès aux fichiers coupé, configuration verrouillée,
  délai et lignes bornés), exactement comme la base de mission ;
- l'identifiant d'instance est validé par une expression stricte avant de construire un chemin.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import secrets
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from arena.engine.sqlbox import SqlBox, SqlUserError
from arena.engine.store import Store, new_id

from . import BY_ID, CONFIDENCE_LEVELS, TYPES, generate, public_types
from .base import EpisodeError, is_correct, normalize_answer, write_duckdb

MIN_PER_LEVEL = 5  # en dessous, un niveau de confiance ne permet aucune conclusion
ID_RE = re.compile(r"^ep-[0-9a-f]{12}$")
MAX_OPEN_BOXES = 6


class EpisodeNotFound(KeyError):
    pass


class EpisodeConflict(RuntimeError):
    pass


def _parse_ts(s: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(s)


class EpisodeService:
    def __init__(self, store: Store, var_dir: Path, *, timeout_s: float = 10.0, max_rows: int = 5000,
                 memory_limit: str = "512MB", threads: int = 2):
        self.store = store
        self.dir = Path(var_dir) / "episodes"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.sql_cfg = dict(timeout_s=timeout_s, max_rows=max_rows, memory_limit=memory_limit, threads=threads)
        self._boxes: OrderedDict[str, SqlBox] = OrderedDict()
        self._lock = threading.Lock()

    # -- utilitaires ---------------------------------------------------------------------------
    def _row(self, eid: str) -> dict:
        if not isinstance(eid, str) or not ID_RE.match(eid):
            raise EpisodeNotFound(eid)
        row = self.store._one("SELECT * FROM episodes WHERE id = ?", (eid,))
        if row is None:
            raise EpisodeNotFound(eid)
        return row

    def db_path(self, eid: str) -> Path:
        if not ID_RE.match(eid):
            raise EpisodeNotFound(eid)
        return self.dir / f"{eid}.duckdb"

    def _box(self, eid: str) -> SqlBox:
        with self._lock:
            box = self._boxes.get(eid)
            if box is None:
                box = SqlBox(self.db_path(eid), **self.sql_cfg)
                self._boxes[eid] = box
                while len(self._boxes) > MAX_OPEN_BOXES:
                    _, old = self._boxes.popitem(last=False)
                    old.close()
            self._boxes.move_to_end(eid)
            return box

    def close(self) -> None:
        with self._lock:
            for b in self._boxes.values():
                b.close()
            self._boxes.clear()

    # -- catalogue --------------------------------------------------------------------------------
    def types(self) -> dict:
        return {"types": public_types(), "confidence_levels": list(CONFIDENCE_LEVELS)}

    # -- instances --------------------------------------------------------------------------------
    def create(self, type_id: str, seed: int | None = None) -> dict:
        if type_id == "surprise":
            type_id = secrets.choice([t["id"] for t in TYPES])
        if type_id not in BY_ID:
            raise EpisodeNotFound(type_id)
        if seed is None:
            seed = secrets.randbelow(2**31 - 1)
        inst = generate(type_id, int(seed))
        eid = "ep-" + secrets.token_hex(6)
        if inst.tables:
            write_duckdb(self.db_path(eid), inst.tables)
        now = self.store.clock()
        self.store._x(
            "INSERT INTO episodes (id, type, seed, title, created_at, public_json, secret_json, has_db) VALUES (?,?,?,?,?,?,?,?)",
            (eid, inst.type, int(seed), inst.title, now, json.dumps(inst.public(), ensure_ascii=False, default=str),
             json.dumps(inst.secret(), ensure_ascii=False, default=str), 1 if inst.tables else 0))
        return self.get(eid)

    def _public(self, row: dict) -> dict:
        pub = json.loads(row["public_json"])
        t = BY_ID.get(row["type"], {})
        out = {"id": row["id"], **pub, "type_label": t.get("label"), "duration_min": t.get("duration_min"),
               "created_at": row["created_at"], "answered": row["answered_at"] is not None, "has_sql": bool(row["has_db"]),
               "sql_count": row["sql_count"]}
        if row["answered_at"] is not None:
            out["result"] = self._result(row)
        return out

    def get(self, eid: str) -> dict:
        return self._public(self._row(eid))

    # -- bac à sable ------------------------------------------------------------------------------
    def sql(self, eid: str, sql: str) -> dict:
        row = self._row(eid)
        if not row["has_db"]:
            raise EpisodeConflict("Cet épisode n'a pas de base SQL : il se joue sur les séries affichées.")
        box = self._box(eid)
        now = self.store.clock()
        try:
            res = box.execute(sql)
        except SqlUserError as e:
            if e.kind == "acces_refuse":
                e.hint = "Interrogez seulement les tables de l'instance (SHOW TABLES, DESCRIBE nom_de_table)."
            # aucun chemin de l'état local dans un message, même recopié depuis la requête du joueur
            for needle in sorted({str(self.dir.resolve()), str(self.dir), str(self.dir.parent.resolve()), str(self.dir.parent)}, key=len, reverse=True):
                e.message, e.hint, e.raw = (None if t is None else t.replace(needle, "<dossier>") for t in (e.message, e.hint, e.raw))
            self.store._x("INSERT INTO episode_queries (id, episode_id, sql, created_at, error_kind) VALUES (?,?,?,?,?)",
                          (new_id("eq"), eid, sql[:20000], now, e.kind))
            self.store._x("UPDATE episodes SET sql_count = sql_count + 1 WHERE id = ?", (eid,))
            raise
        qid = new_id("eq")
        self.store._x("INSERT INTO episode_queries (id, episode_id, sql, created_at, elapsed_ms, row_count) VALUES (?,?,?,?,?,?)",
                      (qid, eid, sql[:20000], now, res.elapsed_ms, res.row_count))
        self.store._x("UPDATE episodes SET sql_count = sql_count + 1 WHERE id = ?", (eid,))
        out = res.to_dict()
        out["query_id"] = qid
        return out

    # -- réponse ----------------------------------------------------------------------------------
    def answer(self, eid: str, value: Any, confidence: Any) -> dict:
        row = self._row(eid)
        if row["answered_at"] is not None:
            raise EpisodeConflict("Cet épisode a déjà reçu une réponse : seule la première compte. Lancez une nouvelle enquête.")
        if isinstance(confidence, bool) or confidence not in CONFIDENCE_LEVELS:
            raise EpisodeError("Niveau de confiance attendu : 50, 70 ou 90 (%).")
        pub = json.loads(row["public_json"])
        sec = json.loads(row["secret_json"])
        v = normalize_answer(pub["question"], value)
        ok = is_correct(pub["question"], sec["answer"], v)
        now = self.store.clock()
        elapsed = max(0, int((_parse_ts(now) - _parse_ts(row["created_at"])).total_seconds()))
        with self.store.transaction():
            cur = self.store._conn.execute(
                "UPDATE episodes SET answered_at = ?, answer_json = ?, confidence = ?, correct = ?, elapsed_s = ? "
                "WHERE id = ? AND answered_at IS NULL",
                (now, json.dumps(v), int(confidence), 1 if ok else 0, elapsed, eid))
            if cur.rowcount != 1:
                raise EpisodeConflict("Cet épisode a déjà reçu une réponse : seule la première compte. Lancez une nouvelle enquête.")
        return self._result(self._row(eid))

    def _result(self, row: dict) -> dict:
        pub = json.loads(row["public_json"])
        sec = json.loads(row["secret_json"])
        q = pub["question"]
        expected = sec["answer"]
        label = None
        if q["kind"] == "choice":
            label = next((o["label"] for o in q.get("options", []) if o["id"] == expected), None)
        value = json.loads(row["answer_json"]) if row["answer_json"] else None
        vlabel = None
        if q["kind"] == "choice" and value is not None:
            vlabel = next((o["label"] for o in q.get("options", []) if o["id"] == value), None)
        return {"correct": bool(row["correct"]), "expected": expected, "expected_label": label, "value": value, "value_label": vlabel,
                "confidence": row["confidence"], "tolerance": q.get("tolerance"), "tolerance_kind": q.get("tolerance_kind"),
                "unit": q.get("unit"), "explanation_md": sec["explanation_md"], "transfer_question_md": sec["transfer_question_md"],
                "concept": pub.get("concept"), "reveal": sec.get("reveal"), "answered_at": row["answered_at"], "elapsed_s": row["elapsed_s"],
                "seed": row["seed"]}

    # -- historique et calibration ------------------------------------------------------------------
    def history(self, limit: int = 200) -> dict:
        rows = self.store._all("SELECT * FROM episodes ORDER BY created_at DESC LIMIT ?", (int(limit),))
        items = []
        for r in rows:
            t = BY_ID.get(r["type"], {})
            it = {"id": r["id"], "type": r["type"], "type_label": t.get("label"), "title": r["title"], "created_at": r["created_at"],
                  "answered": r["answered_at"] is not None, "answered_at": r["answered_at"], "confidence": r["confidence"],
                  "correct": None if r["correct"] is None else bool(r["correct"]), "elapsed_s": r["elapsed_s"], "sql_count": r["sql_count"]}
            items.append(it)
        return {"items": items, "answered": sum(1 for i in items if i["answered"]), "open": sum(1 for i in items if not i["answered"])}

    def calibration(self) -> dict:
        rows = self.store._all("SELECT type, confidence, correct FROM episodes WHERE answered_at IS NOT NULL")
        levels = []
        for c in CONFIDENCE_LEVELS:
            sel = [r for r in rows if r["confidence"] == c]
            n, k = len(sel), sum(r["correct"] for r in sel)
            levels.append({"confidence": c, "n": n, "correct": k, "rate": (100.0 * k / n) if n else None,
                           "gap": (c - 100.0 * k / n) if n else None, "enough": n >= MIN_PER_LEVEL,
                           "note": None if n >= MIN_PER_LEVEL else "trop peu de réponses pour conclure"})
        n = len(rows)
        brier = (sum((r["confidence"] / 100 - r["correct"]) ** 2 for r in rows) / n) if n else None
        mean_conf = (sum(r["confidence"] for r in rows) / n) if n else None
        rate = (100.0 * sum(r["correct"] for r in rows) / n) if n else None
        by_type = []
        for t in TYPES:
            sel = [r for r in rows if r["type"] == t["id"]]
            by_type.append({"type": t["id"], "label": t["label"], "n": len(sel), "correct": sum(r["correct"] for r in sel)})
        solid = [lv for lv in levels if lv["enough"]]
        thin = [f"{lv['confidence']} %" for lv in levels if not lv["enough"]]
        if not solid:
            verdict = None
            reading = (f"Trop peu de réponses pour conclure : il en faut au moins {MIN_PER_LEVEL} à un même niveau de confiance "
                       "avant de parler de surconfiance ou de prudence. Continuez : chaque réponse compte.")
        else:
            # écart pondéré, calculé uniquement sur les niveaux assez fournis
            ns = sum(lv["n"] for lv in solid)
            gap = sum(lv["gap"] * lv["n"] for lv in solid) / ns
            verdict = "trop_confiant" if gap > 8 else "trop_prudent" if gap < -8 else "calibre"
            scope = ", ".join(f"{lv['confidence']} %" for lv in solid)
            reading = {
                "trop_confiant": f"Aux niveaux assez fournis ({scope}), vous êtes en moyenne **trop confiant** : votre confiance déclarée dépasse votre taux de réussite de plus de 8 points.",
                "trop_prudent": f"Aux niveaux assez fournis ({scope}), vous êtes en moyenne **trop prudent** : vous réussissez plus souvent que vous ne le déclarez.",
                "calibre": f"Aux niveaux assez fournis ({scope}), votre confiance est proche de votre taux de réussite.",
            }[verdict]
            if thin:
                reading += f" Niveaux {', '.join(thin)} : trop peu de réponses pour conclure."
        return {"levels": levels, "n": n, "correct": sum(r["correct"] for r in rows), "rate": rate, "mean_confidence": mean_conf,
                "brier": brier, "by_type": by_type, "reading_md": reading, "verdict": verdict,
                "min_per_level": MIN_PER_LEVEL}
