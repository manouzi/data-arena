"""Écriture des données vues par le joueur (DuckDB) : systèmes sources erp, wms, tms, hr, ref, bi.

Principes :
- écriture en colonnes depuis des tableaux numpy (``con.register`` d'un dictionnaire de tableaux), jamais
  ligne à ligne ; les libellés sont reconstitués en SQL à partir de codes entiers ;
- chaque système a ses conventions : l'ERP et le WMS horodatent en **heure locale** de l'Esterre, le TMS
  en **UTC** ; le WMS désigne les sites et les articles par ses propres codes ;
- les données sont **censurées** à la fin de l'horizon (ce qui n'a pas encore eu lieu n'existe pas) ;
- défauts réalistes et modérés, tous comptés dans ``anomalies`` de la vérité.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from . import kpi
from .engine import R_REASON, S_D2, S_D3, S_HUB, S_OFD

EVENT_TYPES = ["CREATED", "RELEASED", "PICKED", "PACKED", "HANDED_OVER", "IN_TRANSIT", "OUT_FOR_DELIVERY",
               "DELIVERY_FAILED", "DELIVERED", "RETURN_INITIATED", "RETURNED"]
EV = {e: i for i, e in enumerate(EVENT_TYPES)}

COMMENTS: dict[str, tuple[str, dict[str, str]]] = {
    "ref.calendar": ("Calendrier de référence de l'Esterre (un jour par ligne).", {
        "date": "Date civile locale.",
        "day_of_week": "Jour de la semaine (1 = lundi … 7 = dimanche).",
        "day_name": "Nom du jour en français.",
        "is_working_day": "Jour ouvré (lundi–vendredi hors fériés) : base du calcul des dates promises.",
        "is_delivery_day": "Jour de tournée de livraison (lundi–samedi hors fériés). Aucune livraison le dimanche.",
        "is_holiday": "Jour férié de l'Esterre.",
        "holiday_name": "Nom du jour férié (NULL sinon).",
        "iso_week": "Semaine ISO (AAAA-Wss).",
        "month": "Mois au format AAAA-MM.",
        "utc_offset_min": "Décalage heure locale − UTC en minutes (60 en hiver, 120 en été). Sert à convertir les horodatages UTC du TMS.",
    }),
    "ref.regions": ("Régions de livraison.", {
        "region_id": "Code de région (REG-…).", "name": "Nom de la région.", "terrain": "Type de relief (influe sur les délais de transport)."}),
    "ref.cities": ("Villes desservies.", {
        "city_id": "Code ville.", "name": "Nom de la ville.", "region_id": "Région de rattachement (ref.regions)."}),
    "erp.customers": ("Clients (ERP). Les particuliers sont pseudonymisés.", {
        "customer_id": "Identifiant client ERP.", "name": "Raison sociale, ou pseudonyme pour les particuliers.",
        "segment": "Segment commercial : B2B-KEY (grands comptes), B2B (professionnels), B2C (particuliers).",
        "city_id": "Ville de livraison habituelle (ref.cities).", "region_id": "Région de la ville de livraison.",
        "home_warehouse_id": "Entrepôt d'affectation contractuel (grands comptes et professionnels) ; NULL pour les particuliers (entrepôt choisi selon la région).",
        "created_at": "Date de création de la fiche client (heure locale)."}),
    "erp.products": ("Catalogue articles (ERP).", {
        "product_id": "Identifiant article ERP (PRD-xxxxx). Le WMS utilise un autre code (wms.inventory_daily.article_code).",
        "name": "Désignation.", "category": "Catégorie (libellé).", "category_code": "Code de catégorie.",
        "weight_kg": "Poids unitaire en kg.", "unit_price_eur": "Prix unitaire de référence (€ HT)."}),
    "erp.orders": ("Commandes clients (ERP). Une ligne par commande ; statut à la date d'extraction.", {
        "order_id": "Numéro de commande (clé commune ERP/TMS).", "customer_id": "Client (erp.customers).",
        "warehouse_id": "Entrepôt expéditeur.", "service_level": "Niveau de service promis : STANDARD ou EXPRESS.",
        "channel": "Canal de prise de commande. Quelques valeurs héritées en minuscules et quelques NULL (reprise d'un ancien front).",
        "ship_to_city_id": "Ville de livraison (ref.cities).", "created_at": "Horodatage de création, **heure locale** de l'Esterre.",
        "promised_date": "Date de livraison promise au client, calculée à la création selon l'heure limite et le délai du niveau de service.",
        "status": "Statut à l'extraction : CREATED, RELEASED, PICKED, SHIPPED, DELIVERED, RETURNED_TO_SENDER, CANCELLED.",
        "cancelled_at": "Horodatage d'annulation (heure locale), NULL sinon.",
        "order_value_eur": "Valeur marchandise de la commande (€ HT).", "n_lines": "Nombre de lignes de commande.",
        "ingested_at": "Horodatage de chargement dans l'entrepôt de données (heure locale)."}),
    "erp.order_lines": ("Lignes de commande (ERP).", {
        "order_id": "Commande (erp.orders).", "line_no": "Numéro de ligne.", "product_id": "Article (erp.products).",
        "quantity": "Quantité commandée.", "unit_price_eur": "Prix unitaire facturé (€ HT)."}),
    "erp.returns": ("Retours clients enregistrés (ERP).", {
        "return_id": "Identifiant du retour.", "order_id": "Commande d'origine.", "product_id": "Article principal retourné.",
        "created_at": "Date de la demande de retour (heure locale).", "received_at": "Réception du retour à l'entrepôt (NULL si en cours).",
        "reason": "Motif déclaré par le client."}),
    "wms.warehouses": ("Sites logistiques (WMS). Le WMS a ses propres codes de site.", {
        "warehouse_id": "Code entrepôt commun (WH-…), utilisé par l'ERP et le TMS.", "site_code": "Code de site interne au WMS.",
        "tms_code": "Code du site dans le TMS (lieux des événements de suivi).", "name": "Nom du site.", "city_id": "Ville du site.",
        "site_manager": "Responsable de site actuel.", "site_manager_since": "Date de prise de fonction du responsable actuel."}),
    "wms.shifts": ("Équipes de préparation par site.", {
        "warehouse_id": "Entrepôt.", "shift": "Équipe : MATIN ou SOIR.", "start_hour": "Heure de début (locale).",
        "end_hour": "Heure de fin (locale). Des heures supplémentaires peuvent prolonger l'équipe du soir.",
        "team_lead": "Chef d'équipe.", "nominal_headcount": "Effectif nominal de l'équipe (hors intérim)."}),
    "wms.inventory_daily": ("Photographie quotidienne des stocks (WMS), en fin de journée.", {
        "snapshot_date": "Date de la photographie.", "site_code": "Code de site WMS (voir wms.warehouses).",
        "article_code": "Code article WMS (A + numéro ; correspond à PRD-numéro dans l'ERP).",
        "on_hand_qty": "Stock physique disponible.", "backorder_qty": "Quantité commandée non servie faute de stock (reliquat).",
        "received_qty": "Quantité reçue des fournisseurs ce jour.", "demand_qty": "Quantité commandée par les clients ce jour."}),
    "wms.pick_waves": ("Vagues de préparation (WMS) : une vague par entrepôt et par heure d'activité.", {
        "wave_id": "Identifiant de vague.", "warehouse_id": "Entrepôt.", "shift": "Équipe (MATIN, SOIR ; les heures après 22 h sont des heures supplémentaires du SOIR).",
        "released_at": "Lancement de la vague (heure locale).", "completed_at": "Fin de préparation de la dernière commande de la vague (heure locale).",
        "n_orders": "Commandes préparées dans la vague.", "n_lines": "Lignes préparées.", "pickers_present": "Préparateurs présents dans l'équipe ce jour."}),
    "tms.carriers": ("Transporteurs (TMS).", {"carrier_id": "Code transporteur.", "name": "Nom.", "kind": "Positionnement."}),
    "tms.carrier_contracts": ("Contrats transporteurs par région (TMS).", {
        "contract_id": "Identifiant de contrat.", "carrier_id": "Transporteur.", "region_id": "Région couverte.",
        "valid_from": "Début de validité.", "valid_to": "Fin de validité (NULL = en cours).",
        "rate_eur": "Tarif de base par colis (€).", "per_kg_eur": "Supplément par kg (€).",
        "sla_mean_days": "Engagement contractuel de délai moyen (jours).",
        "sla_measure": "Définition contractuelle de la mesure du délai."}),
    "tms.shipments": ("Expéditions (TMS). En général une par commande ; rares scissions en deux colis.", {
        "shipment_id": "Identifiant d'expédition.", "order_id": "Commande ERP.", "carrier_id": "Transporteur.",
        "warehouse_id": "Entrepôt expéditeur.", "region_id": "Région de destination.", "dest_city_id": "Ville de destination.",
        "handed_over_at": "Remise au transporteur, **UTC**.", "weight_kg": "Poids déclaré (quelques NULL : pesée manquante).",
        "cost_eur": "Coût transporteur facturé (€).", "n_attempts": "Tentatives de livraison à l'extraction.",
        "status": "Statut : IN_TRANSIT, DELIVERED, RETURNED_TO_SENDER, CREATED (pas encore remis)."}),
    "tms.tracking_events": ("Événements de suivi des expéditions, reçus des WMS et des connecteurs transporteurs.", {
        "event_id": "Identifiant technique de l'événement dans le TMS.", "shipment_id": "Expédition (tms.shipments).",
        "event_type": "Type : CREATED, RELEASED, PICKED, PACKED, HANDED_OVER, IN_TRANSIT, OUT_FOR_DELIVERY, DELIVERY_FAILED, DELIVERED, RETURN_INITIATED, RETURNED.",
        "event_ts": "Horodatage de l'événement tel que transmis par la source, **UTC**.",
        "source_system": "Système émetteur (WMS ou connecteur transporteur).",
        "source_event_id": "Identifiant de l'événement chez l'émetteur.",
        "ingested_at": "Horodatage de réception dans le TMS, UTC.", "location_code": "Lieu (code site TMS, ville) ; parfois NULL côté transporteur."}),
    "hr.staff_roster": ("Effectifs de préparation par entrepôt, jour et équipe (RH).", {
        "date": "Jour.", "warehouse_id": "Entrepôt.", "shift": "Équipe : MATIN ou SOIR.",
        "planned_headcount": "Effectif planifié (titulaires + intérimaires).", "temp_headcount": "Dont intérimaires planifiés.",
        "present_headcount": "Effectif effectivement présent.", "overtime_hours": "Heures supplémentaires réalisées (équipe du soir, après 22 h)."}),
    "hr.absences": ("Absences des salariés titulaires (RH). Les intérimaires relèvent de l'agence.", {
        "absence_id": "Identifiant.", "date": "Jour d'absence.", "warehouse_id": "Entrepôt.", "shift": "Équipe.",
        "employee_id": "Matricule.", "reason": "Motif déclaré."}),
    "bi.kpi_otd_monthly": ("Tableau de bord officiel de la direction : taux de livraison à temps mensuel, calculé par bi.v_otd_orders.", {
        "month": "Mois (AAAA-MM).", "orders_delivered": "Commandes livrées comptées ce mois.",
        "orders_on_time": "Dont livrées au plus tard à la date promise.", "otd_pct": "Taux de livraison à temps (%, 0–100).",
        "refreshed_at": "Date de dernier rafraîchissement du tableau."}),
}

VIEW_COMMENT = ("Vue officielle du calcul de l'OTD (dictionnaire des KPI : « taux de commandes livrées à la date promise »). "
                "Une ligne par commande livrée.")
VIEW_COLUMNS = {
    "order_id": "Identifiant de la commande (erp.orders).",
    "warehouse_id": "Entrepôt expéditeur.",
    "service_level": "Niveau de service commandé.",
    "promised_date": "Date de livraison promise au client (locale).",
    "delivered_date": "Date du dernier événement DELIVERED reçu pour la commande (date de l'horodatage UTC).",
    "kpi_month": "Mois de rattachement du KPI officiel (mois de livraison, AAAA-MM).",
    "on_time": "Vrai si la livraison est datée au plus tard de la date promise.",
}

OFFICIAL_VIEW = """
CREATE VIEW bi.v_otd_orders AS
WITH delivered AS (
    SELECT s.order_id, MAX(e.event_ts) AS delivered_ts
    FROM tms.tracking_events e
    JOIN tms.shipments s USING (shipment_id)
    WHERE e.event_type = 'DELIVERED'
    GROUP BY s.order_id
)
SELECT o.order_id,
       o.warehouse_id,
       o.service_level,
       o.promised_date,
       CAST(d.delivered_ts AS DATE)                              AS delivered_date,
       strftime(CAST(d.delivered_ts AS DATE), '%Y-%m')           AS kpi_month,
       CAST(d.delivered_ts AS DATE) <= o.promised_date           AS on_time
