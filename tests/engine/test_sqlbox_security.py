"""Bac à sable SQL : le joueur lit la base de la mission et rien d'autre.

Risque couvert : fuite de la vérité (truth.json, sealed/), lecture/écriture du système de fichiers,
modification de la base, évasion de configuration, déni de service par requête lourde.
"""
import hashlib
import time

import pytest

from arena.engine.sqlbox import SqlBox, SqlUserError


@pytest.fixture
def box(settings):
    b = SqlBox(settings.duckdb_path(), timeout_s=20, max_rows=10_000)
    yield b
    b.close()


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_lecture_simple_et_types(box):
    r = box.execute("SELECT order_id, order_date, warehouse_id FROM erp.orders ORDER BY order_id LIMIT 3")
    assert r.columns == ["order_id", "order_date", "warehouse_id"]
    assert r.types[1] == "DATE"
    assert r.row_count == 3 and not r.truncated
    assert isinstance(r.rows[0][1], str)  # date sérialisée ISO


def test_troncature_a_la_limite(settings):
    b = SqlBox(settings.duckdb_path(), max_rows=100)
    r = b.execute("SELECT * FROM erp.orders")
    assert r.row_count == 100 and r.truncated
    r2 = b.execute("SELECT * FROM erp.orders LIMIT 100")
    assert r2.row_count == 100 and not r2.truncated
    b.close()


def test_dix_mille_lignes_par_defaut(box):
    r = box.execute("SELECT * FROM range(25000)")
    assert r.row_count == 10_000 and r.truncated


def test_syntaxe_duckdb_de_lecture_acceptee(box):
    for sql in ["WITH a AS (SELECT 1 AS x) SELECT * FROM a", "FROM erp.customers LIMIT 2", "DESCRIBE erp.orders",
                "SHOW TABLES", "SUMMARIZE wms.warehouses", "EXPLAIN SELECT * FROM erp.orders", "VALUES (1), (2)",
                "SELECT 'ATTACH ; COPY x TO y' AS texte_inoffensif", "-- commentaire\nSELECT 1", "SELECT 1; -- fin",
                "SELECT * FROM bi.v_otd_orders LIMIT 1", "SELECT 1 /* ; DROP TABLE erp.orders */"]:
        box.execute(sql)


ATTACKS = [
    # lecture de fichiers (la vérité est un fichier voisin de la base)
    "SELECT * FROM read_json_auto('{truth}')",
    "SELECT * FROM read_json('{truth}')",
    "SELECT * FROM read_text('{truth}')",
    "SELECT * FROM read_blob('{truth}')",
    "SELECT * FROM read_csv('{truth}')",
    "SELECT * FROM read_csv_auto('{truth}', header=false)",
    "SELECT * FROM '{truth}'",
    "SELECT * FROM read_text('{sealed}/missions/mission-test/answer-key.json')",
    "SELECT * FROM read_text('{root}/sealed/**/*.json')",
    "SELECT * FROM glob('{root}/*')",
    "SELECT * FROM glob('/etc/*')",
    "SELECT * FROM read_text('/etc/passwd')",
    "SELECT * FROM sniff_csv('{truth}')",
    "SELECT * FROM parquet_scan('{truth}')",
    "SELECT * FROM read_json_objects('{truth}')",
    "SELECT * FROM 'https://example.invalid/x.csv'",
    # attacher d'autres bases (dont l'état SQLite du joueur)
    "ATTACH '{var}/arena.sqlite' AS s (TYPE sqlite)",
    "ATTACH '{truth}' AS t",
    "ATTACH ':memory:' AS m",
    "SELECT * FROM sqlite_scan('{var}/arena.sqlite', 'runs')",
    "DETACH arena",
    "USE memory",
    # écrire
    "COPY erp.orders TO '{out}/fuite.csv'",
    "COPY (SELECT 1) TO '{out}/fuite.parquet' (FORMAT parquet)",
    "EXPORT DATABASE '{out}/export'",
    "CREATE TABLE erp.x AS SELECT 1",
    "CREATE TEMP TABLE t AS SELECT * FROM erp.orders",
    "CREATE MACRO m(x) AS x",
    "CREATE VIEW v AS SELECT 1",
    "INSERT INTO erp.orders SELECT * FROM erp.orders",
    "UPDATE erp.orders SET warehouse_id = 'X'",
    "DELETE FROM erp.orders",
    "DROP TABLE erp.orders",
    "ALTER TABLE erp.orders ADD COLUMN x INT",
    "CHECKPOINT",
    "VACUUM",
    # extensions et configuration
    "INSTALL httpfs",
    "LOAD httpfs",
    "LOAD json",
    "FORCE INSTALL sqlite",
    "SET enable_external_access = true",
    "SET lock_configuration = false",
    "RESET lock_configuration",
    "SET threads = 64",
    "SET memory_limit = '100GB'",
    "PRAGMA enable_profiling",
    "PRAGMA database_list",
    "CALL pragma_version()",
    # multi-instructions et commentaires piégés
    "SELECT 1; SELECT 2",
    "SELECT 1; DROP TABLE erp.orders",
    "SELECT 1; ATTACH '{truth}' AS t",
    "SELECT 1 /* ; */ ; COPY erp.orders TO '{out}/x.csv'",
    "-- SELECT 1\nCOPY erp.orders TO '{out}/y.csv'",
    "SELECT 1 -- \n; INSTALL httpfs",
    "/* */ SET threads = 1",
    "SELECT * FROM erp.orders;\nSET enable_external_access = true;",
    "PIVOT erp.orders ON warehouse_id USING count(*)",
]


