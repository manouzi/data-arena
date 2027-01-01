"""Contrôle déterministe du contenu de la mission orvane-otd (Agent 2).

Usage : uv run python sealed/missions/orvane-otd/check_content.py [--db data/<profil>/arena.duckdb] [--truth data/<profil>/truth.json]

1. Charge tous les JSON de content/worlds/orvane, content/missions/orvane-otd et sealed/missions/orvane-otd.
2. Vérifie les références croisées (personnes, documents, déclencheurs, catégories, décisions, indices).
3. Vérifie les front-matter des documents internes.
4. Exécute chaque bloc ```sql du corrigé : sur la base indiquée par --db si elle existe,
   sinon sur une petite base factice construite selon le schéma supposé (debrief.md §3).
   La base factice ne vérifie que la syntaxe et l'existence des colonnes, pas les valeurs.
Code de sortie 0 si tout est correct.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORLD = ROOT / "content/worlds/orvane"
MISSION = ROOT / "content/missions/orvane-otd"
SEALED = ROOT / "sealed/missions/orvane-otd"
errors: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        err(f"JSON invalide : {p.relative_to(ROOT)} : {e}")
        return None


def check_json() -> None:
    world = load(WORLD / "world.json")
    sv = load(WORLD / "system-view.json")
    mission = load(MISSION / "mission.json")
    inbox = load(MISSION / "inbox.json")
    ak = load(SEALED / "answer-key.json")
    hints = load(SEALED / "hints.json")
    svs = load(SEALED / "system-view-sealed.json")
    glossary = load(ROOT / "docs/portal/glossary.json")
    if None in (world, sv, mission, inbox, ak, hints, svs, glossary):
        return
    people = {p["id"] for p in world["people"]}
    docs = {p.stem for p in (WORLD / "documents").glob("*.md")}
    if not 12 <= len(docs) <= 18:
        err(f"{len(docs)} documents (attendu 12 à 18)")
    for d in (WORLD / "documents").glob("*.md"):
        head = d.read_text(encoding="utf-8").split("---")
        if len(head) < 3:
            err(f"front-matter absent : {d.name}")
            continue
        for key in ("title:", "author:", "date:", "kind:"):
            if key not in head[1]:
                err(f"{d.name} : clé {key} absente du front-matter")
        m = re.search(r'date:\s*"?(\d{4}-\d{2}-\d{2})', head[1])
        if m and m.group(1) > "2026-06-03":
            err(f"{d.name} : date postérieure au 3 juin 2026")
    # vue système publique : niveaux 0-1 uniquement, liens valides, pas de lien causal
    ids = {n["id"] for n in sv["nodes"]}
    for n in sv["nodes"]:
        if n["level"] not in (0, 1):
            err(f"system-view : nœud {n['id']} de niveau {n['level']}")
    for e in sv["edges"]:
        if e["from"] not in ids or e["to"] not in ids:
            err(f"system-view : lien invalide {e}")
        if e["kind"] == "causal" or e.get("polarity"):
            err(f"system-view publique : lien causal interdit {e}")
    all_ids = ids | {n["id"] for n in svs["nodes"]}
    for n in svs["nodes"]:
        for d in n["depends_on"]:
            if d not in all_ids:
                err(f"system-view-sealed : dépendance inconnue {d}")
    # mission
    for k in ("id", "world", "title", "sector", "difficulty", "duration_estimate_min", "skills", "technologies",
              "prerequisites", "objectives", "constraints", "briefing_md", "deliverable", "cause_categories",
              "decision_options", "budget_envelope_eur_month", "unlock"):
        if k not in mission:
            err(f"mission.json : champ {k} absent")
    cats = {c["id"] for c in mission["cause_categories"]}
    decs = {d["id"] for d in mission["decision_options"]}
    if decs != {f"D{i}" for i in range(1, 11)}:
        err("mission.json : décisions D1..D10 attendues")
    for p in mission["interlocutors"]:
        if p not in people:
            err(f"mission.json : interlocuteur inconnu {p}")
    # inbox
    mids = {m["id"] for m in inbox["messages"]}
    triggers = {"at", "after_queries", "after_hypotheses", "after_message", "day", "after_document"}
    for item in inbox["messages"] + inbox["questions"]:
        who = item.get("from") or item.get("to")
        if who not in people:
            err(f"inbox : personne inconnue {who}")
        t = item["trigger"]
        if len(t) != 1 or next(iter(t)) not in triggers:
            err(f"inbox : déclencheur invalide {item['id']} {t}")
        if "after_message" in t and t["after_message"] not in mids:
            err(f"inbox : message inconnu {t}")
        if "after_document" in t and t["after_document"] not in docs:
            err(f"inbox : document inconnu {t}")
    if not (10 <= len(inbox["messages"]) <= 16 and 15 <= len(inbox["questions"]) <= 25):
        err("inbox : nombre de messages ou de questions hors bornes")
    # grille
    for c in ak["causes"]["list"]:
        for cat in c["categories"]:
            if cat["id"] not in cats:
                err(f"answer-key : catégorie inconnue {cat['id']}")
    for rh in ak["rejected"]["red_herrings"]:
        for cat in rh["categories"]:
            if cat not in cats:
                err(f"answer-key : catégorie de fausse piste inconnue {cat}")
    for dec, _ in ak["decisions"]["decision_to_cause"].items():
        if dec not in decs:
            err(f"answer-key : décision inconnue {dec}")
    for r in ak["decisions"]["reference_combinations"]:
        cost = sum(ak["decisions"]["budget"]["fallback_static_costs_eur_month"][d] for d in r["decisions"])
        if cost > mission["budget_envelope_eur_month"]:
            err(f"answer-key : combinaison {r['id']} hors budget ({cost})")
        if r.get("demo_budget_eur_month", 0) > mission["budget_envelope_eur_month"]:
            err(f"answer-key : combinaison {r['id']} hors budget simulé")
    # indices
    hids = {h["id"] for h in hints["hints"]}
    if set(hints["recommended_order"]) != hids:
        err("hints : l'ordre recommandé ne couvre pas exactement les indices")
    for h in hints["hints"]:
        for r in h["requires"]:
            if r not in hids:
                err(f"hints : prérequis inconnu {r}")
        if h["tier"] == 3 and not h.get("cause"):
            err(f"hints : indice de niveau 3 sans cause {h['id']}")
    if not 12 <= len(hids) <= 18:
        err("hints : 12 à 18 indices attendus")
    # glossaire
    for g in glossary:
        for k in ("term", "aliases", "definition"):
            if k not in g:
                err(f"glossaire : clé {k} absente pour {g.get('term')}")


SCHEMA_SQL = """
CREATE SCHEMA erp; CREATE SCHEMA wms; CREATE SCHEMA tms; CREATE SCHEMA hr; CREATE SCHEMA ref; CREATE SCHEMA bi;
CREATE TABLE erp.customers(customer_id VARCHAR, name VARCHAR, segment VARCHAR, region_id VARCHAR);
CREATE TABLE erp.products(product_id VARCHAR, name VARCHAR, category VARCHAR);
CREATE TABLE erp.orders(order_id VARCHAR, customer_id VARCHAR, warehouse_id VARCHAR, service_level VARCHAR,
  created_at TIMESTAMP, promised_date DATE, status VARCHAR);
