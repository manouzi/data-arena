import json, sys
B2B = [0.1,0.05,0.05,0.05,0.1,0.2,0.6,2.5,6,8,9,9,6,8,6,5,4,2.5,1,0.5,0.3,0.2,0.1,0.1]
B2C = [1,0.5,0.3,0.2,0.2,0.4,1,2,3,4,4.5,5,5.5,5,4.5,4.5,4.5,5,6,7,8,7.5,5,2.5]
EXP = [0.1,0.05,0.05,0.05,0.1,0.2,0.5,1.5,3,4,5,5,4,6,9,11,13,3,1,0.5,0.3,0.2,0.1,0.1]
W = {
 "company": "Entrepôt école", "country": "Esterre", "currency": "EUR",
 "timezone": {"std_offset_min": 60, "dst_offset_min": 120},
 "holidays": [{"md": "01-01", "name": "Jour de l'An"}, {"md": "05-01", "name": "Fête du Travail"}, {"md": "12-25", "name": "Noël"}],
 "regions": [{"code": "REG-PROCHE", "name": "Zone proche", "terrain": "plaine"}, {"code": "REG-LOIN", "name": "Zone éloignée", "terrain": "montagne"}],
 "cities": [{"code": "ECA", "name": "Ville A", "region": "REG-PROCHE", "w_b2c": 3, "w_b2b": 3},
            {"code": "ECB", "name": "Ville B", "region": "REG-PROCHE", "w_b2c": 2, "w_b2b": 2},
            {"code": "ECC", "name": "Ville C", "region": "REG-LOIN", "w_b2c": 1, "w_b2b": 1}],
 "warehouses": [
   {"code": "WH-A", "site_code": "A", "tms_code": "ECOLE-A", "name": "Entrepôt école A", "city": "ECA",
    "productivity_lph": 10.0, "ot_max_hours": 2.0, "ot_efficiency": 0.9, "pickups": [12, 19], "saturday_pickups": [13],
    "shifts": [{"code": "MATIN", "start": 6, "end": 14, "headcount": 20, "saturday_fraction": 0.5, "lead": "Chef A1"},
               {"code": "SOIR", "start": 14, "end": 22, "headcount": 12, "saturday_fraction": 0.0, "lead": "Chef A2"}]},
   {"code": "WH-B", "site_code": "B", "tms_code": "ECOLE-B", "name": "Entrepôt école B", "city": "ECB",
    "productivity_lph": 10.0, "ot_max_hours": 2.0, "ot_efficiency": 0.9, "pickups": [12, 19], "saturday_pickups": [13],
    "shifts": [{"code": "MATIN", "start": 6, "end": 14, "headcount": 14, "saturday_fraction": 0.5, "lead": "Chef B1"},
               {"code": "SOIR", "start": 14, "end": 22, "headcount": 8, "saturday_fraction": 0.0, "lead": "Chef B2"}]}],
 "carriers": [
   {"code": "CAR-RAPIDE", "name": "Transporteur rapide", "kind": "premium", "per_kg_eur": 0.35, "failed_attempt_eur": 4.0,
    "rate_eur": {"REG-PROCHE": 8.5, "REG-LOIN": 14.0}},
   {"code": "CAR-ECO", "name": "Transporteur économique", "kind": "économique", "per_kg_eur": 0.25, "failed_attempt_eur": 3.0,
    "rate_eur": {"REG-PROCHE": 6.8, "REG-LOIN": 12.5}}],
 "transit": {"CAR-RAPIDE": {"REG-PROCHE": [0.5, 1.05, 0.03], "REG-LOIN": [0.75, 1.5, 0.04]},
             "CAR-ECO": {"REG-PROCHE": [0.75, 1.65, 0.05], "REG-LOIN": [0.95, 2.6, 0.08]}},
 "fail_rate": {"CAR-RAPIDE": {"REG-PROCHE": 0.012, "REG-LOIN": 0.02}, "CAR-ECO": {"REG-PROCHE": 0.02, "REG-LOIN": 0.06}},
 "carrier_rules": [{"segments": ["B2B"], "carriers": {"CAR-RAPIDE": 0.7, "CAR-ECO": 0.3}},
                   {"segments": ["B2C"], "carriers": {"CAR-ECO": 0.8, "CAR-RAPIDE": 0.2}}],
 "segments": [
   {"code": "B2B", "name": "Professionnels", "base_daily": 700, "dow": [1.2, 1.05, 1.0, 1.0, 0.9, 0.0, 0.0], "holiday_factor": 0.0,
    "lines_mean": 3.2, "qty_mean": 2.5, "fee_eur": 29.0, "fail_mult": 1.0, "return_mult": 0.3, "cutoff_sensitive": True, "hour_profile": B2B},
   {"code": "B2C", "name": "Particuliers", "base_daily": 500, "dow": [1.15, 1.0, 0.95, 0.95, 0.95, 0.85, 0.95], "holiday_factor": 0.7,
    "lines_mean": 1.6, "qty_mean": 1.2, "fee_eur": 16.0, "fail_mult": 1.8, "return_mult": 1.0, "cutoff_sensitive": False, "hour_profile": B2C}],
 "month_factors": {"B2B": [0.95, 0.97, 1, 1, 1, 1, 0.88, 0.82, 1.02, 1.05, 1.15, 1.15], "B2C": [0.95, 0.92, 0.95, 0.97, 0.98, 0.97, 0.9, 0.85, 1, 1.05, 1.35, 1.4]},
 "growth_per_year": 0.0, "volume_headroom": 1.6, "volume_multiplier": 1.0, "special_days": [],
 "channels": {"B2B": {"PORTAIL": 0.7, "EDI": 0.3}, "B2C": {"WEB": 0.8, "MOBILE": 0.2}},
 "customers": {"B2B": {"count": 300, "zipf": 0.5, "city_weight": "w_b2b", "warehouse_weights": {"WH-A": 0.6, "WH-B": 0.4}},
               "B2C": {"pool_per_scale": 60000, "city_weight": "w_b2c", "order_warehouse": "region"}},
 "region_warehouse": {"REG-PROCHE": {"WH-A": 0.6, "WH-B": 0.4}, "REG-LOIN": {"WH-A": 0.5, "WH-B": 0.5}},
 "products": {"count": 200, "zipf": 0.9, "categories": [
   {"code": "GEN", "name": "Articles généraux", "share": 0.7, "weight_kg": [0.2, 6.0], "price_eur": [5, 150], "return_rate": 0.04},
   {"code": "LRD", "name": "Articles lourds", "share": 0.3, "weight_kg": [4.0, 20.0], "price_eur": [20, 300], "return_rate": 0.03}]},
 "return_reasons": ["NE_CONVIENT_PAS", "DEFECTUEUX", "ENDOMMAGE", "AUTRE"],
 "inventory": {"lead_days": 6, "review_cover_days": 8, "safety_days": 3},
 "service_levels": [
   {"code": "STANDARD", "name": "Standard J+2 ouvrés", "rank": 1, "cutoff_hour": 14, "lead_days": 2, "fee_premium_eur": 0.0},
   {"code": "EXPRESS", "name": "Express J+1", "rank": 0, "cutoff_hour": 14, "lead_days": 1, "enabled": False, "fee_premium_eur": 2.5,
    "after_cutoff_factor": 0.1, "eligible_segments": ["B2B"], "hour_profile": EXP,
    "schedule": [{"id": "launch", "start": "2025-01-01", "enabled": False, "cutoff_hour": 14, "lead_days": 1,
                  "adoption": {"max": 0.5, "mid_days": 30, "width_days": 10}}]}],
 "priority_schedule": [{"start": "2025-01-01", "rule": "service_first"}],
 "hr": {"absence_base": 0.045, "absence_dow": [1.2, 1, 1, 1, 1.1, 1, 1], "absence_month": [1.1] * 3 + [1.0] * 6 + [1.1] * 3,
        "headcount_month_mult": [1] * 12, "temp_month_extra": [0] * 10 + [0.1, 0.15],
        "fatigue": {"tau_days": 12, "lag_days": 18, "threshold": 0.1, "gain": 1.8, "max_add": 0.15, "ot_weight": 1.0,
                    "util_threshold": 0.95, "util_weight": 0.3},
        "reactive_temps": {"enabled": False, "trigger_backlog_days": 0.5, "consecutive_days": 3, "delay_days": 7, "step_frac": 0.1, "max_frac": 0.3, "duration_days": 21},
        "wage_eur_h": 18.5, "temp_wage_eur_h": 24.0, "ot_premium": 1.25, "absence_reasons": {"MALADIE": 0.7, "AUTRE": 0.3}},
 "staff_adjustments": [], "pickup_schedule": [], "customer_transfers": [], "carrier_reassignments": [],
 "transit_modifiers": [], "transit_incidents": [], "capacity_incidents": [], "return_modifiers": [], "supply_disruptions": [],
 "connector_reemissions": [], "manager_changes": [], "measurement": {"official_dedup_from": None},
 "cancel_rate": 0.01, "split_rate": 0.01, "handover_buffer_min": 20,
 "costs": {"penalty_key_late_express_eur": 0.0, "penalty_key_late_standard_eur": 0.0, "fixed": []}}
