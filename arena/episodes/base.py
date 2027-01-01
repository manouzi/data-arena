"""Socle des enquêtes éclair : instance d'épisode, question, vérification d'une réponse, écriture DuckDB.

Une instance est produite par un générateur déterministe à partir d'une graine. Elle a deux parties :

- la partie **publique** (énoncé, données ou séries, question) envoyée au joueur dès la création ;
- la partie **secrète** (réponse, explication, famille de défaut tirée, données de révélation), conservée côté serveur
  dans SQLite et renvoyée seulement après la réponse. Elle n'est jamais écrite dans la base DuckDB que le joueur interroge.
"""
from __future__ import annotations

import datetime as _dt
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

CONFIDENCE_LEVELS = (50, 70, 90)
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


class EpisodeError(ValueError):
    """Réponse ou demande invalide (message en français, renvoyé en 422)."""


@dataclass
class Instance:
    type: str
    seed: int
    title: str
    prompt_md: str
    question: dict            # {kind: numeric|choice|multi, label, unit?, tolerance?, tolerance_kind?: abs|rel, options?}
    answer: Any               # secret
    explanation_md: str       # secret
    concept: dict             # {label, href}
    transfer_question_md: str  # secret (montrée après la réponse, comme le corrigé)
    data: dict                # public : {kind: "sql", tables, starter_sql…} ou {kind: "series", …}
    reveal: dict | None = None   # secret : données montrées après la réponse (simulation du levier, etc.)
    meta: dict = field(default_factory=dict)  # secret : paramètres tirés (famille de défaut, piège…)
    tables: dict | None = None    # tables à écrire dans la base d'instance {nom: Table}

    def public(self) -> dict:
        """Ce que le joueur voit avant de répondre (aucune réponse, aucune explication)."""
        q = {k: v for k, v in self.question.items() if k not in ("answer",)}
        # la graine n'est pas publique avant la réponse : avec elle et le code, on régénérerait la réponse
        return {"type": self.type, "title": self.title, "prompt_md": self.prompt_md,
                "question": q, "data": self.data, "concept": self.concept}

    def secret(self) -> dict:
        return {"answer": self.answer, "explanation_md": self.explanation_md, "transfer_question_md": self.transfer_question_md,
                "reveal": self.reveal, "meta": self.meta}


@dataclass
class Table:
    comment: str
    columns: list[tuple[str, str, str]]   # (nom, type DuckDB, commentaire)
    rows: list[tuple]


def rng_for(type_id: str, seed: int) -> random.Random:
    """Générateur propre à (type, graine) : reproductible d'une exécution à l'autre (graine texte, version 2)."""
    return random.Random(f"episode:{type_id}:{int(seed)}")


def write_duckdb(path: Path, tables: dict[str, Table]) -> None:
    """Écrit les tables de l'instance (et seulement elles) dans une base DuckDB neuve."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = duckdb.connect(str(path))
    try:
        fill(con, tables)
        con.execute("CHECKPOINT")
    finally:
        con.close()


def fill(con: duckdb.DuckDBPyConnection, tables: dict[str, Table]) -> None:
    for name, t in tables.items():
        cols = ", ".join(f'"{c}" {typ}' for c, typ, _ in t.columns)
        con.execute(f'CREATE TABLE "{name}" ({cols})')
        if t.rows:
            _bulk_insert(con, name, t)
        con.execute(f"COMMENT ON TABLE \"{name}\" IS '{_q(t.comment)}'")
        for c, _, comment in t.columns:
            con.execute(f"COMMENT ON COLUMN \"{name}\".\"{c}\" IS '{_q(comment)}'")


def _bulk_insert(con: duckdb.DuckDBPyConnection, name: str, t: Table) -> None:
    """Insertion rapide par un CSV temporaire (``executemany`` coûte plusieurs secondes pour quelques milliers de lignes).
    Seule la connexion d'écriture, jamais celle du joueur, lit ce fichier."""
    import csv
    import tempfile

    with tempfile.TemporaryDirectory(prefix="episode-") as tmp:
        f = Path(tmp) / "t.csv"
        with f.open("w", newline="", encoding="utf-8") as fh:
            wr = csv.writer(fh)
            for row in t.rows:
                wr.writerow(["" if v is None else (v.isoformat(sep=" ") if isinstance(v, _dt.datetime) else
                             v.isoformat() if isinstance(v, _dt.date) else ("true" if v is True else "false" if v is False else v))
                             for v in row])
        cols = "{" + ", ".join(f"'{c}': '{typ}'" for c, typ, _ in t.columns) + "}"
        con.execute(f"INSERT INTO \"{name}\" SELECT * FROM read_csv(?, header=false, columns={cols}, nullstr='', quote='\"')",
                    [str(f)])


