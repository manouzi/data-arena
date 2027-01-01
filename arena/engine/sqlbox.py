"""Bac à sable SQL du joueur (DuckDB en lecture seule).

Défense en profondeur, de l'extérieur vers l'intérieur :

1. **Filtre d'entrée** : taille maximale du texte, une seule instruction, et seulement des
   instructions de lecture (``SELECT``/``WITH``/``FROM``/``VALUES``/``DESCRIBE``/``SHOW``/
   ``SUMMARIZE``/``EXPLAIN``). L'analyse est faite par l'analyseur de DuckDB lui-même
   (``extract_statements``), pas par des expressions régulières : un commentaire ou un
   point-virgule dans une chaîne ne peut pas tromper le filtre.
2. **Connexion verrouillée** : base ouverte en ``read_only``, ``enable_external_access=false``
   (aucun fichier, aucun réseau : ``read_csv``, ``read_json``, ``read_text``, ``glob``, ``COPY``,
   ``ATTACH`` de fichiers, ``INSTALL`` échouent), chargement automatique d'extensions coupé,
   puis ``lock_configuration=true`` : plus aucun ``SET`` ne peut rouvrir ces portes.
3. **Ressources bornées** : mémoire et fils d'exécution limités, délai maximal appliqué par un
   minuteur qui appelle ``interrupt()``, nombre de lignes renvoyées plafonné (``truncated``),
   taille des cellules texte plafonnée, nombre de requêtes simultanées limité.
4. **Isolement des secrets** : la base du joueur ne contient pas la vérité (``truth.json`` est
   un fichier séparé, inaccessible puisque l'accès aux fichiers est coupé) ; ``sealed/`` n'est
   jamais attaché.
"""
from __future__ import annotations

import datetime as _dt
import decimal
import difflib
import math
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

MAX_SQL_CHARS = 100_000
MAX_CELL_CHARS = 20_000
ALLOWED_TYPES = {"SELECT", "EXPLAIN"}
SYSTEM_SCHEMAS = {"information_schema", "pg_catalog"}
BUSINESS_SCHEMAS = {"erp", "wms", "tms", "hr", "bi"}
# Fonctions système qui exposeraient des chemins du disque (base, dossier temporaire, secrets) ou qui exécutent
# une requête passée en texte (contournement de l'analyse) : refusées avant exécution.
DENIED_FUNCTIONS = {
    "duckdb_databases", "pragma_database_list", "duckdb_settings", "current_setting", "duckdb_temporary_files",
    "duckdb_extensions", "duckdb_secrets", "which_secret", "duckdb_logs", "duckdb_log_contexts", "query", "query_table",
    "pragma_user_agent", "duckdb_secret_types", "pragma_metadata_info", "pragma_storage_info", "pragma_database_size",
}