CREATE TABLE erp.order_lines(order_id VARCHAR, line_no INTEGER, product_id VARCHAR, quantity INTEGER);
CREATE TABLE erp.returns(return_id VARCHAR, order_id VARCHAR, created_at TIMESTAMP, reason VARCHAR);
CREATE TABLE wms.pick_waves(wave_id VARCHAR, warehouse_id VARCHAR, shift VARCHAR, released_at TIMESTAMP,
  completed_at TIMESTAMP, n_orders INTEGER);
CREATE TABLE tms.shipments(shipment_id VARCHAR, order_id VARCHAR, carrier_id VARCHAR, region_id VARCHAR,
  handed_over_at TIMESTAMP);
CREATE TABLE tms.tracking_events(event_id VARCHAR, shipment_id VARCHAR, event_type VARCHAR, event_ts TIMESTAMP,
  source_event_id VARCHAR, ingested_at TIMESTAMP);
CREATE TABLE hr.staff_roster(date DATE, warehouse_id VARCHAR, shift VARCHAR, planned_headcount INTEGER,
  present_headcount INTEGER, overtime_hours DOUBLE);
CREATE TABLE ref.calendar(date DATE, utc_offset_min SMALLINT);
CREATE TABLE hr.absences(date DATE, warehouse_id VARCHAR, shift VARCHAR, employee_id VARCHAR);
CREATE TABLE bi.kpi_otd_monthly(month VARCHAR, otd_pct DOUBLE);
"""

FAKE_DATA_SQL = """
INSERT INTO erp.customers SELECT 'C'||i, 'Client '||i, CASE i%3 WHEN 0 THEN 'B2B-KEY' WHEN 1 THEN 'B2B' ELSE 'B2C' END,
  'REG-PLN' FROM (SELECT CAST(range AS INTEGER) AS i FROM range(30)) t;