def lv(i, label, t, d, apply, **kw):
    x = {"id": i, "label": label, "type": t, "default": d}; x.update(kw); x["apply"] = apply; return x
levers = [
 lv("headcount.WH-A.SOIR", "Effectif de l'équipe du soir (A)", "int", 12, [{"op": "set", "path": "world.warehouses[WH-A].shifts[SOIR].headcount", "value": "$value"}], min=2, max=30, unit="personnes", cost_model="salaire × heures", effective_from="début"),
 lv("headcount.WH-A.MATIN", "Effectif de l'équipe du matin (A)", "int", 20, [{"op": "set", "path": "world.warehouses[WH-A].shifts[MATIN].headcount", "value": "$value"}], min=2, max=40, unit="personnes", cost_model="salaire × heures", effective_from="début"),
 lv("headcount.WH-B.SOIR", "Effectif de l'équipe du soir (B)", "int", 8, [{"op": "set", "path": "world.warehouses[WH-B].shifts[SOIR].headcount", "value": "$value"}], min=2, max=30, unit="personnes", cost_model="salaire × heures", effective_from="début"),
 lv("headcount.WH-B.MATIN", "Effectif de l'équipe du matin (B)", "int", 14, [{"op": "set", "path": "world.warehouses[WH-B].shifts[MATIN].headcount", "value": "$value"}], min=2, max=40, unit="personnes", cost_model="salaire × heures", effective_from="début"),
 lv("productivity.WH-A", "Productivité (lignes/h/personne) à A", "float", 10.0, [{"op": "set", "path": "world.warehouses[WH-A].productivity_lph", "value": "$value"}], min=4.0, max=14.0, unit="lignes/h", cost_model="aucun", effective_from="début"),
 lv("volume_multiplier", "Multiplicateur de volume de commandes", "float", 1.0, [{"op": "set", "path": "world.volume_multiplier", "value": "$value"}], min=0.5, max=1.6, unit="×", cost_model="revenus proportionnels", effective_from="début"),
 lv("priority_rule", "Règle de priorité", "enum", "service_first", [{"op": "append", "path": "world.priority_schedule", "value": {"start": "@effective", "rule": "$value"}}], options=["service_first", "earliest_due"], cost_model="aucun", effective_from="date d'effet"),
 lv("express_enabled", "Offre express J+1 ouverte", "bool", False, [{"op": "set", "path": "world.service_levels[EXPRESS].schedule[launch].enabled", "value": "$value"}], cost_model="prime express", effective_from="début"),
 lv("express_cutoff_hour", "Heure limite de l'express", "int", 14, [{"op": "set", "path": "world.service_levels[EXPRESS].schedule[launch].cutoff_hour", "value": "$value"}], min=11, max=18, unit="h", cost_model="aucun", effective_from="début"),
 lv("pickup_hours.WH-A", "Heures d'enlèvement à A", "enum", [12, 19], [{"op": "append", "path": "world.pickup_schedule", "value": {"warehouse": "WH-A", "start": "@effective", "hours": "$value"}}], options=[[12, 19], [12, 19, 21], [10, 14, 19]], unit="h", cost_model="forfait", effective_from="date d'effet"),
 lv("fatigue_gain", "Sensibilité de l'absentéisme à la fatigue", "float", 1.8, [{"op": "set", "path": "world.hr.fatigue.gain", "value": "$value"}], min=0.0, max=4.0, unit="pts par unité", cost_model="aucun", effective_from="début"),
 lv("ot_max_hours", "Heures supplémentaires maximales par soir (A ; plafond 2 h : l'équipe du soir finit à 22 h et la journée à minuit)", "float", 2.0, [{"op": "set", "path": "world.warehouses[WH-A].ot_max_hours", "value": "$value"}], min=0.0, max=2.0, unit="h", cost_model="majoration 25 %", effective_from="début"),
 lv("ot_max_hours.WH-B", "Heures supplémentaires maximales par soir (B ; plafond 2 h)", "float", 2.0, [{"op": "set", "path": "world.warehouses[WH-B].ot_max_hours", "value": "$value"}], min=0.0, max=2.0, unit="h", cost_model="majoration 25 %", effective_from="début"),
 lv("staff_transfer.SOIR.WH-B.WH-A", "Préparateurs du soir transférés de B vers A (négatif : de A vers B)", "int", 0, [{"op": "add", "path": "world.warehouses[WH-A].shifts[SOIR].headcount", "value": "$value"}, {"op": "sub", "path": "world.warehouses[WH-B].shifts[SOIR].headcount", "value": "$value"}], min=-6, max=6, unit="personnes", cost_model="aucun (effectif total constant)", effective_from="début"),
 lv("reactive_temps", "Renfort intérimaire réactif (en-cours élevé 3 jours ouvrés → +10 % d'intérimaires 7 jours plus tard, pendant 21 jours, jusqu'à +30 %)", "bool", False, [{"op": "set", "path": "world.hr.reactive_temps.enabled", "value": "$value"}], cost_model="tarif intérimaire", effective_from="début"),
 lv("transit_dispersion.CAR-ECO", "Dispersion du transporteur économique", "float", 1.0, [{"op": "append", "path": "world.transit_modifiers", "value": {"carrier": "CAR-ECO", "start": "@effective", "dispersion_mult": "$value"}}], min=0.3, max=2.0, unit="×", cost_model="aucun", effective_from="date d'effet"),
]
doc = {"id": "ecole", "title": "Entrepôt école (laboratoire, sans cause cachée)", "sealed": False, "engine": "logistics",
       "period": {"start": "2026-01-01", "end": "2026-06-30"}, "world": W, "levers": levers, "decisions": [], "causes": [],
       "red_herrings": [], "kpi_definitions": [], "true_kpi": "first_delivered_by_promise_month_incl_open"}
json.dump(doc, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
