"""La base DuckDB et le calcul numpy donnent les mêmes OTD, pour les trois définitions."""
import duckdb
import pytest

from arena.sim import kpi

SQL_DEF = {
    "official": "SELECT kpi_month, round(100.0 * avg(on_time::INT), 3) FROM bi.v_otd_orders GROUP BY 1",
    "first_delivered_by_delivery_month": """
        WITH fs AS (SELECT shipment_id, MIN(event_ts) AS ts FROM tms.tracking_events
                    WHERE event_type = 'DELIVERED' GROUP BY 1),
             fo AS (SELECT s.order_id, MAX(CAST(fs.ts AS DATE)) AS d FROM tms.shipments s JOIN fs USING (shipment_id) GROUP BY 1)
        SELECT strftime(d, '%Y-%m'), round(100.0 * avg((d <= o.promised_date)::INT), 3)
        FROM erp.orders o JOIN fo USING (order_id) WHERE o.status <> 'CANCELLED' GROUP BY 1""",
    "first_delivered_by_promise_month_incl_open": """
        WITH fs AS (SELECT shipment_id, MIN(event_ts) AS ts FROM tms.tracking_events
                    WHERE event_type = 'DELIVERED' GROUP BY 1),
             fo AS (SELECT s.order_id, count(*) AS n_s, count(fs.ts) AS n_d, MAX(CAST(fs.ts AS DATE)) AS d
                    FROM tms.shipments s LEFT JOIN fs USING (shipment_id) GROUP BY 1)
        SELECT strftime(o.promised_date, '%Y-%m'),
               round(100.0 * avg((fo.n_d = fo.n_s AND fo.d <= o.promised_date)::INT), 3)
        FROM erp.orders o LEFT JOIN fo USING (order_id)
        WHERE o.status <> 'CANCELLED'
          AND ((fo.n_d = fo.n_s AND fo.n_s > 0) OR o.promised_date <= DATE '2026-05-31')
        GROUP BY 1""",
}


@pytest.mark.parametrize("definition", kpi.DEFINITIONS)
def test_otd_sql_egal_numpy(db_short, definition):
    res, path = db_short
    ref = kpi.monthly(res, kpi.otd_flags(res, kpi.order_measures(res)))[definition]["global"]
    con = duckdb.connect(str(path), read_only=True)
    got = dict(con.execute(SQL_DEF[definition]).fetchall())
    con.close()
    for mo in ("2026-03", "2026-04", "2026-05"):
        assert got[mo] == pytest.approx(ref[mo]["otd_pct"], abs=0.01), (definition, mo)


def test_tableau_officiel(db_short):
    res, path = db_short
    ref = kpi.monthly(res, kpi.otd_flags(res, kpi.order_measures(res)))["official"]["global"]
    con = duckdb.connect(str(path), read_only=True)
    rows = dict(con.execute("SELECT month, otd_pct FROM bi.kpi_otd_monthly").fetchall())
    con.close()
    for mo, v in rows.items():
        assert v == pytest.approx(ref[mo]["otd_pct"], abs=0.051)


def test_commentaires_complets(db_short):
    _, path = db_short
    con = duckdb.connect(str(path), read_only=True)
    t = con.execute("""SELECT count(*) FROM duckdb_tables() WHERE schema_name IN ('erp','wms','tms','hr','ref','bi')
                       AND (comment IS NULL OR comment = '')""").fetchall()[0][0]
    c = con.execute("""SELECT count(*) FROM duckdb_columns() WHERE schema_name IN ('erp','wms','tms','hr','ref','bi')
                       AND (comment IS NULL OR comment = '')""").fetchall()[0][0]
    con.close()
    assert t == 0 and c == 0