INSERT INTO erp.products VALUES ('P1','Bouilloire','Petit électroménager'), ('P2','Vis','Bricolage');
INSERT INTO erp.orders SELECT 'O'||i, 'C'||(i%30), ['WH-NOR','WH-SUD','WH-EST','WH-OUE'][1+i%4],
  CASE WHEN i%5=0 AND i>2000 THEN 'EXPRESS' ELSE 'STANDARD' END,
  TIMESTAMP '2025-01-01 08:00:00' + INTERVAL (i*4) HOUR + INTERVAL (i%9) HOUR,
  CAST(TIMESTAMP '2025-01-01 08:00:00' + INTERVAL (i*4) HOUR AS DATE) + 2,
  CASE WHEN i%97=0 THEN 'CANCELLED' ELSE 'DELIVERED' END FROM (SELECT CAST(range AS INTEGER) AS i FROM range(3000)) t;
INSERT INTO erp.order_lines SELECT 'O'||i, 1, CASE WHEN i%7=0 THEN 'P1' ELSE 'P2' END, 1 FROM (SELECT CAST(range AS INTEGER) AS i FROM range(3000)) t;
INSERT INTO erp.returns SELECT 'R'||i, 'O'||i, TIMESTAMP '2026-03-01', 'défaut' FROM (SELECT CAST(range AS INTEGER) AS i FROM range(0,3000,50)) t;
INSERT INTO tms.shipments SELECT 'S'||i, 'O'||i, ['CAR-CELER','CAR-BRUME','CAR-AXE','CAR-COURLIS'][1+i%4],
  ['REG-PLN','REG-LIT','REG-VAL','REG-HTR','REG-BAS'][1+i%5],
  TIMESTAMP '2025-01-01 19:00:00' + INTERVAL (i*4) HOUR FROM (SELECT CAST(range AS INTEGER) AS i FROM range(3000)) t;
INSERT INTO tms.tracking_events SELECT 'E'||i, 'S'||i, 'DELIVERED',
  TIMESTAMP '2025-01-02 11:00:00' + INTERVAL (i*4) HOUR + INTERVAL (i%40) HOUR, 'SRC'||i,
  TIMESTAMP '2025-01-02 12:00:00' + INTERVAL (i*4) HOUR FROM (SELECT CAST(range AS INTEGER) AS i FROM range(2990)) t;
INSERT INTO tms.tracking_events SELECT 'D'||i, 'S'||i, 'DELIVERED',
  TIMESTAMP '2025-01-05 11:00:00' + INTERVAL (i*4) HOUR, 'SRC'||i, TIMESTAMP '2025-01-05 12:00:00' + INTERVAL (i*4) HOUR
  FROM (SELECT CAST(range AS INTEGER) AS i FROM range(2503, 2990, 4)) t;
INSERT INTO tms.tracking_events SELECT 'F'||i, 'S'||i, 'DELIVERY_FAILED',
  TIMESTAMP '2025-01-02 09:00:00' + INTERVAL (i*4) HOUR, 'SRCF'||i, TIMESTAMP '2025-01-02 09:30:00' + INTERVAL (i*4) HOUR
  FROM (SELECT CAST(range AS INTEGER) AS i FROM range(0, 3000, 11)) t;
INSERT INTO wms.pick_waves SELECT 'W'||i, ['WH-NOR','WH-SUD'][1+i%2], CASE WHEN i%2=0 THEN 'SOIR' ELSE 'MATIN' END,
  TIMESTAMP '2025-01-01 14:00:00' + INTERVAL (i) DAY, TIMESTAMP '2025-01-01 18:30:00' + INTERVAL (i) DAY
  + INTERVAL (i%90) MINUTE, 20 FROM (SELECT CAST(range AS INTEGER) AS i FROM range(500)) t;
INSERT INTO ref.calendar SELECT DATE '2024-12-01' + i, 60 FROM (SELECT CAST(range AS INTEGER) AS i FROM range(700)) t;
INSERT INTO hr.staff_roster SELECT DATE '2025-01-01' + i, 'WH-NOR', s, 40, 37, 12.5 FROM (SELECT CAST(range AS INTEGER) AS i FROM range(500)) t,
  (VALUES ('MATIN'), ('SOIR')) v(s);