FROM erp.orders o
JOIN delivered d USING (order_id)
WHERE o.status <> 'CANCELLED'
"""


def _ts(cal, minutes: np.ndarray, utc: bool = False) -> np.ndarray:
    m = minutes.astype(np.int64)
    if utc:
        day = np.clip(m // 1440, 0, cal.n_days - 1)
        m = m - cal.utc_offset_min[day]
    return np.datetime64(str(cal.start), "m") + m.astype("timedelta64[m]")


def _lst(values: list[str]) -> str:
    return "[" + ", ".join("'" + v.replace("'", "''") + "'" for v in values) + "]"


KEY_NAMES_A = ["Groupe", "Maison", "Réseau", "Coopérative", "Enseignes", "Comptoirs", "Magasins", "Distribution"]
KEY_NAMES_B = ["Valmont", "Arcadie", "Ferrandel", "Lysère", "Cordial", "Haut-Val", "Brévine", "Sémaphore", "Orlane", "Pervenche",
               "Calisson", "Grand-Pré", "Marelle", "Astrée", "Bellerive", "Corolle", "Opaline", "Vireo", "Saline", "Talisman"]


def write(res, path: str | Path) -> dict:
    import duckdb

    t0 = time.perf_counter()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = path.with_suffix(".tmp.duckdb")
    for p in (tmp_db, Path(str(tmp_db) + ".wal")):
        if p.exists():
            p.unlink()
    cal, O, S, L, W, world = res.cal, res.orders, res.shipments, res.lines, res.params["world"], res.world
    n_days = res.n_days
    cut = n_days * 1440
    con = duckdb.connect(str(tmp_db))
    con.execute("SET threads TO 4")
    con.execute("SET memory_limit = '2GB'")
    con.execute(f"SET temp_directory = '{str(tmp_db) + '.spill'}'")
    for s in ("erp", "wms", "tms", "hr", "ref", "bi"):
        con.execute(f"CREATE SCHEMA {s}")
    counts: dict = {}
    anomalies: list = []

    def load(name: str, cols: dict, select: str, chunk: int = 1_000_000, append: bool = False):
        # écriture par blocs de lignes : la mémoire reste bornée quel que soit le profil
        n = len(next(iter(cols.values())))
        for a in range(0, max(n, 1), chunk):
            part = {k: np.asarray(v)[a:a + chunk] for k, v in cols.items()}
            part = {k: (v.astype("datetime64[s]") if v.dtype.kind == "M" else v) for k, v in part.items()}
            con.register("_src", part)
            if a == 0 and not append:
                con.execute(f"CREATE TABLE {name} AS SELECT {select} FROM _src")
            else:
                con.execute(f"INSERT INTO {name} SELECT {select} FROM _src")
            con.unregister("_src")
        counts[name] = con.execute(f"SELECT count(*) FROM {name}").fetchall()[0][0]

    wh_codes = [w["code"] for w in world.warehouses]
    reg_codes = [r["code"] for r in world.regions]
    car_codes = [c["code"] for c in world.carriers]
    seg_codes = [s["code"] for s in world.segments]
    sl_codes = [s["code"] for s in world.service_levels]
    city_codes = [c["code"] for c in world.cities]

    # ------------------------------------------------------------------ ref
    nd = n_days
    dd = cal.dates[:nd]
    iso = [f"{d.isocalendar()[0]}-W{d.isocalendar()[1]:02d}" for d in dd.astype(object)]
    hol = np.array([h or "" for h in cal.holiday_name[:nd]], dtype=object)
    load("ref.calendar", {"d": dd, "dow": cal.dow[:nd].astype(np.int64) + 1, "w": cal.is_working[:nd], "dl": cal.is_delivery[:nd],
                          "h": cal.is_holiday[:nd], "hn": hol, "iso": np.array(iso, dtype=object), "off": cal.utc_offset_min[:nd]},
         "CAST(d AS DATE) AS date, CAST(dow AS TINYINT) AS day_of_week, "
         "['lundi','mardi','mercredi','jeudi','vendredi','samedi','dimanche'][dow] AS day_name, "
         "w AS is_working_day, dl AS is_delivery_day, h AS is_holiday, NULLIF(hn, '') AS holiday_name, iso AS iso_week, "
         "strftime(CAST(d AS DATE), '%Y-%m') AS month, CAST(off AS SMALLINT) AS utc_offset_min")
    load("ref.regions", {"c": np.array(reg_codes, dtype=object), "n": np.array([r["name"] for r in world.regions], dtype=object),
                         "t": np.array([r["terrain"] for r in world.regions], dtype=object)},
         "c AS region_id, n AS name, t AS terrain")
    load("ref.cities", {"c": np.array(city_codes, dtype=object), "n": np.array([c["name"] for c in world.cities], dtype=object),
                        "r": np.array([c["region"] for c in world.cities], dtype=object)},
         "c AS city_id, n AS name, r AS region_id")
    # ------------------------------------------------------------------ erp.customers
    ids, segs, cities, whs = [], [], [], []
    for si, sc in enumerate(seg_codes):
        c = world.customers[sc]
        ids.append(c["id"])
        segs.append(np.full(len(c["id"]), si))
        cities.append(c["city"])
        whs.append(c["wh"] if sc != "B2C" else np.full(len(c["id"]), -1))
    cid = np.concatenate(ids)
    cseg = np.concatenate(segs)
    ccity = np.concatenate(cities).astype(np.int64)
    cwh = np.concatenate(whs).astype(np.int64)
    key_n = len(world.customers["B2B-KEY"]["id"])
    created_days = -np.concatenate([world.customers[s]["created_days"] for s in seg_codes])
    load("erp.customers", {"id": cid, "seg": cseg, "city": ccity, "wh": cwh, "cd": created_days},
         f"printf('CLI-%06d', id) AS customer_id, "
         f"CASE WHEN seg = 0 THEN {_lst(KEY_NAMES_A)}[1 + id % {len(KEY_NAMES_A)}] || ' ' || {_lst(KEY_NAMES_B)}[1 + (id * 7) % {len(KEY_NAMES_B)}] "
         f"     WHEN seg = 1 THEN 'Établissements ' || {_lst(KEY_NAMES_B)}[1 + (id * 3) % {len(KEY_NAMES_B)}] || ' ' || CAST(id AS VARCHAR) "
         f"     ELSE 'PARTICULIER-' || printf('%06d', id) END AS name, "
         f"{_lst(seg_codes)}[seg + 1] AS segment, {_lst(city_codes)}[city + 1] AS city_id, "
         f"{_lst([c['region'] for c in world.cities])}[city + 1] AS region_id, "
         f"CASE WHEN wh >= 0 THEN {_lst(wh_codes)}[wh + 1] END AS home_warehouse_id, "
         f"TIMESTAMP '{cal.start}' + to_days(CAST(cd AS INTEGER)) AS created_at")
    # ------------------------------------------------------------------ erp.products
    cat_names = [c["name"] for c in world.categories]
    cat_codes = [c["code"] for c in world.categories]
    npd = len(world.prod_cat)
    load("erp.products", {"i": np.arange(npd), "c": world.prod_cat.astype(np.int64), "w": world.prod_weight, "p": world.prod_price},
         f"printf('PRD-%05d', i) AS product_id, {_lst(cat_names)}[c + 1] || ' – réf. ' || CAST(1000 + i AS VARCHAR) AS name, "
         f"{_lst(cat_names)}[c + 1] AS category, {_lst(cat_codes)}[c + 1] AS category_code, w AS weight_kg, p AS unit_price_eur")
    # ------------------------------------------------------------------ état des commandes à l'extraction
    meas = kpi.order_measures(res)
    no = len(O["day"])
    cancelled = O["cancel"]
    hand_main = S["handover"][:no]
    rts_vis = np.zeros(no, dtype=bool)
    att_days = [S["att1"], cal.add_delivery_days(S["att1"], 1), cal.add_delivery_days(cal.add_delivery_days(S["att1"], 1), 1)]
    rts_day = np.where(S["rts"], att_days[2] + 4, 10**9)   # retour à l'expéditeur quelques jours après la 3e tentative
    np.logical_or.at(rts_vis, S["order"], S["rts"] & (rts_day * 1440 < cut))
    status = np.full(no, 0, dtype=np.int64)  # CREATED
    status[O["release"] < cut] = 1
    status[(O["picked"] >= 0) & (O["picked"] < cut)] = 2
    status[(hand_main >= 0) & (hand_main < cut)] = 3
    status[meas["first_all"] >= 0] = 4
    status[rts_vis] = 5
    status[cancelled] = 6
    st_names = ["CREATED", "RELEASED", "PICKED", "SHIPPED", "DELIVERED", "RETURNED_TO_SENDER", "CANCELLED"]
    # défauts : canal hérité en minuscules / NULL
    UD = _defects(res)
    chan_opts = []
    for sc in seg_codes:
        chan_opts.append(list(W.get("channels", {}).get(sc, {"AUTRE": 1}).keys()))
    flat_chan = [c for opts in chan_opts for c in opts]
    chan_idx = np.zeros(no, dtype=np.int64)
    off = 0
    for si, opts in enumerate(chan_opts):
        m = O["seg"] == si
        chan_idx[m] = O["chan"][m] - 10 * si + off
        off += len(opts)
    chan_null = UD[:, 0] < 0.004
    chan_lower = (UD[:, 1] < 0.03) & ~chan_null
    created = _ts(cal, O["created"])
    ingest = _ts(cal, np.minimum(O["created"] + 30 + (UD[:, 2] * 600).astype(np.int64), cut - 1))
    prom = cal.dates[np.clip(O["promise"], 0, cal.n_days - 1)]
    canc_ts = np.where(cancelled, O["cancel_min"], -1)
    load("erp.orders", {"i": np.arange(no), "c": O["cust"], "w": O["wh"].astype(np.int64), "sl": O["sl"].astype(np.int64),
                        "ch": chan_idx, "chn": chan_null, "chl": chan_lower, "city": O["city"].astype(np.int64),
                        "cr": created, "pr": prom, "st": status, "cx": _ts(cal, np.maximum(canc_ts, 0)), "hasc": canc_ts >= 0,
                        "v": np.round(O["value"], 2), "nl": O["n_lines"], "ing": ingest},
         f"printf('CMD-%08d', i + 1) AS order_id, printf('CLI-%06d', c) AS customer_id, {_lst(wh_codes)}[w + 1] AS warehouse_id, "
         f"{_lst(sl_codes)}[sl + 1] AS service_level, "
         f"CASE WHEN chn THEN NULL WHEN chl THEN lower({_lst(flat_chan)}[ch + 1]) ELSE {_lst(flat_chan)}[ch + 1] END AS channel, "
         f"{_lst(city_codes)}[city + 1] AS ship_to_city_id, CAST(cr AS TIMESTAMP) AS created_at, CAST(pr AS DATE) AS promised_date, "
         f"{_lst(st_names)}[st + 1] AS status, CASE WHEN hasc THEN CAST(cx AS TIMESTAMP) END AS cancelled_at, "
         f"v AS order_value_eur, CAST(nl AS SMALLINT) AS n_lines, CAST(ing AS TIMESTAMP) AS ingested_at")
    anomalies.append({"id": "channel_nulls", "table": "erp.orders", "description": "Canal de commande manquant (NULL).", "count": int(chan_null.sum())})
    anomalies.append({"id": "channel_lowercase", "table": "erp.orders", "description": "Codes de canal hérités en minuscules (web, mobile…) à côté des codes en majuscules.", "count": int(chan_lower.sum())})
    anomalies.append({"id": "cancelled_orders", "table": "erp.orders", "description": "Commandes annulées (à exclure des KPI de livraison).", "count": int(cancelled.sum())})
    # ------------------------------------------------------------------ erp.order_lines
    load("erp.order_lines", {"o": L["order"], "n": L["line_no"], "p": L["prod"], "q": L["qty"], "u": L["price"]},
         "printf('CMD-%08d', o + 1) AS order_id, CAST(n AS SMALLINT) AS line_no, printf('PRD-%05d', p) AS product_id, "
         "CAST(q AS INTEGER) AS quantity, u AS unit_price_eur")
    # ------------------------------------------------------------------ erp.returns
    R = res.returns
    rm = R["mask"] & (R["req"] < cut)
    ri = np.flatnonzero(rm)
    first_line = np.cumsum(O["n_lines"]) - O["n_lines"]
    reasons = W.get("return_reasons", ["AUTRE"])
    load("erp.returns", {"k": np.arange(len(ri)), "o": ri, "p": L["prod"][first_line[ri]], "rq": _ts(cal, R["req"][ri]),
                         "rc": _ts(cal, np.minimum(R["recv"][ri], cut)), "has": R["recv"][ri] < cut, "r": R["reason"][ri]},
         f"printf('RET-%07d', k + 1) AS return_id, printf('CMD-%08d', o + 1) AS order_id, printf('PRD-%05d', p) AS product_id, "
         f"CAST(rq AS TIMESTAMP) AS created_at, CASE WHEN has THEN CAST(rc AS TIMESTAMP) END AS received_at, {_lst(reasons)}[r + 1] AS reason")
    # ------------------------------------------------------------------ wms
    mgr = {m["warehouse"]: m for m in W.get("manager_changes", [])}
    wrows = {"w": [], "s": [], "t": [], "n": [], "c": [], "m": [], "ms": []}
    for w in world.warehouses:
        wrows["w"].append(w["code"]); wrows["s"].append(w["site_code"]); wrows["t"].append(w.get("tms_code", w["code"]))
        wrows["n"].append(w["name"]); wrows["c"].append(w["city"])
        mc = mgr.get(w["code"])
        show = mc is not None and cal.day_of(mc["date"]) < n_days
        wrows["m"].append(mc["name"] if show else w.get("site_manager", "—"))
        wrows["ms"].append(mc["date"] if show else w.get("site_manager_since", "2019-09-01"))
    load("wms.warehouses", {k: np.array(v, dtype=object) for k, v in wrows.items()},
         "w AS warehouse_id, s AS site_code, t AS tms_code, n AS name, c AS city_id, m AS site_manager, CAST(ms AS DATE) AS site_manager_since")
    srows = {"w": [], "s": [], "a": [], "b": [], "l": [], "h": []}
    for w in world.warehouses:
        for s in w["shifts"]:
            srows["w"].append(w["code"]); srows["s"].append(s["code"]); srows["a"].append(int(s["start"]))
            srows["b"].append(int(s["end"])); srows["l"].append(s.get("lead", "")); srows["h"].append(int(s["headcount"]))
    load("wms.shifts", {k: (np.array(v, dtype=object) if isinstance(v[0], str) else np.array(v)) for k, v in srows.items()},
         "w AS warehouse_id, s AS shift, CAST(a AS TINYINT) AS start_hour, CAST(b AS TINYINT) AS end_hour, l AS team_lead, "
         "CAST(h AS SMALLINT) AS nominal_headcount")
    inv = res.inventory
    if "onhand" in inv:
        n_p = inv["n_p"]
        nw = len(world.warehouses)
        D_, WP = np.meshgrid(np.arange(nd), np.arange(nw * n_p), indexing="ij")
        site = [w["site_code"] for w in world.warehouses]
        load("wms.inventory_daily", {"d": cal.dates[D_.ravel()], "w": (WP.ravel() // n_p), "p": (WP.ravel() % n_p),
                                     "oh": np.round(inv["onhand"][:nd].ravel()), "bo": np.round(inv["backorder"][:nd].ravel()),
                                     "rc": np.round(inv["receipts"][:nd].ravel()), "dm": inv["demand"][:nd].ravel()},
             f"CAST(d AS DATE) AS snapshot_date, {_lst(site)}[w + 1] AS site_code, printf('A%05d', p) AS article_code, "
             f"CAST(oh AS INTEGER) AS on_hand_qty, CAST(bo AS INTEGER) AS backorder_qty, CAST(rc AS INTEGER) AS received_qty, "
             f"CAST(dm AS INTEGER) AS demand_qty")
    # vagues : une par (entrepôt, heure) où des commandes ont été terminées
    pk = O["picked"]
    okp = (pk >= 0) & (pk < cut)
    hr_idx = pk[okp] // 60
    key = O["wh"][okp].astype(np.int64) * (cal.n_days * 24) + hr_idx
    uk, inv_k = np.unique(key, return_inverse=True)
    n_o = np.bincount(inv_k)
    n_l = np.bincount(inv_k, weights=O["n_lines"][okp])
    last = np.full(len(uk), -1, dtype=np.int64)
    np.maximum.at(last, inv_k, pk[okp])
    first = np.full(len(uk), np.iinfo(np.int64).max, dtype=np.int64)
    np.minimum.at(first, inv_k, pk[okp])
    wv = uk // (cal.n_days * 24)
    hv = uk % (cal.n_days * 24)
    hod = hv % 24
    shift_of = np.zeros(len(uk), dtype=np.int64)
    pres = np.zeros(len(uk))
    for wi, w in enumerate(world.warehouses):
        for si, s in enumerate(w["shifts"]):
            m = (wv == wi) & (hod >= int(s["start"])) & ((hod < int(s["end"])) | (si == len(w["shifts"]) - 1))
            m &= ~((si == len(w["shifts"]) - 1) & (hod < int(w["shifts"][0]["start"])))
            shift_of[m] = si
            pres[m] = res.hr["present"][(w["code"], s["code"])][np.minimum(hv[m] // 24, len(res.hr["present"][(w["code"], s["code"])]) - 1)]
    shift_names = [w["shifts"][0]["code"], w["shifts"][-1]["code"]]
    rel = hv * 60 - (UD[: len(uk), 3] * 10).astype(np.int64) if len(uk) <= len(UD) else hv * 60
    load("wms.pick_waves", {"k": np.arange(len(uk)), "w": wv, "s": shift_of, "r": _ts(cal, np.minimum(rel, first)),
                            "c": _ts(cal, last), "no": n_o, "nl": n_l.astype(np.int64), "p": pres.astype(np.int64)},
         f"printf('VAG-%07d', k + 1) AS wave_id, {_lst(wh_codes)}[w + 1] AS warehouse_id, {_lst(shift_names)}[s + 1] AS shift, "
         f"CAST(r AS TIMESTAMP) AS released_at, CAST(c AS TIMESTAMP) AS completed_at, CAST(no AS INTEGER) AS n_orders, "
         f"CAST(nl AS INTEGER) AS n_lines, CAST(p AS SMALLINT) AS pickers_present")
    # ------------------------------------------------------------------ tms.carriers / contracts
    load("tms.carriers", {"c": np.array(car_codes, dtype=object), "n": np.array([c["name"] for c in world.carriers], dtype=object),
                          "k": np.array([c["kind"] for c in world.carriers], dtype=object)},
         "c AS carrier_id, n AS name, k AS kind")
    crow = {"c": [], "r": [], "f": [], "t": [], "rate": [], "kg": [], "sla": [], "m": []}
    switch = [ra for ra in W.get("carrier_reassignments", []) if ra.get("enabled", True)]
    for c in world.carriers:
        for r in world.regions:
            used = any(rule for rule in W["carrier_rules"] if c["code"] in rule["carriers"] and (("regions" not in rule) or r["code"] in rule["regions"]))
            if not used:
                continue
            frm, to = str(cal.start), None
            for ra in switch:
                if r["code"] in ra.get("regions", []) and ra["from"] == c["code"] and cal.day_of(ra["start"]) < n_days:
                    to = str(np.datetime64(ra["start"]) - np.timedelta64(1, "D"))
            crow["c"].append(c["code"]); crow["r"].append(r["code"]); crow["f"].append(frm); crow["t"].append(to or "")
            crow["rate"].append(c["rate_eur"][r["code"]]); crow["kg"].append(c["per_kg_eur"])
            crow["sla"].append(c.get("sla_mean_days", {}).get(r["code"], c.get("sla_default_days", 2.0)))
            crow["m"].append(c.get("sla_measure", "délai moyen trimestriel entre remise et première présentation"))
    for ra in switch:
        if cal.day_of(ra["start"]) >= n_days:
            continue
        c = world.carriers[world.car_index[ra["to"]]]
        for rc in ra.get("regions", []):
            if rc in crow["r"] and any(cc == ra["to"] and rr == rc for cc, rr in zip(crow["c"], crow["r"])):
                continue
            crow["c"].append(ra["to"]); crow["r"].append(rc); crow["f"].append(ra["start"]); crow["t"].append("")
            crow["rate"].append(c["rate_eur"][rc]); crow["kg"].append(c["per_kg_eur"])
            crow["sla"].append(ra.get("sla_mean_days", 1.8)); crow["m"].append(ra.get("sla_measure", "délai moyen trimestriel entre remise et première présentation"))
    load("tms.carrier_contracts", {"k": np.arange(len(crow["c"])), **{k: (np.array(v, dtype=object) if isinstance(v[0], str) else np.array(v, float)) for k, v in crow.items()}},
         "printf('CTR-%03d', k + 1) AS contract_id, c AS carrier_id, r AS region_id, CAST(f AS DATE) AS valid_from, "
         "CAST(NULLIF(t, '') AS DATE) AS valid_to, rate AS rate_eur, kg AS per_kg_eur, sla AS sla_mean_days, m AS sla_measure")
    # ------------------------------------------------------------------ tms.shipments
    ns = len(S["order"])
    handed = (S["handover"] >= 0) & (S["handover"] < cut)
    sdeliv = S["is_delivered"] & (S["delivered"] < cut)
    srts = S["rts"] & (rts_day * 1440 < cut)
    natt_vis = np.zeros(ns, dtype=np.int64)
    for a in range(3):
        natt_vis += (handed & (S["n_att"] > a) & (att_days[a] * 1440 + 8 * 60 < cut)).astype(np.int64)
    natt_vis = np.where(srts, 3, natt_vis)
    sst = np.where(~handed, 0, np.where(sdeliv, 2, np.where(srts, 3, 1)))
    wnull = UD[S["order"], 4] < 0.003
    load("tms.shipments", {"k": np.arange(ns), "o": S["order"], "c": S["carrier"].astype(np.int64), "w": S["wh"].astype(np.int64),
                           "r": S["region"].astype(np.int64), "city": O["city"][S["order"]].astype(np.int64),
                           "h": _ts(cal, np.maximum(S["handover"], 0), utc=True), "hh": handed, "wt": np.round(S["weight"], 2), "wn": wnull,
                           "cost": np.round(S["cost"], 2), "na": natt_vis, "st": sst},
         f"printf('EXP-%08d', k + 1) AS shipment_id, printf('CMD-%08d', o + 1) AS order_id, {_lst(car_codes)}[c + 1] AS carrier_id, "
         f"{_lst(wh_codes)}[w + 1] AS warehouse_id, {_lst(reg_codes)}[r + 1] AS region_id, {_lst(city_codes)}[city + 1] AS dest_city_id, "
         f"CASE WHEN hh THEN CAST(h AS TIMESTAMP) END AS handed_over_at, CASE WHEN wn THEN NULL ELSE wt END AS weight_kg, "
         f"CASE WHEN hh THEN cost END AS cost_eur, CAST(na AS TINYINT) AS n_attempts, "
         f"['CREATED','IN_TRANSIT','DELIVERED','RETURNED_TO_SENDER'][st + 1] AS status")
    anomalies.append({"id": "shipment_weight_nulls", "table": "tms.shipments", "description": "Poids d'expédition manquant (pesée absente).", "count": int((wnull & handed).sum())})
    anomalies.append({"id": "split_shipments", "table": "tms.shipments", "description": "Commandes livrées en deux expéditions (scissions).", "count": int((S["part"] == 1).sum())})
    anomalies.append({"id": "timezone_mix", "table": "tms.tracking_events / erp.orders", "description": "Le TMS horodate en UTC, l'ERP et le WMS en heure locale (décalage de 1 ou 2 h, voir ref.calendar.utc_offset_min).", "count": int(counts["erp.orders"])})
    # ------------------------------------------------------------------ tms.tracking_events
    src_names = ["WMS"] + [f"CNX-{c.split('-')[1]}" for c in car_codes] + ["TMS"]
    tms_codes = [w.get("tms_code", w["code"]) for w in world.warehouses]
    ev_select = (f"e AS event_id, printf('EXP-%08d', s + 1) AS shipment_id, {_lst(EVENT_TYPES)}[t + 1] AS event_type, "
                 f"CAST(ts AS TIMESTAMP) AS event_ts, {_lst(src_names)}[src + 1] AS source_system, "
                 f"{_lst(src_names)}[src + 1] || '-' || printf('%010d', sid) AS source_event_id, CAST(ing AS TIMESTAMP) AS ingested_at, "
                 f"CASE WHEN ln THEN NULL WHEN loc < 0 THEN {_lst(city_codes)}[-loc] ELSE {_lst(tms_codes)}[loc + 1] END AS location_code")
    # construction et écriture par blocs d'expéditions : la mémoire reste bornée (tous les événements d'une
    # expédition sont dans le même bloc, l'ordre global (expédition, horodatage) est conservé)
    ns_all = len(S["order"])
    blk = 250_000
    n_dup = n_locnull = 0
    eid0 = 0
    pos0 = 0
    for k0 in range(0, max(ns_all, 1), blk):
        sl = slice(k0, min(k0 + blk, ns_all))
        ev = _events(res, cut, att_days, rts_day, UD, sl=sl, pos_offset=pos0)
        pos0 += ev["n_all"]
        n_dup += int(ev["dup"].sum())
        n_locnull += int(ev["locnull"].sum())
        load("tms.tracking_events", {"e": ev["eid"] + eid0, "s": ev["ship"], "t": ev["type"], "ts": _ts(cal, ev["ts"], utc=True),
                                     "src": ev["src"], "sid": ev["src_eid"], "ing": _ts(cal, ev["ing"], utc=True), "loc": ev["loc"],
                                     "ln": ev["locnull"]}, ev_select, append=k0 > 0)
        eid0 += len(ev["eid"])
        del ev
    anomalies.append({"id": "tracking_duplicates", "table": "tms.tracking_events",
                      "description": "Événements DELIVERED ré-émis par un connecteur transporteur (même source_event_id, horodatage et ingested_at postérieurs).",
                      "count": n_dup})
    anomalies.append({"id": "tracking_location_nulls", "table": "tms.tracking_events", "description": "Lieu d'événement transporteur manquant.", "count": n_locnull})
    # ------------------------------------------------------------------ hr
    rr = {"d": [], "w": [], "s": [], "p": [], "t": [], "pr": [], "ot": []}
    arows = {"d": [], "w": [], "s": [], "e": [], "r": []}
    reasons_abs = list(W["hr"].get("absence_reasons", {"MALADIE": 1.0}).items())
    cum_r = np.cumsum([v for _, v in reasons_abs])
    cum_r = cum_r / cum_r[-1]
    slot_off = 0
    from .engine import _slots_per_team, _team_slot
    for wi, w in enumerate(world.warehouses):
        slots = _slots_per_team(w)
        for si, s in enumerate(w["shifts"]):
            k = (w["code"], s["code"])
            pres = res.hr["present"][k][:nd]
            perm = res.hr["planned"][k][:nd]
            tmp = res.hr["temps"][k][:nd]
            open_ = pres > 0
            days = np.flatnonzero(open_)
            sat = cal.is_saturday_open[:nd][days]
            frac = float(s.get("saturday_fraction", 0.0))
            pl_perm = np.where(sat, np.round(perm[days] * frac), perm[days])
            pl_tmp = np.where(sat, np.round(tmp[days] * frac), tmp[days])
            rr["d"].append(days); rr["w"].append(np.full(len(days), wi)); rr["s"].append(np.full(len(days), si))
            rr["p"].append(pl_perm + pl_tmp); rr["t"].append(pl_tmp); rr["pr"].append(pres[days])
            ot = res.hr["ot_hours"][w["code"]][:nd][days] if si == len(w["shifts"]) - 1 else np.zeros(len(days))
            rr["ot"].append(np.round(ot, 1))
            for d in days:
                ab = res.hr["absent_slots"][k][d]
                if ab is None or len(ab) == 0:
                    continue
                arows["d"].append(np.full(len(ab), d)); arows["w"].append(np.full(len(ab), wi)); arows["s"].append(np.full(len(ab), si))
                arows["e"].append(_team_slot(wi, si) + ab)
                ur = res.hr_draws_reason[d, _team_slot(wi, si) + ab] if hasattr(res, "hr_draws_reason") else np.zeros(len(ab))
                arows["r"].append(np.searchsorted(cum_r, ur, side="right").clip(0, len(cum_r) - 1))
        slot_off += slots * len(w["shifts"])
    cat = {k: np.concatenate(v) for k, v in rr.items()}
    load("hr.staff_roster", {"d": cal.dates[cat["d"]], "w": cat["w"], "s": cat["s"], "p": cat["p"].astype(np.int64),
                             "t": cat["t"].astype(np.int64), "pr": cat["pr"].astype(np.int64), "ot": cat["ot"]},
         f"CAST(d AS DATE) AS date, {_lst(wh_codes)}[w + 1] AS warehouse_id, {_lst(shift_names)}[s + 1] AS shift, "
         f"CAST(p AS SMALLINT) AS planned_headcount, CAST(t AS SMALLINT) AS temp_headcount, CAST(pr AS SMALLINT) AS present_headcount, "
         f"ot AS overtime_hours")
    if arows["d"]:
        ca = {k: np.concatenate(v) for k, v in arows.items()}
        o_ = np.lexsort((ca["e"], ca["d"]))
        ca = {k: v[o_] for k, v in ca.items()}
        load("hr.absences", {"k": np.arange(len(ca["d"])), "d": cal.dates[ca["d"]], "w": ca["w"], "s": ca["s"], "e": ca["e"], "r": ca["r"]},
             f"printf('ABS-%07d', k + 1) AS absence_id, CAST(d AS DATE) AS date, {_lst(wh_codes)}[w + 1] AS warehouse_id, "
             f"{_lst(shift_names)}[s + 1] AS shift, printf('MAT-%05d', 10000 + e) AS employee_id, "
             f"{_lst([r for r, _ in reasons_abs])}[r + 1] AS reason")
    # ------------------------------------------------------------------ bi
    con.execute(OFFICIAL_VIEW)
    refreshed = str(cal.dates[n_days - 1] + np.timedelta64(1, "D"))
    con.execute(f"""CREATE TABLE bi.kpi_otd_monthly AS
        SELECT kpi_month AS month, COUNT(*) AS orders_delivered, SUM(CASE WHEN on_time THEN 1 ELSE 0 END) AS orders_on_time,
               ROUND(100.0 * AVG(CASE WHEN on_time THEN 1.0 ELSE 0.0 END), 2) AS otd_pct, TIMESTAMP '{refreshed} 06:00:00' AS refreshed_at
        FROM bi.v_otd_orders GROUP BY 1 ORDER BY 1""")
    counts["bi.kpi_otd_monthly"] = con.execute("SELECT count(*) FROM bi.kpi_otd_monthly").fetchall()[0][0]
    # ------------------------------------------------------------------ commentaires
    for t, (tc, cols) in COMMENTS.items():
        if t not in counts:
            continue
        con.execute(f"COMMENT ON TABLE {t} IS '{tc.replace(chr(39), chr(39) * 2)}'")
        existing = {r[0] for r in con.execute(f"SELECT column_name FROM information_schema.columns WHERE table_schema = '{t.split('.')[0]}' AND table_name = '{t.split('.')[1]}'").fetchall()}
        for c, txt in cols.items():
            if c in existing:
                con.execute(f"COMMENT ON COLUMN {t}.{c} IS '{txt.replace(chr(39), chr(39) * 2)}'")
        missing = existing - set(cols)
        if missing:
            raise RuntimeError(f"colonnes sans commentaire dans {t} : {sorted(missing)}")
    con.execute(f"COMMENT ON VIEW bi.v_otd_orders IS '{VIEW_COMMENT.replace(chr(39), chr(39) * 2)}'")
    for c, txt in VIEW_COLUMNS.items():
        con.execute(f"COMMENT ON COLUMN bi.v_otd_orders.{c} IS '{txt.replace(chr(39), chr(39) * 2)}'")
    con.execute("CHECKPOINT")
    con.close()
    import shutil
    shutil.rmtree(str(tmp_db) + ".spill", ignore_errors=True)
    if path.exists():
        path.unlink()
    tmp_db.rename(path)
    return {"rows": counts, "anomalies": anomalies, "seconds": round(time.perf_counter() - t0, 2),
            "bytes": path.stat().st_size}


def _defects(res) -> np.ndarray:
    return res.draws_defect


def _events(res, cut: int, att_days, rts_day, UD, sl: slice | None = None, pos_offset: int = 0) -> dict:
    """Construit les événements de suivi visibles à l'extraction (vectorisé), pour un bloc d'expéditions ``sl``."""
    cal, O, S = res.cal, res.orders, res.shipments
    ns_tot = len(S["order"])
    sl = sl or slice(0, ns_tot)
    base = sl.start or 0
    S = {k: (v[sl] if isinstance(v, np.ndarray) and v.ndim >= 1 and len(v) == ns_tot else v) for k, v in S.items()}
    att_days = [a[sl] for a in att_days]
    rts_day = rts_day[sl]
    ns = len(S["order"])
    US = S["US"]
    o = S["order"]
    handed = S["handover"] >= 0
    ci = S["carrier"].astype(np.int64)
    parts_t, parts_s, parts_ts, parts_src, parts_loc, parts_dup, parts_srcid = [], [], [], [], [], [], []
    wh_loc = S["wh"].astype(np.int64)
    city_loc = -(O["city"][o].astype(np.int64) + 1)

    def add(mask, etype, ts, src, loc, dup=False, srcid=None):
        idx = np.flatnonzero(mask)
        parts_s.append(idx)
        parts_t.append(np.full(len(idx), EV[etype]))
        parts_ts.append(ts[idx] if np.ndim(ts) else np.full(len(idx), ts))
        parts_src.append(src[idx] if np.ndim(src) else np.full(len(idx), src))
        parts_loc.append(loc[idx] if np.ndim(loc) else np.full(len(idx), loc))
        parts_dup.append(np.full(len(idx), dup))
        parts_srcid.append(np.full(len(idx), -1, dtype=np.int64) if srcid is None else srcid[idx])

    carrier_src = ci + 1
    rel = O["release"][o]
    picked = O["picked"][o]
    all_s = np.ones(ns, dtype=bool)
    add(all_s, "CREATED", rel, 5, wh_loc)
    rel_w = np.maximum(rel, picked - 15 - (US[:, S_HUB] * 45).astype(np.int64))
    add(picked >= 0, "RELEASED", rel_w, 0, wh_loc)
    add(picked >= 0, "PICKED", picked, 0, wh_loc)
    add(picked >= 0, "PACKED", S["packed"], 0, wh_loc)
    add(handed, "HANDED_OVER", S["handover"], 0, wh_loc)
    add(handed, "IN_TRANSIT", S["handover"] + 60 + (US[:, S_HUB] * 120).astype(np.int64), carrier_src, wh_loc)
    fails = [S["f1"], S["f2"], S["f3"]]
    dcols = [S_D2, S_D3, S_D3]
    for a in range(3):
        att = handed & (S["n_att"] > a) | (handed & S["rts"] & (a < 3))
        att &= handed
        day = att_days[a]
        ofd = day * 1440 + 7 * 60 + (US[:, S_OFD] * 75).astype(np.int64)
        add(att, "OUT_FOR_DELIVERY", ofd, carrier_src, city_loc)
        failed = att & ((S["n_att"] > a + 1) | S["rts"])
        ftime = day * 1440 + 9 * 60 + (US[:, dcols[a]] * 480).astype(np.int64)
        add(failed, "DELIVERY_FAILED", ftime, carrier_src, city_loc)
    add(S["is_delivered"], "DELIVERED", S["delivered"], carrier_src, city_loc)
    add(S["rts"], "RETURN_INITIATED", (att_days[2] + 1) * 1440 + 10 * 60, carrier_src, city_loc)
    add(S["rts"], "RETURNED", rts_day * 1440 + 11 * 60, carrier_src, wh_loc)
    # retours clients sur l'expédition principale
    R = res.returns
    main = S["part"] == 0
    rmask = main & R["mask"][o]
    add(rmask, "RETURN_INITIATED", R["req"][o], carrier_src, city_loc)
    add(rmask, "RETURNED", R["recv"][o], carrier_src, wh_loc)
    n_base = sum(len(p) for p in parts_s)
    # doublons de ré-émission (même source_event_id que l'événement DELIVERED d'origine)
    t_all = np.concatenate(parts_t)
    s_all = np.concatenate(parts_s)
    deliv_pos = np.flatnonzero(t_all == EV["DELIVERED"])
    pos_of_ship = np.full(ns, -1, dtype=np.int64)
    pos_of_ship[s_all[deliv_pos]] = deliv_pos
    add(S["dup"], "DELIVERED", S["dup_ts"], carrier_src, city_loc, dup=True, srcid=pos_of_ship)
    t = np.concatenate(parts_t)
    s = np.concatenate(parts_s)
    ts = np.concatenate(parts_ts).astype(np.int64)
    src = np.concatenate(parts_src).astype(np.int64)
    loc = np.concatenate(parts_loc).astype(np.int64)
    dup = np.concatenate(parts_dup)
    srcid = np.concatenate(parts_srcid)
    pos = np.arange(len(t))
    srcid = np.where(srcid >= 0, srcid, pos)
    # latence d'ingestion : WMS quelques minutes, connecteurs jusqu'à 2 h (lots)
    u = UD[o[s] if len(s) else s, 5]
    lat = np.where(src == 0, 2 + (u * 10), 5 + (u * 110)).astype(np.int64)
    ing = ts + lat
    vis = (ts < cut) & (ing < cut) & (ts >= 0)
    # tri chronologique par expédition, identifiants séquentiels
    idx = np.flatnonzero(vis)
    order = np.lexsort((ts[idx], s[idx]))
    idx = idx[order]
    # l'identifiant source renvoie à la position (avant tri) : on le garde tel quel (identifiant opaque)
    locnull = (src[idx] > 0) & (src[idx] < 5) & (u[idx] < 0.05) & (t[idx] != EV["DELIVERED"])
    return {"eid": np.arange(1, len(idx) + 1), "ship": s[idx] + base, "type": t[idx], "ts": ts[idx], "src": src[idx],
            "src_eid": srcid[idx] + pos_offset + 1_000_000, "ing": ing[idx], "loc": loc[idx], "dup": dup[idx], "locnull": locnull,
            "n_base": n_base, "n_all": len(t)}
