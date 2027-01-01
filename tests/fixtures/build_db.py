"""Construit une petite base DuckDB de test avec quelques tables des schémas du contrat (données neutres)."""
from __future__ import annotations

from pathlib import Path

import duckdb

SQL = """
CREATE SCHEMA erp; CREATE SCHEMA wms; CREATE SCHEMA tms; CREATE SCHEMA hr; CREATE SCHEMA ref; CREATE SCHEMA bi;
CREATE TABLE ref.regions AS SELECT * FROM (VALUES ('REG-1', 'Région une'), ('REG-2', 'Région deux')) t(region_id, name);
CREATE TABLE ref.calendar AS SELECT d::DATE AS date, dayofweek(d) NOT IN (0, 6) AS is_business_day
  FROM range(DATE '2026-01-01', DATE '2026-06-01', INTERVAL 1 DAY) t(d);
CREATE TABLE wms.warehouses AS SELECT * FROM (VALUES ('WH-A', 'Entrepôt A'), ('WH-B', 'Entrepôt B'), ('WH-C', 'Entrepôt C')) t(warehouse_id, name);
CREATE TABLE tms.carriers AS SELECT * FROM (VALUES ('CAR-X', 'Transporteur X'), ('CAR-Y', 'Transporteur Y')) t(carrier_id, name);
CREATE TABLE erp.customers AS SELECT 'CU-' || i AS customer_id, CASE i % 3 WHEN 0 THEN 'B2B-KEY' WHEN 1 THEN 'B2B' ELSE 'B2C' END AS segment
  FROM range(50) t(i);
CREATE TABLE erp.orders AS SELECT 'O-' || i AS order_id, 'CU-' || (i % 50) AS customer_id,
  (DATE '2026-01-01' + to_days(CAST(i % 150 AS INTEGER)))::DATE AS order_date, (DATE '2026-01-01' + to_days(CAST(i % 150 + 2 AS INTEGER)))::DATE AS promised_date,
  CASE i % 3 WHEN 0 THEN 'WH-A' WHEN 1 THEN 'WH-B' ELSE 'WH-C' END AS warehouse_id,
  CASE WHEN i % 5 = 0 THEN 'EXPRESS' ELSE 'STANDARD' END AS service_level
  FROM range(3000) t(i);
CREATE TABLE tms.shipments AS SELECT 'S-' || i AS shipment_id, 'O-' || i AS order_id, CASE i % 2 WHEN 0 THEN 'CAR-X' ELSE 'CAR-Y' END AS carrier_id,
  CASE i % 2 WHEN 0 THEN 'REG-1' ELSE 'REG-2' END AS region_id,
  (DATE '2026-01-01' + to_days(CAST(i % 150 + 1 AS INTEGER)))::DATE AS shipped_date, (DATE '2026-01-01' + to_days(CAST(i % 150 + 1 + i % 4 AS INTEGER)))::DATE AS delivered_date
  FROM range(3000) t(i);
CREATE TABLE hr.staff_roster AS SELECT w.warehouse_id, c.date, 'JOUR' AS shift, 20 AS planned, 18 + (dayofmonth(c.date) % 3) AS present
  FROM wms.warehouses w CROSS JOIN ref.calendar c;
CREATE VIEW bi.v_otd_orders AS SELECT o.order_id, o.order_date, s.delivered_date <= o.promised_date AS on_time
  FROM erp.orders o JOIN tms.shipments s USING (order_id);
CREATE TABLE bi.kpi_otd_monthly AS SELECT strftime(order_date, '%Y-%m') AS month, avg(on_time::INT) AS otd FROM bi.v_otd_orders GROUP BY 1;
COMMENT ON TABLE erp.orders IS 'Commandes clients (une ligne par commande)';
COMMENT ON COLUMN erp.orders.promised_date IS 'Date de livraison promise au client';
COMMENT ON TABLE tms.shipments IS 'Expéditions';
COMMENT ON TABLE bi.kpi_otd_monthly IS 'Tableau de bord officiel';
COMMENT ON VIEW bi.v_otd_orders IS 'Vue de calcul du KPI officiel';
"""


def build(path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path
    con = duckdb.connect(str(path))
    try:
        con.execute(SQL)
    finally:
        con.close()
    return path


if __name__ == "__main__":  # pragma: no cover
    import sys
    print(build(Path(sys.argv[1])))