def memory_db(tables: dict[str, Table]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    fill(con, tables)
    return con


def _q(s: str) -> str:
    return s.replace("'", "''")


def schema_of(tables: dict[str, Table]) -> list[dict]:
    """Dictionnaire de données public (noms, types, commentaires, nombre de lignes)."""
    return [{"name": n, "comment": t.comment, "rows": len(t.rows),
             "columns": [{"name": c, "type": typ, "comment": com} for c, typ, com in t.columns]} for n, t in tables.items()]


# -- vérification d'une réponse -----------------------------------------------------------------

def parse_number(v: Any) -> float:
    if isinstance(v, bool) or v is None:
        raise EpisodeError("Réponse attendue : un nombre.")
    if isinstance(v, (int, float)):
        f = float(v)
    else:
        s = str(v).strip().replace(" ", "").replace("\xa0", "").replace(" ", "").replace("%", "").replace(",", ".")
        try:
            f = float(s)
        except ValueError:
            raise EpisodeError(f"Réponse attendue : un nombre (reçu « {str(v)[:40]} »).") from None
    if not math.isfinite(f):
        raise EpisodeError("Réponse attendue : un nombre fini.")
    return f


def numeric_bounds(question: dict) -> tuple[float | None, float | None]:
    """Plage plausible d'une réponse numérique : bornes de la question, sinon 0–100 pour un pourcentage."""
    lo, hi = question.get("min"), question.get("max")
    if lo is None and hi is None and question.get("unit") == "%":
        lo, hi = 0.0, 100.0
    return lo, hi


def normalize_answer(question: dict, value: Any) -> Any:
    kind = question["kind"]
    if kind == "numeric":
        f = parse_number(value)
        lo, hi = numeric_bounds(question)
        if (lo is not None and f < lo) or (hi is not None and f > hi):
            unit = question.get("unit") or ""
            span = f"entre {fr(lo, 0) if lo is not None else '−∞'} et {fr(hi, 0) if hi is not None else '+∞'} {unit}".rstrip()
            raise EpisodeError(f"Valeur hors de la plage plausible : la réponse doit être {span}. Vérifiez l'unité. "
                               "Rien n'a été enregistré : vous pouvez corriger et répondre.")
        return f
    ids = [o["id"] for o in question.get("options", [])]
    if kind == "choice":
        if not isinstance(value, str) or value not in ids:
            raise EpisodeError("Réponse attendue : l'identifiant d'une des options proposées.")
        return value
    if kind == "multi":
        if not isinstance(value, list) or not all(isinstance(x, str) and x in ids for x in value):
            raise EpisodeError("Réponse attendue : une liste d'identifiants d'options.")
        return sorted(set(value))
    raise EpisodeError(f"Type de question inconnu : {kind}")


def is_correct(question: dict, answer: Any, value: Any) -> bool:
    kind = question["kind"]
    if kind == "numeric":
        tol = float(question.get("tolerance", 0))
        if question.get("tolerance_kind") == "rel":
            return abs(value - answer) <= tol * abs(answer) + 1e-9
        return abs(value - answer) <= tol + 1e-9
    if kind == "choice":
        return value == answer
    return sorted(set(value)) == sorted(set(answer))


# -- formats ------------------------------------------------------------------------------------

def fr(v: float, d: int = 1) -> str:
    """Nombre au format français (virgule décimale, espace fine pour les milliers)."""
    s = f"{v:,.{d}f}".replace(",", " ").replace(".", ",")
    return s


def month_label(d: _dt.date) -> str:
    return f"{MOIS[d.month - 1]} {d.year}"


def date_fr(d: _dt.date | str) -> str:
    if isinstance(d, str):
        d = _dt.date.fromisoformat(d[:10])
    return f"{d.day} {MOIS[d.month - 1]} {d.year}"