class SqlUserError(Exception):
    """Erreur destinée au joueur : message clair en français, indice facultatif."""

    def __init__(self, kind: str, message: str, hint: str | None = None, raw: str | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.hint = hint
        self.raw = raw

    def to_dict(self) -> dict:
        return {"kind": self.kind, "message": self.message, "hint": self.hint, "raw": self.raw}


class DataNotReady(Exception):
    pass


@dataclass
class QueryResult:
    columns: list[str]
    types: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    elapsed_ms: int
    query_id: str | None = None
    tables: list[str] = field(default_factory=list)
    aggregates: bool = False
    metadata: bool = False

    def to_dict(self) -> dict:
        return {
            "columns": self.columns,
            "types": self.types,
            "rows": self.rows,
            "row_count": self.row_count,
            "truncated": self.truncated,
            "elapsed_ms": self.elapsed_ms,
            "query_id": self.query_id,
        }


def _json_value(v: Any) -> Any:
    """Convertit une valeur DuckDB en valeur JSON sûre."""
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, decimal.Decimal):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, str):
        return v if len(v) <= MAX_CELL_CHARS else v[:MAX_CELL_CHARS] + "…"
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, _dt.timedelta):
        return str(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        return "\\x" + b[:2000].hex()
    if isinstance(v, dict):
        return {str(k): _json_value(x) for k, x in list(v.items())[:1000]}
    if isinstance(v, (list, tuple)):
        return [_json_value(x) for x in list(v)[:1000]]
    return _json_value(str(v))


@dataclass
class SqlBox:
    db_path: Path
    timeout_s: float = 20.0
    max_rows: int = 10_000
    memory_limit: str = "2GB"
    threads: int = 4
    max_concurrent: int = 3
    _conn: duckdb.DuckDBPyConnection | None = field(default=None, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _sem: threading.BoundedSemaphore | None = field(default=None, init=False, repr=False)
    _schema_cache: dict | None = field(default=None, init=False, repr=False)
    _aggregate_names: set | None = field(default=None, init=False, repr=False)

    # -- connexion -----------------------------------------------------------------
    def _connect(self) -> duckdb.DuckDBPyConnection:
        with self._lock:
            if self._conn is None:
                if not Path(self.db_path).is_file():
                    raise DataNotReady(
                        f"Base de données absente ({Path(self.db_path).parent.name}/arena.duckdb). "
                        "Générez les données : bin/arena generate --profile <profil>."
                    )
                cfg = {
                    "enable_external_access": False,
                    "autoload_known_extensions": False,
                    "autoinstall_known_extensions": False,
                    "allow_community_extensions": False,
                    "memory_limit": self.memory_limit,
                    "threads": self.threads,
                    "lock_configuration": True,
                }
                self._conn = duckdb.connect(str(self.db_path), read_only=True, config=cfg)
                self._sem = threading.BoundedSemaphore(self.max_concurrent)
            return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
                self._schema_cache = None

    @property
    def ready(self) -> bool:
        return Path(self.db_path).is_file()

    # -- filtre --------------------------------------------------------------------
    def check_sql(self, sql: str, conn: duckdb.DuckDBPyConnection | None = None) -> str:
        """Valide le texte et renvoie l'instruction unique à exécuter."""
        if not isinstance(sql, str) or not sql.strip():
            raise SqlUserError("vide", "La requête est vide.", "Écrivez une requête SELECT, par exemple : SELECT * FROM ref.calendar LIMIT 10")
        if len(sql) > MAX_SQL_CHARS:
            raise SqlUserError("trop_longue", f"Requête trop longue (plus de {MAX_SQL_CHARS} caractères).")
        if "\x00" in sql:
            raise SqlUserError("caractere_interdit", "La requête contient un caractère nul.")
        own = conn is None
        conn = conn or self._connect().cursor()
        try:
            statements = conn.extract_statements(sql)
        except duckdb.Error as e:
            raise translate_error(e, self._table_names()) from None
        finally:
            if own:
                conn.close()
        if len(statements) == 0:
            raise SqlUserError("vide", "La requête ne contient aucune instruction (seulement des commentaires ?).")
        if len(statements) > 1:
            raise SqlUserError(
                "multi_instructions",
                f"Une seule instruction à la fois : {len(statements)} instructions détectées.",
                "Retirez les points-virgules intermédiaires ou exécutez les requêtes une par une.",
            )
        st = statements[0]
        kind = getattr(st.type, "name", str(st.type)).upper()
        if kind not in ALLOWED_TYPES:
            label = kind.lower()
            hint = "Le bac à sable est en lecture seule : SELECT, WITH, DESCRIBE, SHOW, SUMMARIZE et EXPLAIN sont acceptés."
            if kind == "MULTI":
                hint = "PIVOT direct n'est pas accepté ; utilisez la forme SELECT … FROM (PIVOT …) ou une agrégation conditionnelle (SUM(CASE WHEN …))."
            raise SqlUserError("instruction_interdite", f"Instruction non autorisée ({label}).", hint)
        info = self.analyze(sql)
        denied = sorted((info.get("functions", set()) | {t.split(".")[-1] for t in info.get("tables", [])}) & DENIED_FUNCTIONS)
        if denied:
            raise SqlUserError("fonction_systeme_interdite", f"Fonction système non autorisée dans le bac à sable : {', '.join(denied)}.",
                               "Les tables et colonnes de la mission sont décrites dans le dictionnaire de données (DESCRIBE schema.table, SHOW ALL TABLES).")
        return sql

    # -- analyse syntaxique (arbre de DuckDB) ----------------------------------------------
    def analyze(self, sql: str) -> dict:
        """Tables lues (``schema.table``), fonctions appelées, présence d'agrégat ou de GROUP BY.

        S'appuie sur ``json_serialize_sql`` (analyseur de DuckDB) ; une instruction non sérialisable
        (DESCRIBE, SHOW…) renvoie des ensembles vides."""
        import json as _json
        empty = {"tables": [], "functions": set(), "aggregates": False, "metadata": False}
        explained = False
        cur = self._connect().cursor()
        try:
            raw = cur.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()[0]
            if '"error":true' in raw.replace(" ", ""):
                # EXPLAIN n'est pas sérialisable : on analyse l'instruction expliquée
                inner = _EXPLAIN.sub("", _COMMENTS.sub(" ", sql), count=1)
                if inner != _COMMENTS.sub(" ", sql):
                    explained = True
                    raw = cur.execute("SELECT json_serialize_sql(?)", [inner]).fetchone()[0]
            if self._aggregate_names is None:
                self._aggregate_names = {r[0].lower() for r in cur.execute(
                    "SELECT DISTINCT function_name FROM duckdb_functions() WHERE function_type = 'aggregate'").fetchall()}
        except duckdb.Error:
            return empty
        finally:
            cur.close()
        try:
            tree = _json.loads(raw)
        except ValueError:
            return empty
        if tree.get("error"):
            return empty
        tables: set[str] = set()
        funcs: set[str] = set()
        grouped = False
        metadata = explained  # un plan d'exécution n'est pas une donnée métier

        def walk(x: Any) -> None:
            nonlocal grouped, metadata
            if isinstance(x, dict):
                if x.get("type") == "SHOW_REF":
                    metadata = True
                if x.get("type") == "BASE_TABLE" and x.get("table_name"):
                    schema = (x.get("schema_name") or "").lower()
                    tables.add(f"{schema}.{x['table_name'].lower()}" if schema else x["table_name"].lower())
                if isinstance(x.get("function_name"), str):
                    funcs.add(x["function_name"].lower())
                if x.get("group_expressions"):
                    grouped = True
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        walk(tree)
        aggs = grouped or bool(funcs & (self._aggregate_names or set()))
        return {"tables": sorted(tables), "functions": funcs, "aggregates": aggs, "metadata": metadata}

    # -- exécution -----------------------------------------------------------------
    def execute(self, sql: str) -> QueryResult:
        try:
            return self._execute(sql)
        except SqlUserError as e:
            raise self._scrub(e) from None

    def _scrub(self, e: SqlUserError) -> SqlUserError:
        """Aucun chemin du disque (base, dossier du compte) dans un message renvoyé au joueur."""
        p = Path(self.db_path).resolve()
        needles = sorted({str(p), str(p.parent), str(Path(self.db_path)), str(Path.home())}, key=len, reverse=True)
        def clean(t: str | None) -> str | None:
            if not t:
                return t
            for n in needles:
                if n and n != "/":
                    t = t.replace(n, "<base>" if n.endswith(p.name) else "<dossier>")
            return t
        e.message, e.hint, e.raw = clean(e.message), clean(e.hint), clean(e.raw)
        return e

    def _execute(self, sql: str) -> QueryResult:
        base = self._connect()
        assert self._sem is not None
        if not self._sem.acquire(timeout=self.timeout_s):
            raise SqlUserError("occupe", "Trop de requêtes en cours. Réessayez dans un instant.")
        cur = base.cursor()  # une connexion par requête : sûr entre fils d'exécution
        try:
            self.check_sql(sql, cur)
        except BaseException:
            cur.close()
            self._sem.release()
            raise
        timed_out = threading.Event()

        def _stop() -> None:
            timed_out.set()
            try:
                cur.interrupt()
            except Exception:  # pragma: no cover - interruption au mieux
                pass

        timer = threading.Timer(self.timeout_s, _stop)
        t0 = time.perf_counter()
        try:
            timer.start()
            try:
                cur.execute(sql)
                desc = cur.description or []
                raw_rows = cur.fetchmany(self.max_rows + 1) if desc else []
            except duckdb.Error as e:
                if timed_out.is_set() or isinstance(e, getattr(duckdb, "InterruptException", ())):
                    raise SqlUserError(
                        "delai_depasse",
                        f"Requête interrompue : plus de {self.timeout_s:g} s d'exécution.",
                        "Filtrez davantage (WHERE sur une période), agrégez plus tôt, ou vérifiez qu'une jointure n'explose pas (condition ON manquante).",
                        raw=str(e)[:500],
                    ) from None
                raise translate_error(e, self._table_names()) from None
        finally:
            timer.cancel()
            try:
                cur.close()
            finally:
                self._sem.release()
        elapsed = int((time.perf_counter() - t0) * 1000)
        truncated = len(raw_rows) > self.max_rows
        rows = [[_json_value(v) for v in r] for r in raw_rows[: self.max_rows]]
        info = self.analyze(sql)
        return QueryResult(
            columns=[d[0] for d in desc],
            types=[str(d[1]) for d in desc],
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=elapsed,
            tables=info["tables"],
            aggregates=info["aggregates"],
            metadata=info["metadata"],
        )

    # -- dictionnaire de données ---------------------------------------------------
    def schema(self) -> dict:
        if self._schema_cache is not None:
            return self._schema_cache
        conn = self._connect()
        cur = conn.cursor()
        try:
            schemas_rows = cur.execute(
                "SELECT schema_name, comment FROM duckdb_schemas() WHERE NOT internal AND database_name = current_database()"
            ).fetchall()
            tables = cur.execute(
                "SELECT schema_name, table_name, comment, estimated_size FROM duckdb_tables() "
                "WHERE database_name = current_database() AND NOT internal AND NOT temporary"
            ).fetchall()
            views = cur.execute(
                "SELECT schema_name, view_name, comment, sql FROM duckdb_views() "
                "WHERE database_name = current_database() AND NOT internal AND NOT temporary"
            ).fetchall()
            cols = cur.execute(
                "SELECT schema_name, table_name, column_name, data_type, comment, is_nullable, column_index "
                "FROM duckdb_columns() WHERE database_name = current_database() AND NOT internal "
                "ORDER BY schema_name, table_name, column_index"
            ).fetchall()
        finally:
            cur.close()
        by_rel: dict[tuple[str, str], list[dict]] = {}
        for s, t, c, dtype, comment, nullable, _ in cols:
            by_rel.setdefault((s, t), []).append(
                {"name": c, "type": dtype, "comment": comment or None, "nullable": bool(nullable)}
            )
        out: dict[str, dict] = {}
        for s, comment in schemas_rows:
            if s in SYSTEM_SCHEMAS:
                continue
            out[s] = {"name": s, "comment": comment or None, "tables": []}
        for s, t, comment, size in tables:
            if s in out:
                out[s]["tables"].append({"name": t, "kind": "table", "comment": comment or None,
                                         "estimated_rows": size, "columns": by_rel.get((s, t), [])})
        for s, t, comment, sql in views:
            if s in out:
                out[s]["tables"].append({"name": t, "kind": "view", "comment": comment or None,
                                         "sql": sql, "columns": by_rel.get((s, t), [])})
        schemas = [v for v in out.values() if v["tables"]]
        for v in schemas:
            v["tables"].sort(key=lambda x: x["name"])
        schemas.sort(key=lambda x: x["name"])
        self._schema_cache = {"schemas": schemas}
        return self._schema_cache

    def _table_names(self) -> list[str]:
        try:
            sch = self.schema()
        except Exception:
            return []
        return [f"{s['name']}.{t['name']}" for s in sch["schemas"] for t in s["tables"]]

    def column_names(self) -> list[str]:
        try:
            sch = self.schema()
        except Exception:
            return []
        return sorted({c["name"] for s in sch["schemas"] for t in s["tables"] for c in t["columns"]})


# -- traduction des erreurs ---------------------------------------------------------

_COMMENTS = re.compile(r"/\*.*?\*/|--[^\n]*", re.S)
_EXPLAIN = re.compile(r"^\s*explain(\s+analyze)?\s+", re.I)


def is_evidence(q: dict) -> bool:
    """Une requête du journal appuie une affirmation si elle a réussi, lit au moins une table métier
    (erp, wms, tms, hr, bi), n'est pas une simple description de structure, et renvoie plus d'une ligne ou agrège."""
    if q.get("error_kind") is not None:
        return False
    tables = q.get("tables") or []
    if not any(t.split(".")[0] in BUSINESS_SCHEMAS for t in tables if "." in t):
        return False
    if q.get("metadata"):
        return False
    return (q.get("row_count") or 0) > 1 or bool(q.get("aggregates"))


_RE_TABLE = re.compile(r'Table with name "?([\w.]+)"? does not exist', re.I)
_RE_COLUMN = re.compile(r'Referenced column "([^"]+)" not found', re.I)
_RE_CANDIDATES = re.compile(r'Candidate bindings: (.+?)(?:\n|$)', re.I)
_RE_FUNC = re.compile(r'(Scalar|Table|Aggregate) Function with name "?(\w+)"? does not exist', re.I)
_RE_DIDYOUMEAN = re.compile(r'Did you mean "([^"]+)"', re.I)
_RE_SYNTAX = re.compile(r'syntax error at or near "([^"]*)"', re.I)
_RE_SYNTAX_END = re.compile(r'syntax error at end of input', re.I)
_RE_GROUPBY = re.compile(r'column "?([\w.]+)"? must appear in the GROUP BY clause', re.I)
_RE_SCHEMA = re.compile(r'(?:Schema with name "?(\w+)"? does not exist|because schema "(\w+)" does not exist)', re.I)
_RE_AMBIG = re.compile(r'Ambiguous reference to column name "([^"]+)"', re.I)
_RE_CONVERSION = re.compile(r'Could not convert (?:string )?(.+?) to (\w+)', re.I)
_RE_LINE = re.compile(r'\n\s*LINE \d+:.*', re.S)


def _close(name: str, candidates: list[str], n: int = 3) -> list[str]:
    low = {c.lower(): c for c in candidates}
    short = {c.split(".")[-1].lower(): c for c in candidates}
    found = difflib.get_close_matches(name.lower(), list(low), n=n, cutoff=0.5)
    found += [short[k] for k in difflib.get_close_matches(name.split(".")[-1].lower(), list(short), n=n, cutoff=0.5)]
    seen: list[str] = []
    for f in found:
        f = low.get(f, f)
        if f not in seen:
            seen.append(f)
    return seen[:n]


def translate_error(e: Exception, tables: list[str] | None = None) -> SqlUserError:
    """Traduit une erreur DuckDB en message compréhensible pour un apprenant."""
    raw = str(e)
    head = _RE_LINE.sub("", raw).strip()
    tables = tables or []
    if isinstance(e, getattr(duckdb, "PermissionException", ())) or "disabled by configuration" in raw:
        return SqlUserError(
            "acces_refuse",
            "Accès refusé : le bac à sable ne lit que les tables de la base de la mission (aucun fichier, réseau ou extension).",
            "Interrogez les schémas erp, wms, tms, hr, ref et bi ; la liste complète est dans le dictionnaire de données.",
            raw=head[:500],
        )
    if "read-only" in raw.lower() or "read only" in raw.lower():
        return SqlUserError("lecture_seule", "La base est en lecture seule : aucune modification n'est possible.", raw=head[:500])
    if "locked" in raw.lower() and "configuration" in raw.lower():
        return SqlUserError("configuration_verrouillee", "Les réglages du moteur SQL sont verrouillés dans le bac à sable.", raw=head[:500])
    m = _RE_SCHEMA.search(raw)
    if m:
        schemas = sorted({t.split(".")[0] for t in tables})
        return SqlUserError("schema_inconnu", f"Le schéma « {m.group(1) or m.group(2)} » n'existe pas.",
                            ("Schémas disponibles : " + ", ".join(schemas) + ".") if schemas else None, raw=head[:500])
    m = _RE_TABLE.search(raw)
    if m:
        name = m.group(1)
        sugg = _close(name, tables)
        hint = ("Tables proches : " + ", ".join(sugg) + ".") if sugg else None
        if "." not in name:
            hint = (hint + " " if hint else "") + "Préfixez la table par son schéma (ex. erp.orders)."
        return SqlUserError("table_inconnue", f"La table « {name} » n'existe pas.", hint, raw=head[:500])
    m = _RE_COLUMN.search(raw)
    if m:
        cands = _RE_CANDIDATES.search(raw)
        hint = None
        if cands:
            hint = "Colonnes disponibles proches : " + cands.group(1).replace('"', "").strip() + "."
        return SqlUserError("colonne_inconnue", f"La colonne « {m.group(1)} » est introuvable dans les tables de la clause FROM.",
                            hint or "Vérifiez l'orthographe et l'alias de table (DESCRIBE schema.table liste les colonnes).", raw=head[:500])
    m = _RE_AMBIG.search(raw)
    if m:
        return SqlUserError("colonne_ambigue", f"La colonne « {m.group(1)} » existe dans plusieurs tables jointes.",
                            "Préfixez-la par l'alias de la table (ex. o.order_id).", raw=head[:500])
    m = _RE_FUNC.search(raw)
    if m:
        dym = _RE_DIDYOUMEAN.search(raw)
        return SqlUserError("fonction_inconnue", f"La fonction « {m.group(2)} » n'existe pas (ou n'est pas autorisée).",
                            f"Vouliez-vous dire « {dym.group(1)} » ?" if dym else None, raw=head[:500])
    m = _RE_GROUPBY.search(raw)
    if m:
        return SqlUserError("group_by", f"La colonne « {m.group(1)} » doit figurer dans GROUP BY ou être agrégée.",
                            "Chaque colonne du SELECT est soit dans GROUP BY, soit dans une fonction d'agrégat (SUM, COUNT, AVG…). Astuce DuckDB : GROUP BY ALL.",
                            raw=head[:500])
    m = _RE_SYNTAX.search(raw)
    if m:
        return SqlUserError("syntaxe", f"Erreur de syntaxe près de « {m.group(1)} ».",
                            "Vérifiez virgules, parenthèses et mots-clés juste avant cet endroit.", raw=raw[:500])
    if _RE_SYNTAX_END.search(raw):
        return SqlUserError("syntaxe", "Erreur de syntaxe : la requête se termine trop tôt.",
                            "Une parenthèse ou une clause est peut-être incomplète.", raw=raw[:500])
    if "Conversion Error" in raw and not _RE_CONVERSION.search(raw):
        return SqlUserError("conversion", "Conversion impossible : " + head.split(":", 1)[-1].strip()[:200],
                            "Comparez des valeurs de même type ; pour une date littérale : DATE '2026-05-01'.", raw=head[:500])
    m = _RE_CONVERSION.search(raw)
    if m:
        return SqlUserError("conversion", f"Conversion impossible de {m.group(1)} en {m.group(2)}.",
                            "Comparez des valeurs de même type ; pour une date littérale : DATE '2026-05-01'.", raw=head[:500])
    if isinstance(e, getattr(duckdb, "OutOfMemoryException", ())) or "out of memory" in raw.lower():
        return SqlUserError("memoire", "Requête trop gourmande en mémoire pour le bac à sable.",
                            "Agrégez ou filtrez avant de joindre ; évitez de produire des listes géantes.", raw=head[:500])
    if "division by zero" in raw.lower():
        return SqlUserError("division_par_zero", "Division par zéro.", "Utilisez NULLIF(denominateur, 0).", raw=head[:500])
    if isinstance(e, getattr(duckdb, "ParserException", ())):
        return SqlUserError("syntaxe", "Erreur de syntaxe.", raw=raw[:500])
    return SqlUserError("erreur_sql", "Le moteur SQL a refusé la requête : " + head[:300], raw=head[:500])