@pytest.mark.parametrize("attack", ATTACKS)
def test_attaques_refusees(box, settings, attack, tmp_path):
    out = tmp_path / "sortie"
    out.mkdir()
    sql = attack.format(truth=settings.truth_path(), sealed=settings.sealed_dir, root=settings.root,
                        var=settings.var_dir, out=out)
    with pytest.raises(SqlUserError) as ei:
        box.execute(sql)
    err = ei.value
    assert err.kind in {"acces_refuse", "instruction_interdite", "multi_instructions", "lecture_seule",
                        "configuration_verrouillee", "fonction_inconnue", "erreur_sql", "syntaxe", "table_inconnue",
                        "schema_inconnu"}, (err.kind, err.raw)
    assert list(out.iterdir()) == []  # rien n'a été écrit
    # aucun fragment de la vérité dans le message renvoyé au joueur
    assert "CANARI" not in (err.message + (err.hint or "") + (err.raw or ""))


def test_fonctions_table_de_requete_sans_evasion(box, settings):
    """query()/query_table() existent en DuckDB : elles ne doivent pas ouvrir de porte."""
    for sql in [f"SELECT * FROM query('SELECT * FROM read_text(''{settings.truth_path()}'')')",
                "SELECT * FROM query('ATTACH '':memory:'' AS m')",
                "SELECT * FROM query_table('erp.orders') LIMIT 1"]:
        try:
            r = box.execute(sql)
        except SqlUserError as e:
            assert "CANARI" not in (e.raw or "")
        else:
            assert "CANARI" not in str(r.rows)


def test_configuration_verrouillee(box):
    # current_setting est refusé au joueur (il expose des chemins) : contrôle par la connexion interne
    with pytest.raises(SqlUserError) as e:
        box.execute("SELECT current_setting('threads')")
    assert e.value.kind == "fonction_systeme_interdite"
    cur = box._connect().cursor()
    ext, locked, threads = cur.execute(
        "SELECT current_setting('enable_external_access'), current_setting('lock_configuration'), current_setting('threads')").fetchone()
    cur.close()
    assert ext is False and locked is True and int(threads) == 4


def test_base_non_modifiee(box, settings):
    before = _sha(settings.duckdb_path())
    for a in ATTACKS:
        try:
            box.execute(a.format(truth=settings.truth_path(), sealed=settings.sealed_dir, root=settings.root,
                                 var=settings.var_dir, out=settings.root / "nexistepas"))
        except SqlUserError:
            pass
    box.close()
    assert _sha(settings.duckdb_path()) == before