INSERT INTO hr.absences SELECT DATE '2025-01-01' + i, 'WH-NOR', 'SOIR', 'EMP'||i FROM (SELECT CAST(range AS INTEGER) AS i FROM range(500)) t;
INSERT INTO bi.kpi_otd_monthly VALUES ('2026-05', 80.0);
"""


def check_sql(db_path: str | None) -> None:
    try:
        import duckdb
    except ImportError:
        err("duckdb indisponible : lancer avec uv run")
        return
    text = (SEALED / "debrief.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```sql\n(.*?)```", text, flags=re.S)
    if not blocks:
        err("debrief : aucun bloc SQL")
    if db_path and Path(db_path).exists():
        con = duckdb.connect(db_path, read_only=True)
        origin = db_path
    else:
        con = duckdb.connect()
        con.execute(SCHEMA_SQL)
        con.execute(FAKE_DATA_SQL)
        origin = "base factice"
    for i, sql in enumerate(blocks, 1):
        try:
            rows = con.execute(sql).fetchall()
            if not rows:
                err(f"debrief : requête SQL n° {i} sans résultat ({origin})")
        except Exception as e:  # noqa: BLE001
            err(f"debrief : requête SQL n° {i} en erreur ({origin}) : {e}")
    print(f"{len(blocks)} requêtes du corrigé exécutées sur : {origin}")


def check_markers(truth_path: str | None) -> None:
    """Chaque marqueur {{truth.<chemin>[|filtre]}} doit se résoudre dans truth.json (si fourni) en un nombre."""
    text = (SEALED / "debrief.md").read_text(encoding="utf-8")
    text += (SEALED / "answer-key.json").read_text(encoding="utf-8")
    truth = None
    if truth_path and Path(truth_path).exists():
        truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))
    n = 0
    for m in re.findall(r"\{\{(.*?)\}\}", text):
        if "<" in m:  # exemple de syntaxe dans la documentation de la convention
            continue
        path, _, filt = m.partition("|")
        if not path.startswith("truth.") or filt not in ("", "abs", "pct"):
            err(f"marqueur mal formé : {{{{{m}}}}}")
            continue
        if truth is None:
            continue
        node = truth
        parts = path[len("truth."):].split(".")
        i = 0
        while i < len(parts):
            key = parts[i]
            if isinstance(node, list):
                node = next((x for x in node if x.get("id") == key), None)
            elif isinstance(node, dict):
                # les clés de mois (AAAA-MM) et de coalitions contiennent des points ou des tirets
                if key not in node and i + 1 < len(parts) and f"{key}.{parts[i + 1]}" in node:
                    key = f"{key}.{parts[i + 1]}"
                    i += 1
                node = node.get(key)
            else:
                node = None
            if node is None:
                break
            i += 1
        if not isinstance(node, (int, float)):
            err(f"marqueur non résolu dans truth.json : {{{{{m}}}}}")
        n += 1
    if truth is not None:
        print(f"{n} marqueurs résolus dans {truth_path}")


def check_no_secret_in_public() -> None:
    """Les identifiants de causes et certains termes scellés ne doivent pas apparaître dans le contenu public."""
    banned = ["cutoff_capacity", "express_mix", "carrier_switch_htr", "tracking_duplicates", "truth.json",
              "sealed/"]
    public = list(WORLD.rglob("*")) + list(MISSION.rglob("*")) + list((ROOT / "docs/portal/src").rglob("*.html"))
    for p in public:
        if p.is_file():
            t = p.read_text(encoding="utf-8")
            portal = "docs/portal" in str(p)
            for b in banned:
                if portal and b in ("sealed/", "truth.json"):
                    continue  # le portail d'architecture peut nommer ces chemins, pas leur contenu
                if b in t:
                    err(f"contenu public {p.relative_to(ROOT)} : terme scellé « {b} »")


def check_portal() -> None:
    glossary = json.loads((ROOT / "docs/portal/glossary.json").read_text(encoding="utf-8"))
    terms = {g["term"] for g in glossary}
    for page in (ROOT / "docs/portal/src").rglob("*.html"):
        t = page.read_text(encoding="utf-8")
        m = re.match(r"<!--meta (\{.*?\}) -->", t)
        if not m:
            err(f"portail {page.name} : méta absente")
            continue
        meta = json.loads(m.group(1))
        if meta.get("owner") != "agent2":
            continue
        for k in ("title", "space", "order", "summary", "owner", "updated", "tags", "levels"):
            if k not in meta:
                err(f"portail {page.name} : clé méta {k} absente")
        for lvl in ("directeur", "apprenant", "architecte"):
            if f'data-level="{lvl}"' not in t:
                err(f"portail {page.name} : niveau {lvl} absent")
        for term in re.findall(r'data-term="([^"]+)"', t):
            if term not in terms:
                err(f"portail {page.name} : terme {term} absent du glossaire")
        if t.count("<section") != t.count("</section>"):
            err(f"portail {page.name} : sections mal fermées")


if __name__ == "__main__":
    db = None
    if "--db" in sys.argv:
        db = sys.argv[sys.argv.index("--db") + 1]
    check_json()
    truth = None
    if "--truth" in sys.argv:
        truth = sys.argv[sys.argv.index("--truth") + 1]
    check_markers(truth)
    check_no_secret_in_public()
    check_portal()
    check_sql(db)
    if errors:
        print("ÉCHEC :")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print("Contenu orvane-otd : OK")