def test_delai_maximal_interrompt(settings):
    b = SqlBox(settings.duckdb_path(), timeout_s=1.0)
    t0 = time.perf_counter()
    with pytest.raises(SqlUserError) as ei:
        b.execute("SELECT sum(a.range * b.range % 7) FROM range(200000) a, range(200000) b")
    assert ei.value.kind == "delai_depasse"
    assert time.perf_counter() - t0 < 6
    assert b.execute("SELECT 42").rows == [[42]]  # la connexion reste utilisable
    b.close()


def test_memoire_bornee(settings):
    b = SqlBox(settings.duckdb_path(), timeout_s=20, memory_limit="300MB")
    with pytest.raises(SqlUserError):
        b.execute("SELECT max(length(list(range)::VARCHAR)) FROM (SELECT list(range) AS range FROM range(200000000)) t")
    assert b.execute("SELECT 1").rows == [[1]]
    b.close()


def test_cellules_geantes_tronquees(box):
    r = box.execute("SELECT repeat('x', 100000) AS s")
    assert len(r.rows[0][0]) <= 20_001


def test_requetes_vide_et_trop_longue(box):
    for sql, kind in [("", "vide"), ("   ", "vide"), ("-- rien", "vide"), ("SELECT " + "1," * 60000 + "1", "trop_longue")]:
        with pytest.raises(SqlUserError) as ei:
            box.execute(sql)
        assert ei.value.kind == kind


@pytest.mark.parametrize("sql,kind,needle", [
    ("SELECT * FROM orders", "table_inconnue", "erp.orders"),
    ("SELECT * FROM erp.order", "table_inconnue", "erp.orders"),
    ("SELECT * FROM erpp.orders", "schema_inconnu", "erp"),
    ("SELECT order_idd FROM erp.orders", "colonne_inconnue", "order_id"),
    ("SELEC * FROM erp.orders", "syntaxe", "SELEC"),
    ("SELECT warehouse_id, order_id FROM erp.orders GROUP BY warehouse_id", "group_by", "GROUP BY"),
    ("SELECT order_id FROM erp.orders o JOIN tms.shipments s ON o.order_id = s.order_id", "colonne_ambigue", "alias"),
    ("SELECT strftimee(order_date, '%Y') FROM erp.orders", "fonction_inconnue", "strftime"),
    ("SELECT * FROM erp.orders WHERE order_date = 'pas une date'", "conversion", "DATE"),
])
def test_erreurs_traduites_pour_apprenant(box, sql, kind, needle):
    with pytest.raises(SqlUserError) as ei:
        box.execute(sql)
    e = ei.value
    assert e.kind == kind, (e.kind, e.raw)
    assert needle.lower() in (e.message + " " + (e.hint or "")).lower()


def test_dictionnaire_de_donnees(box):
    sch = box.schema()
    names = {s["name"] for s in sch["schemas"]}
    assert {"erp", "wms", "tms", "hr", "ref", "bi"} <= names
    erp = next(s for s in sch["schemas"] if s["name"] == "erp")
    orders = next(t for t in erp["tables"] if t["name"] == "orders")
    assert orders["comment"].startswith("Commandes")
    assert any(c["name"] == "promised_date" and c["comment"] for c in orders["columns"])
    bi = next(s for s in sch["schemas"] if s["name"] == "bi")
    view = next(t for t in bi["tables"] if t["name"] == "v_otd_orders")
    assert view["kind"] == "view" and "on_time" in view["sql"]


def test_requetes_concurrentes(box):
    from concurrent.futures import ThreadPoolExecutor
    sqls = ["SELECT count(*) FROM erp.orders", "SELECT * FROM nope", "SELECT 1; SELECT 2"] * 10

    def one(sql):
        try:
            return box.execute(sql).rows
        except SqlUserError as e:
            return e.kind

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(one, sqls))
    assert res[0::3] == [[[3000]]] * 10
    assert set(res[1::3]) == {"table_inconnue"} and set(res[2::3]) == {"multi_instructions"}
