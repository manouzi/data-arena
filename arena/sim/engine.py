"""Moteur causal générique d'un réseau logistique multi-entrepôts.

Chaîne causale simulée (chaque étape consomme les sorties de la précédente) :

demande (arrivées de commandes) → stocks (ruptures, reliquats) → file de préparation par entrepôt
(capacité = effectif présent × productivité ; règles de priorité ; heures sup.) → fatigue → absentéisme
(boucle retardée) → enlèvements transporteurs à heures fixes → transit (lois à queue) → tentatives de
livraison (échecs, nouvelles tentatives) → retours → événements de suivi (avec défauts de connecteurs)
→ mesures (KPI selon plusieurs définitions), coûts et revenus.

**Nombres aléatoires communs.** Tous les tirages sont faits en amont, par jour et par famille
(``numpy.random.default_rng([graine, famille, jour])``) : ajouter un mois à l'horizon ou activer un levier
ne modifie pas les tirages des autres entités. Les leviers ne font que changer la *transformation*
déterministe des tirages (ex. : une commande devient EXPRESS si ``u_express < adoption(jour)``).

Aucun nom de cause de scénario n'apparaît ici : le moteur expose des mécanismes (politique d'heure limite
par niveau de service, réaffectation de transporteur, ré-émission d'événements par un connecteur,
incidents de capacité ou de transit, ruptures d'approvisionnement, transferts de clients, etc.) que le
fichier de scénario active.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

import numpy as np

from .calendar import Calendar

ENGINE_VERSION = "logistics-1.1.0"


def _source_fingerprint() -> str:
    """Empreinte du code du moteur : invalide les caches dès que le comportement peut avoir changé,
    même si ENGINE_VERSION n'a pas été incrémentée (leçon du 2027-01-01 : cache servi après correction)."""
    import hashlib
    import pathlib
    h = hashlib.sha256()
    here = pathlib.Path(__file__).resolve().parent
    for f in sorted(here.rglob("*.py")):
        h.update(f.name.encode()); h.update(f.read_bytes())
    return h.hexdigest()[:12]


ENGINE_FINGERPRINT = _source_fingerprint()

# familles de flux aléatoires indépendants
F_COUNT, F_ORDER, F_LINES, F_SHIP, F_RET, F_DEFECT, F_HR, F_CUST = range(1, 9)

RULES = {"service_first": 0, "earliest_due": 1}
SHIFT_ORDER = ("MATIN", "SOIR")


def _rng(seed: int, fam: int, d: int = 0) -> np.random.Generator:
    return np.random.default_rng([int(seed), int(fam), int(d)])


def _d(cal: Calendar, s: str | None, default: int) -> int:
    return default if not s else cal.day_of(s)


def _norm_cdf(x):
    return 0.5 * (1.0 + np.vectorize(math.erf)(x / math.sqrt(2.0)))


# =============================================================================================
# 1. Structures statiques du monde (indépendantes des leviers)
@dataclass
class World:
    regions: list
    cities: list
    city_region: np.ndarray
    warehouses: list
    wh_index: dict
    carriers: list
    car_index: dict
    segments: list
    seg_index: dict
    service_levels: list
    sl_index: dict
    categories: list
    prod_cat: np.ndarray
    prod_weight: np.ndarray
    prod_price: np.ndarray
    prod_cum: np.ndarray
    reg_index: dict
    customers: dict = field(default_factory=dict)


def build_world(P: dict, seed: int, scale: float) -> World:
    W = P["world"]
    regions = W["regions"]
    reg_index = {r["code"]: i for i, r in enumerate(regions)}
    cities = W["cities"]
    city_region = np.array([reg_index[c["region"]] for c in cities], dtype=np.int16)
    whs = W["warehouses"]
    wh_index = {w["code"]: i for i, w in enumerate(whs)}
    cars = W["carriers"]
    car_index = {c["code"]: i for i, c in enumerate(cars)}
    segs = W["segments"]
    seg_index = {s["code"]: i for i, s in enumerate(segs)}
    sls = W["service_levels"]
    sl_index = {s["code"]: i for i, s in enumerate(sls)}
    pr = W["products"]
    rng = _rng(seed, F_CUST, 0)
    cats = pr["categories"]
    n_p = int(pr["count"])
    shares = np.array([c["share"] for c in cats], float)
    prod_cat = rng.choice(len(cats), size=n_p, p=shares / shares.sum()).astype(np.int16)
    lo = np.array([cats[c]["weight_kg"][0] for c in prod_cat])
    hi = np.array([cats[c]["weight_kg"][1] for c in prod_cat])
    prod_weight = np.round(lo * np.exp(rng.random(n_p) * np.log(hi / lo)), 2)
    plo = np.array([cats[c]["price_eur"][0] for c in prod_cat])
    phi = np.array([cats[c]["price_eur"][1] for c in prod_cat])
    prod_price = np.round(plo + rng.random(n_p) * (phi - plo), 2)
    pop = 1.0 / np.arange(1, n_p + 1) ** float(pr.get("zipf", 0.9))
    prod_cum = np.cumsum(pop) / pop.sum()
    world = World(regions, cities, city_region, whs, wh_index, cars, car_index, segs, seg_index, sls, sl_index,
                  cats, prod_cat, prod_weight, prod_price, prod_cum, reg_index)
    world.customers = _build_customers(W, world, seed, scale)
    return world


def _city_choice(rng, world: World, n: int, region_weights: dict | None, weight_key: str):
    w = np.array([c.get(weight_key, 1.0) for c in world.cities], float)
    if region_weights:
        rw = np.array([region_weights.get(world.regions[r]["code"], 0.0) for r in world.city_region], float)
        tot = np.zeros(len(world.regions))
        np.add.at(tot, world.city_region, w)
        w = w / tot[world.city_region] * rw
    return rng.choice(len(world.cities), size=n, p=w / w.sum())


def _region_wh(W: dict, world: World, region_idx: np.ndarray, u: np.ndarray) -> np.ndarray:
    out = np.zeros(len(region_idx), dtype=np.int16)
    for rc, m in W["region_warehouse"].items():
        r = world.reg_index[rc]
        sel = region_idx == r
        codes = list(m)
        cum = np.cumsum([m[c] for c in codes])
        cum = cum / cum[-1]
        k = np.searchsorted(cum, u[sel], side="right").clip(0, len(codes) - 1)
        out[sel] = np.array([world.wh_index[c] for c in codes])[k]
    return out


def _build_customers(W: dict, world: World, seed: int, scale: float) -> dict:
    """Clients par segment : ville, entrepôt d'affectation, poids de volume (loi de Zipf)."""
    rng = _rng(seed, F_CUST, 1)
    out = {}
    cid = 0
    for s, spec in W["customers"].items():
        n = int(spec["count"]) if "count" in spec else max(200, int(round(spec["pool_per_scale"] * scale)))
        city = _city_choice(rng, world, n, spec.get("region_weights"), spec.get("city_weight", "w_b2b"))
        reg = world.city_region[city]
        uwh = rng.random(n)
        if "warehouse_weights" in spec:
            m = spec["warehouse_weights"]
            codes = list(m)
            cum = np.cumsum([m[c] for c in codes])
            cum = cum / cum[-1]
            k = np.searchsorted(cum, uwh, side="right").clip(0, len(codes) - 1)
            wh = np.array([world.wh_index[c] for c in codes], dtype=np.int16)[k]
        else:
            wh = _region_wh(W, world, reg, uwh)
        z = float(spec.get("zipf", 0.0))
        vol = 1.0 / np.arange(1, n + 1) ** z if z > 0 else np.ones(n)
        rng.shuffle(vol)
        out[s] = {
            "id": np.arange(cid, cid + n), "city": city.astype(np.int16), "region": reg, "wh": wh,
            "cum": np.cumsum(vol) / vol.sum(), "u_transfer": rng.random(n), "created_days": rng.integers(0, 2000, n),
        }
        cid += n
    return out


# =============================================================================================
# 2. Tirages en amont (nombres aléatoires communs)
_DRAW_CACHE: dict = {}


def _lam_max(P: dict, world: World, cal: Calendar, n_days: int, scale: float) -> np.ndarray:
    """Intensité journalière maximale d'arrivées par segment (avant amincissement par les leviers)."""
    W = P["world"]
    head = float(W.get("volume_headroom", 1.0))
    lam = np.zeros((len(world.segments), n_days))
    return _lam(P, world, cal, n_days, scale, with_volume=False) * head if head else lam


def _lam(P: dict, world: World, cal: Calendar, n_days: int, scale: float, with_volume: bool = True) -> np.ndarray:
    W = P["world"]
    t_years = (np.arange(n_days)) / 365.25
    month = cal.dates[:n_days].astype("datetime64[M]").astype(int) % 12
    lam = np.zeros((len(world.segments), n_days))
    growth = (1.0 + float(W.get("growth_per_year", 0.0))) ** t_years
    # le multiplicateur de volume agit par amincissement : il ne modifie pas les tirages (CRN)
    vol = min(float(W.get("volume_multiplier", 1.0)), float(W.get("volume_headroom", 1.0))) if with_volume else 1.0
    for i, s in enumerate(world.segments):
        dowf = np.array(s["dow"], float)[cal.dow[:n_days]]
        mf = np.array(W["month_factors"][s["code"]], float)[month]
        hol = np.where(cal.is_holiday[:n_days], float(s.get("holiday_factor", 0.0)), 1.0)
        lam[i] = float(s["base_daily"]) * scale * dowf * mf * hol * growth * vol
    for sp in _active(W, "special_days"):
        a, b = cal.day_of(sp["start"]), cal.day_of(sp["end"])
        for sc in sp.get("segments", [s["code"] for s in world.segments]):
            lam[world.seg_index[sc], max(a, 0):max(b + 1, 0)] *= float(sp["mult"])
    return lam


def draw(P: dict, world: World, cal: Calendar, seed: int, n_days: int, scale: float, cache_key: str | None = None):
    """Tire toutes les variables aléatoires par commande candidate, jour par jour."""
    ck = (cache_key, seed, str(cal.start), n_days) if cache_key else None
    if ck and ck in _DRAW_CACHE:
        return _DRAW_CACHE[ck]
    lam = _lam_max(P, world, cal, n_days, scale)
    W = P["world"]
    parts: dict[str, list] = {}

    def put(k, v):
        parts.setdefault(k, []).append(v)

    lines_mean = np.array([s["lines_mean"] for s in world.segments])
    for d in range(n_days):
        rc = _rng(seed, F_COUNT, d)
        counts = rc.poisson(lam[:, d])
        n = int(counts.sum())
        if n == 0:
            continue
        seg = np.repeat(np.arange(len(counts), dtype=np.int8), counts)
        put("day", np.full(n, d, dtype=np.int32))
        put("seg", seg)
        ro = _rng(seed, F_ORDER, d)
        U = ro.random((n, 14))
        put("uo", U.astype(np.float32))
        nl = 1 + ro.poisson(np.maximum(lines_mean[seg] - 1.0, 0.05))
        put("n_lines", nl.astype(np.int16))
        rl = _rng(seed, F_LINES, d)
        tl = int(nl.sum())
        put("l_uprod", rl.random(tl).astype(np.float64))
        put("l_uqty", rl.random(tl).astype(np.float32))
        rs = _rng(seed, F_SHIP, d)
        put("z", rs.standard_normal((n, 2)).astype(np.float32))
        put("us", rs.random((n, 16)).astype(np.float32))
        rr = _rng(seed, F_RET, d)
        put("ur", rr.random((n, 8)).astype(np.float32))
        rd = _rng(seed, F_DEFECT, d)
        put("ud", rd.random((n, 6)).astype(np.float32))
    out = {k: np.concatenate(v) for k, v in parts.items()}
    # tirages d'absence : un uniforme par (jour, poste d'équipe)
    if any(len(w["shifts"]) > MAX_SHIFTS for w in W["warehouses"]):
        raise ValueError(f"au plus {MAX_SHIFTS} équipes par site")
    n_slots = len(W["warehouses"]) * MAX_SHIFTS * SLOTS_PER_TEAM
    out["u_abs"] = np.stack([_rng(seed, F_HR, d).random(n_slots) for d in range(n_days + 45)]).astype(np.float32)
    out["u_abs_reason"] = np.stack([_rng(seed, F_HR + 100, d).random(n_slots) for d in range(n_days + 45)]).astype(np.float32)
    if ck:
        if len(_DRAW_CACHE) > 24:
            _DRAW_CACHE.pop(next(iter(_DRAW_CACHE)))
        _DRAW_CACHE[ck] = out
    return out


# Tirages d'absence : un uniforme par (jour, poste), sur une grille FIXE (site, équipe, poste) indépendante des
# effectifs et des leviers, pour que modifier une équipe ne décale jamais les tirages d'une autre (CRN).
SLOTS_PER_TEAM = 400
MAX_SHIFTS = 4


def _slots_per_team(w: dict | None = None) -> int:
    return SLOTS_PER_TEAM


def _team_slot(wi: int, si: int) -> int:
    """Premier indice de la grille des tirages d'absence pour l'équipe ``si`` du site ``wi``."""
    return (wi * MAX_SHIFTS + si) * SLOTS_PER_TEAM


# colonnes de la matrice des uniformes par commande (uo)
O_KEEP, O_CUST, O_WH, O_HOUR, O_MIN, O_EXP, O_CANCEL, O_CANCEL_DELAY, O_CAR, O_REL, O_CHAN, O_VAL, O_SPLIT, O_SPARE = range(14)
# colonnes us (expédition)
S_EXC, S_EXCD, S_F1, S_F2, S_F3, S_D1, S_D2, S_D3, S_PACK, S_HUB, S_OFD, S_STORM, S_SF1, S_SF2, S_SF3, S_COST = range(16)
# colonnes ur (retours, doublons)
R_RET, R_REQ, R_RECV, R_REASON, R_DUP, R_DUPD, R_DUPI, R_SPARE = range(8)


# =============================================================================================
# 3. Échéanciers (paramètres variables dans le temps)
def _schedule_array(n: int, cal: Calendar, entries: list, field_: str, default):
    if isinstance(default, (list, str, type(None))):
        arr = np.empty(n, dtype=object)
        for i in range(n):
            arr[i] = default
    else:
        arr = np.full(n, default, dtype=type(default))
    for e in sorted(entries, key=lambda x: x.get("start") or ""):
        if field_ in e:
            a = max(_d(cal, e.get("start"), 0), 0)
            b = min(_d(cal, e.get("end"), n - 1) + 1, n) if e.get("end") else n
            for i in range(a, b) if arr.dtype == object else ():
                arr[i] = e[field_]
            if arr.dtype != object and a < n and b > a:
                arr[a:b] = e[field_]
    return arr


def _active(W: dict, key: str) -> list:
    """Entrées actives d'une liste de mécanismes datés (``enabled: false`` = neutralisé)."""
    return [e for e in W.get(key, []) if e.get("enabled", True)]


def _window(cal: Calendar, n: int, e: dict) -> tuple[int, int]:
    a = max(_d(cal, e.get("start"), 0), 0)
    b = min(_d(cal, e.get("end"), 10**9) + 1, n) if e.get("end") else n
    return a, b


# =============================================================================================
# 4. Simulation
@dataclass
class SimResult:
    cfg: object
    params: dict
    seed: int
    start: str
    end: str
    overrides: dict
    outputs: str
    cal: Calendar
    world: World
    n_days: int                  # jours de l'horizon (création de commandes)
    orders: dict                 # tableaux par commande
    lines: dict
    shipments: dict
    events: dict | None
    returns: dict | None
    inventory: dict | None
    hr: dict
    waves: dict
    series: dict | None = None
    timings: dict = field(default_factory=dict)


def simulate(cfg, P: dict, seed: int, start: str, end: str, overrides: dict | None, outputs: str = "tables"):
    import time
    T0 = time.perf_counter()
    tm = {}
    W = P["world"]
    scale = cfg.scale
    cal = Calendar.build(start, end, W["holidays"], W.get("timezone", {}))
    n_days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1
    N = cal.n_days
    world = build_world(P, seed, scale)
    # clé de cache des tirages : ne dépend que de ce qui façonne les tirages (monde de base)
    draws = draw(P, world, cal, seed, n_days, scale, cache_key=_draw_key(cfg, P))
    tm["draws"] = time.perf_counter() - T0

    O = _build_orders(P, world, cal, draws, n_days, scale)
    tm["orders"] = time.perf_counter() - T0
    L = _build_lines(P, world, draws, O)
    inv = _inventory(P, world, cal, O, L, N, want_table=(outputs == "tables"))
    tm["inventory"] = time.perf_counter() - T0
    hr, waves = _queue(P, world, cal, O, draws, N, scale)
    tm["queue"] = time.perf_counter() - T0
    S = _ship(P, world, cal, O, L, draws, N)
    tm["shipping"] = time.perf_counter() - T0
    _measure(P, world, cal, O, S, draws, n_days)
    tm["measure"] = time.perf_counter() - T0
    R = _returns(P, world, cal, O, L, S, draws, n_days)
    res = SimResult(cfg, P, seed, start, end, dict(overrides or {}), outputs, cal, world, n_days, O, L, S,
                    None, R, inv, hr, waves)
    tm["total_sim"] = time.perf_counter() - T0
    res.timings = tm
    res.draws_defect = draws["ud"][O["src"]]
    res.hr_draws_reason = draws["u_abs_reason"]
    return res


def _draw_key(cfg, P: dict) -> str:
    import hashlib
    import json
    W = P["world"]
    keys = ["segments", "month_factors", "special_days", "growth_per_year", "volume_headroom", "holidays"]
    d = {k: W.get(k) for k in keys}
    d["_n_warehouses"] = len(W["warehouses"])
    blob = json.dumps(d, sort_keys=True, default=str)
    return hashlib.sha256((blob + str(cfg.scale)).encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------------------------
def _hour_profiles(P: dict, world: World):
    """Profils horaires cumulés : clé (segment, week-end, niveau de service, heure limite)."""
    cache = {}

    def get(seg: int, weekend: bool, sl: int, cutoff: int):
        k = (seg, weekend, sl, cutoff)
        if k not in cache:
            s = world.segments[seg]
            base = np.array(s["hour_profile_weekend" if weekend and "hour_profile_weekend" in s else "hour_profile"], float)
            slp = world.service_levels[sl]
            if "hour_profile" in slp and slp["code"] != "STANDARD" and not weekend:
                base = np.array(slp["hour_profile"], float)
            # les clients se calent sur l'heure limite : au-delà, peu de commandes
            if s.get("cutoff_sensitive", False) and not weekend:
                after = float(slp.get("after_cutoff_factor", 0.15))
                base = base.copy()
                base[cutoff:] *= after
            c = np.cumsum(base)
            cache[k] = c / c[-1]
        return cache[k]

    return get


def _build_orders(P: dict, world: World, cal: Calendar, D: dict, n_days: int, scale: float) -> dict:
    W = P["world"]
    day = D["day"]
    seg = D["seg"]
    U = D["uo"]
    n = len(day)
    lam_eff = _lam(P, world, cal, n_days, scale)
    lam_max = _lam_max(P, world, cal, n_days, scale)
    ratio = np.divide(lam_eff, lam_max, out=np.zeros_like(lam_eff), where=lam_max > 0)
    keep = U[:, O_KEEP] < ratio[seg, day]
    idx = np.flatnonzero(keep)
    day, seg, U = day[idx], seg[idx], U[idx]
    n = len(idx)
    # --- client, ville, région, entrepôt
    cust = np.zeros(n, dtype=np.int64)
    city = np.zeros(n, dtype=np.int16)
    wh = np.zeros(n, dtype=np.int16)
    ctransfer = np.zeros(n, dtype=bool)
    for sc, si in world.seg_index.items():
        sel = seg == si
        c = world.customers[sc]
        k = np.searchsorted(c["cum"], U[sel, O_CUST], side="right").clip(0, len(c["cum"]) - 1)
        cust[sel] = c["id"][k]
        city[sel] = c["city"][k]
        if W["customers"][sc].get("order_warehouse") == "region":
            wh[sel] = _region_wh(W, world, world.city_region[c["city"][k]], U[sel, O_WH])
        else:
            wh[sel] = c["wh"][k]
        # transferts de clients entre entrepôts (levier)
        for tr in _active(W, "customer_transfers"):
            if tr.get("segment", sc) != sc:
                continue
            a, b = _window(cal, cal.n_days, tr)
            ss = np.flatnonzero(sel)
            m = (wh[ss] == world.wh_index[tr["from"]]) & (c["u_transfer"][k] < float(tr["share"])) & (day[ss] >= a) & (day[ss] < b)
            wh[ss[m]] = world.wh_index[tr["to"]]
            ctransfer[ss[m]] = True
    region = world.city_region[city]
    # --- niveau de service
    sl = np.full(n, world.sl_index["STANDARD"], dtype=np.int8)
    N = cal.n_days
    cutoff_by = {}
    lead_by = {}
    for j, s in enumerate(world.service_levels):
        sch = s.get("schedule", [])
        cutoff_by[j] = _schedule_array(N, cal, sch, "cutoff_hour", int(s.get("cutoff_hour", 14))).astype(np.int64)
        lead_by[j] = _schedule_array(N, cal, sch, "lead_days", int(s.get("lead_days", 2))).astype(np.int64)
        if s["code"] == "STANDARD":
            continue
        enabled = _schedule_array(N, cal, sch, "enabled", bool(s.get("enabled", False))).astype(bool)
        mult = _schedule_array(N, cal, sch, "adoption_mult", 1.0).astype(float)
        ad = next((e["adoption"] for e in sch if "adoption" in e), None)
        if ad is None:
            continue
        t0 = _d(cal, next(e["start"] for e in sch if "adoption" in e), 0)
        tt = np.arange(N)
        curve = float(ad["max"]) / (1.0 + np.exp(-(tt - (t0 + float(ad["mid_days"]))) / float(ad["width_days"])))
        curve[tt < t0] = 0.0
        p = np.where(enabled, curve * mult, 0.0)
        elig = np.isin(seg, [world.seg_index[c] for c in s["eligible_segments"]])
        sl[elig & (U[:, O_EXP] < p[day])] = j
    # --- heure de création (profil horaire dépendant du niveau de service et de l'heure limite)
    weekend = cal.dow[day] >= 5
    get = _hour_profiles(P, world)
    hour = np.zeros(n, dtype=np.int64)
    cut_o = np.zeros(n, dtype=np.int64)
    lead_o = np.zeros(n, dtype=np.int64)
    for j in cutoff_by:
        m = sl == j
        cut_o[m] = cutoff_by[j][day[m]]
        lead_o[m] = lead_by[j][day[m]]
    key = seg.astype(np.int64) * 1000 + weekend * 500 + sl.astype(np.int64) * 30 + cut_o
    for kv in np.unique(key):
        m = key == kv
        s_, r_ = divmod(int(kv), 1000)
        we, r_ = divmod(r_, 500)
        sl_, c_ = divmod(r_, 30)
        cp = get(s_, bool(we), sl_, int(c_))
        hour[m] = np.searchsorted(cp, U[m, O_HOUR], side="right").clip(0, 23)
    minute = (U[:, O_MIN] * 60).astype(np.int64)
    created = day.astype(np.int64) * 1440 + hour * 60 + minute
    order = np.lexsort((created, day))
    # tri chronologique (identifiants d'ordre croissants dans le temps)
    def srt(a):
        return a[order]
    day, seg, U, cust, city, wh, region, sl, hour, created, cut_o, lead_o, ctransfer = map(
        srt, (day, seg, U, cust, city, wh, region, sl, hour, created, cut_o, lead_o, ctransfer))
    src_idx = idx[order]
    # --- promesse : jour ouvré effectif (heure limite) + délai en jours ouvrés
    eff = np.where(cal.is_working[day] & (hour < cut_o), day, cal.next_working[np.minimum(day + 1, N - 1)])
    promise = cal.add_working_days(eff, lead_o)
    # --- annulations
    cancel = U[:, O_CANCEL] < float(W.get("cancel_rate", 0.01))
    cancel_min = created + (20 + U[:, O_CANCEL_DELAY] * 240).astype(np.int64)
    # --- libération vers l'entrepôt (interface ERP → WMS par lots de 15 min)
    rel = created + 5 + (U[:, O_REL] * 25).astype(np.int64)
    seg_fee = np.array([s["fee_eur"] for s in world.segments])
    sl_prem = np.array([s.get("fee_premium_eur", 0.0) for s in world.service_levels])
    fee = seg_fee[seg] + sl_prem[sl]
    chan_codes = W.get("channels", {})
    chan = np.zeros(len(day), dtype=np.int8)
    for sc, si in world.seg_index.items():
        opts = chan_codes.get(sc)
        if not opts:
            continue
        m = seg == si
        cum = np.cumsum(list(opts.values()))
        cum = cum / cum[-1]
        chan[m] = np.searchsorted(cum, U[m, O_CHAN], side="right").clip(0, len(cum) - 1) + 10 * si
    return {
        "src": src_idx, "day": day, "seg": seg, "cust": cust, "city": city, "wh": wh, "region": region, "sl": sl,
        "created": created, "promise": promise.astype(np.int64), "cutoff": cut_o, "lead": lead_o, "cancel": cancel,
        "cancel_min": cancel_min, "release": rel, "fee": fee, "chan": chan, "U": U, "transferred": ctransfer,
    }


def _build_lines(P: dict, world: World, D: dict, O: dict) -> dict:
    nl_all = D["n_lines"]
    starts = np.concatenate([[0], np.cumsum(nl_all)[:-1]])
    nl = nl_all[O["src"]].astype(np.int64)
    n = len(nl)
    line_order = np.repeat(np.arange(n), nl)
    offs = np.arange(len(line_order)) - np.repeat(np.cumsum(nl) - nl, nl)
    src_line = np.repeat(starts[O["src"]], nl) + offs
    up = D["l_uprod"][src_line]
    uq = D["l_uqty"][src_line]
    prod = np.searchsorted(world.prod_cum, up, side="right").clip(0, len(world.prod_cum) - 1)
    qmean = np.array([s["qty_mean"] for s in world.segments])[O["seg"][line_order]]
    qty = 1 + np.floor(-np.log1p(-uq.astype(float) * 0.999) * (qmean - 1.0)).astype(np.int64)
    price = world.prod_price[prod]
    weight = world.prod_weight[prod] * qty
    O["n_lines"] = nl
    O["weight"] = np.bincount(line_order, weights=weight, minlength=n)
    O["value"] = np.bincount(line_order, weights=price * qty, minlength=n)
    O["first_cat"] = world.prod_cat[prod[np.cumsum(nl) - nl]]
    return {"order": line_order, "line_no": offs + 1, "prod": prod, "qty": qty, "price": price}


# ---------------------------------------------------------------------------------------------
def _inventory(P: dict, world: World, cal: Calendar, O: dict, L: dict, N: int, want_table: bool):
    """Stocks journaliers par (entrepôt, article) : politique (s, S) adaptative, ruptures et reliquats.

    Courbes cumulées : une ligne de commande est servie le premier jour où l'offre cumulée (stock initial
    + réceptions) couvre sa position dans la demande cumulée (service premier arrivé, premier servi).
    Retarde la libération des commandes dont une ligne attend un réapprovisionnement.
    """
    Wp = P["world"]["inventory"]
    n_w, n_p = len(world.warehouses), len(world.prod_cum)
    live = ~O["cancel"][L["order"]]
    lo = L["order"][live]
    wp = O["wh"][lo].astype(np.int64) * n_p + L["prod"][live]
    dday = O["day"][lo]
    qty = L["qty"][live].astype(float)
    dem = np.zeros((N, n_w * n_p))
    np.add.at(dem, (dday, wp), qty)
    lead = int(Wp["lead_days"])
    cover = float(Wp["review_cover_days"])
    safety = float(Wp["safety_days"])
    win = int(Wp.get("forecast_window_days", 28))
    init_days = min(28, N)
    mu0 = dem[:init_days].sum(0) / init_days + 1e-3
    disrupt = np.zeros((N, n_w * n_p), dtype=bool)
    for sd in _active(P["world"], "supply_disruptions"):
        a, b = _window(cal, N, sd)
        for r in sd["sku_ranks"]:
            disrupt[a:b, np.arange(n_w) * n_p + int(r)] = True
    CS = np.zeros((N, n_w * n_p))
    receipts = np.zeros((N + lead + 60, n_w * n_p))
    qbar = float(qty.sum() / max(len(qty), 1))  # quantité moyenne par ligne (demande « par paquets »)
    zsafe = float(Wp.get("service_z", 2.5))
    qmin = float(Wp.get("min_units", 4))

    def levels(mu):
        # stock de sécurité : couverture en jours + variabilité d'une demande composée (Poisson × paquets)
        s_ = mu * (lead + safety) + zsafe * np.sqrt(mu * (lead + 1) * qbar) + qmin
        return s_, s_ + mu * cover

    cs = levels(mu0)[1]                         # stock initial
    cd = np.zeros(n_w * n_p)
    pipeline = np.zeros(n_w * n_p)
    csum = np.cumsum(dem, axis=0)
    for d in range(N):
        rec = receipts[d]
        if disrupt[d].any():                    # rupture fournisseur : réception reportée
            m = disrupt[d] & (rec > 0)
            receipts[d + 1, m] += rec[m]
            rec = np.where(m, 0.0, rec)
        cs = cs + rec
        pipeline -= rec
        CS[d] = cs
        cd = csum[d]
        if d >= win:
            mu = (csum[d] - csum[d - win]) / win
        else:
            mu = mu0
        s_lvl, S_lvl = levels(mu)
        pos = cs + pipeline - cd
        need = pos < s_lvl
        q = np.where(need, S_lvl - pos, 0.0)
        receipts[d + lead, :] += q
        pipeline += q
    # position cumulée de chaque ligne dans sa file (entrepôt, article), ordre chronologique
    ordk = np.lexsort((O["created"][lo], wp))
    pos_line = np.empty(len(lo))
    q_sorted = qty[ordk]
    wps = wp[ordk]
    cum = np.cumsum(q_sorted)
    first = np.r_[True, wps[1:] != wps[:-1]]
    base = np.maximum.accumulate(np.where(first, cum - q_sorted, 0.0))
    pos_line[ordk] = cum - base
    # premier jour où CS >= position (recherche par article dans la courbe cumulée)
    big = float(CS.max() + 10.0)
    flat = (CS.T + np.arange(n_w * n_p)[:, None] * big).ravel()
    key = wp * big + pos_line - 1e-9
    j = np.searchsorted(flat, key)
    fill_day = np.minimum(j - wp * N, N - 1)
    late_line = fill_day > dday
    # libération de la commande : après le dernier article disponible (réception à 7 h)
    ord_fill = np.zeros(len(O["day"]), dtype=np.int64)
    np.maximum.at(ord_fill, lo, np.where(late_line, fill_day, 0))
    wait = ord_fill > O["day"]
    O["release"] = np.where(wait, np.maximum(O["release"], ord_fill * 1440 + 7 * 60 + 15), O["release"])
    O["stock_wait"] = wait
    inv = {"stockout_lines": int(late_line.sum()), "stock_wait_orders": int(wait.sum())}
    if want_table:
        onhand = np.maximum(CS - csum, 0.0)
        backlog = np.maximum(csum - CS, 0.0)
        rec_mat = receipts[:N]
        inv.update({"onhand": onhand, "backorder": backlog, "demand": dem, "receipts": rec_mat, "n_p": n_p})
    return inv


# ---------------------------------------------------------------------------------------------
def _staffing_plan(P: dict, world: World, cal: Calendar, N: int):
    """Effectif planifié par (entrepôt, équipe, jour) : base, saisonnier (intérim), ajustements."""
    W = P["world"]
    H = W["hr"]
    month = cal.dates[:N].astype("datetime64[M]").astype(int) % 12
    plans = {}
    for wi, w in enumerate(world.warehouses):
        for si, s in enumerate(w["shifts"]):
            base = np.full(N, float(s["headcount"]))
            base *= np.array(H.get("headcount_month_mult", [1.0] * 12))[month]
            temps = np.floor(float(s["headcount"]) * np.array(H.get("temp_month_extra", [0.0] * 12))[month] + 0.5)
            extra = np.zeros(N)
            mult = np.ones(N)
            for adj in _active(W, "staff_adjustments"):
                if adj.get("warehouse") not in (None, w["code"]) or adj.get("shift") not in (None, s["code"]):
                    continue
                a, b = _window(cal, N, adj)
                extra[a:b] += float(adj.get("delta", 0.0))
                mult[a:b] *= float(adj.get("mult", 1.0))
            perm = np.floor(base + 0.5)
            add_temps = np.floor(perm * (mult - 1.0) + 0.5)       # renfort multiplicatif = intérimaires
            plans[(wi, si)] = {"perm": perm + extra, "temps": temps + add_temps}
    return plans


def _queue(P: dict, world: World, cal: Calendar, O: dict, D: dict, N: int, scale: float):
    """File de préparation horaire par entrepôt, couplée à la boucle fatigue → absentéisme.

    Modèle fluide par classes : les commandes d'une même classe (jour promis, rang de service) sont
    servies dans l'ordre de libération ; l'ordre entre classes dépend de la règle de priorité en vigueur.
    La capacité horaire vaut effectif présent × productivité (lignes/h) × facteur d'échelle du profil.
    """
    W = P["world"]
    H = W["hr"]
    fat = H["fatigue"]
    T = N * 24
    rule_day = np.array([RULES[r] for r in _schedule_array(N, cal, W.get("priority_schedule", []), "rule", "service_first")])
    plans = _staffing_plan(P, world, cal, N)
    abs_base = float(H["absence_base"])
    abs_dow = np.array(H.get("absence_dow", [1.0] * 7))
    month = cal.dates[:N].astype("datetime64[M]").astype(int) % 12
    abs_month = np.array(H.get("absence_month", [1.0] * 12))[month]
    incid = np.ones((len(world.warehouses), N))
    for ci in _active(W, "capacity_incidents"):
        a, b = _window(cal, N, ci)
        incid[world.wh_index[ci["warehouse"]], a:b] *= float(ci["mult"])
    live = ~O["cancel"]
    rank = np.array([s.get("rank", 1) for s in world.service_levels])[O["sl"]]
    basekey = O["promise"] * 2 + rank
    picked = np.full(len(O["day"]), -1, dtype=np.int64)
    hr_out = {"planned": {}, "temps": {}, "present": {}, "absent_slots": {}, "ot_hours": {}, "fatigue": {},
              "abs_rate": {}, "cap_lines": {}, "served_lines": {}, "backlog_eod": {}, "backlog_eod_orders": {}}
    waves = {"wh": [], "hour": [], "shift": [], "lines": [], "orders": [], "present": []}
    slot_off = 0
    hourly_served = np.zeros((len(world.warehouses), T))
    hourly_cap = np.zeros((len(world.warehouses), T))
    hourly_backlog = np.zeros((len(world.warehouses), T))
    for wi, w in enumerate(world.warehouses):
        sel = np.flatnonzero(live & (O["wh"] == wi))
        rel_h = np.minimum(O["release"][sel] // 60, T - 1)
        bk = basekey[sel]
        lines = O["n_lines"][sel].astype(float)
        # ordre FIFO dans chaque classe
        o = np.lexsort((O["release"][sel], bk))
        sel, rel_h, bk, lines = sel[o], rel_h[o], bk[o], lines[o]
        ub, inv_b = np.unique(bk, return_inverse=True)
        cuml = np.zeros(len(sel))
        for_start = np.r_[True, inv_b[1:] != inv_b[:-1]]
        cs = np.cumsum(lines)
        cuml = cs - np.maximum.accumulate(np.where(for_start, cs - lines, 0.0))
        # arrivées groupées par (heure, classe)
        gk = rel_h * (len(ub) + 1) + inv_b
        og = np.argsort(gk, kind="stable")
        g_u, g_first = np.unique(gk[og], return_index=True)
        g_lines = np.add.reduceat(lines[og], g_first) if len(og) else np.zeros(0)
        g_t = (g_u // (len(ub) + 1)).astype(np.int64)
        g_b = (g_u % (len(ub) + 1)).astype(np.int64)
        ub_promise = ub // 2
        ub_rank = ub % 2
        cls_start = np.flatnonzero(for_start)
        cls_end = np.r_[cls_start[1:], len(sel)]
        rel_sorted = O["release"][sel]

        def head_release(b):
            # libération de la plus ancienne commande encore en attente dans la classe
            a0, a1 = cls_start[b], cls_end[b]
            j = a0 + int(np.searchsorted(cuml[a0:a1], served_cum[b] + 1e-9, side="right"))
            return rel_sorted[min(j, a1 - 1)]

        RT = H.get("reactive_temps", {})
        rt_on = bool(RT.get("enabled", False))
        react = np.zeros(N + 400)
        streak = 0
        shifts = w["shifts"]
        nsh = len(shifts)
        slots = _slots_per_team(w)
        prod = float(w["productivity_lph"]) * scale
        ot_max = float(w.get("ot_max_hours", 2.0))
        ot_eff = float(w.get("ot_efficiency", 0.9))
        sat_frac = [float(s.get("saturday_fraction", 0.0)) for s in shifts]
        F = np.zeros((nsh, N + 1))
        absr = np.zeros((nsh, N))
        present = np.zeros((nsh, N))
        absent_slots = [[None] * N for _ in range(nsh)]
        react_tmp = np.zeros((nsh, N))
        ot_hours = np.zeros(N)
        served_sh = np.zeros((nsh, N))
        cap_sh = np.zeros((nsh, N))
        backlog = {}                  # classe -> lignes en attente
        served_cum = np.zeros(len(ub))
        hist_b, hist_t, hist_s = [], [], []
        bl_eod = np.zeros(N)
        gi = 0
        G = len(g_t)
        lag = int(fat["lag_days"])
        tau = float(fat["tau_days"])
        thr = float(fat["threshold"])
        gain = float(fat["gain"])
        max_add = float(fat.get("max_add", 0.2))
        for d in range(N):
            open_day = cal.is_working[d] or cal.is_saturday_open[d]
            caps_h = np.zeros(24)
            shift_of_h = np.full(24, -1)
            for si, s in enumerate(shifts):
                pl = plans[(wi, si)]
                plan_perm = int(pl["perm"][d])
                plan_tmp = int(pl["temps"][d]) + int(round(react[d] * float(s["headcount"])))
                react_tmp[si][d] = int(round(react[d] * float(s["headcount"])))
                if cal.is_saturday_open[d]:
                    plan_perm = int(round(plan_perm * sat_frac[si]))
                    plan_tmp = int(round(plan_tmp * sat_frac[si]))
                if not open_day or plan_perm + plan_tmp == 0:
                    continue
                fl = F[si, d - lag] if d - lag >= 0 else 0.0
                rate = abs_base * abs_dow[cal.dow[d]] * abs_month[d] + min(max_add, gain * max(0.0, fl - thr))
                absr[si, d] = rate
                tot = min(plan_perm + plan_tmp, slots)
                u = D["u_abs"][d, _team_slot(wi, si): _team_slot(wi, si) + tot]
                ab = u < rate
                absent_slots[si][d] = np.flatnonzero(ab[:plan_perm])
                pres = tot - int(ab.sum())
                present[si, d] = pres
                c = pres * prod * incid[wi, d]
                for h in range(int(s["start"]), int(s["end"])):
                    caps_h[h] = c
                    shift_of_h[h] = si
            last = shifts[-1]
            ot_used = 0.0
            r = rule_day[d]
            for h in range(24):
                t = d * 24 + h
                while gi < G and g_t[gi] <= t:
                    b = g_b[gi]
                    backlog[b] = backlog.get(b, 0.0) + g_lines[gi]
                    gi += 1
                cap = caps_h[h]
                si_h = shift_of_h[h]
                is_ot = False
                ot_frac = 1.0
                # heures supplémentaires après la dernière équipe, au prorata des heures autorisées ; plafond réel :
                # la fin de la journée (24 h − fin de la dernière équipe), la file étant simulée jour par jour
                if cap == 0.0 and cal.is_working[d] and h >= int(last["end"]) and h < int(last["end"]) + ot_max and backlog:
                    pres = present[nsh - 1, d]
                    if pres > 0:
                        ot_frac = min(1.0, int(last["end"]) + ot_max - h)
                        cap = pres * prod * ot_eff * incid[wi, d] * ot_frac
                        is_ot = True
                        si_h = nsh - 1
                if si_h >= 0 and caps_h[h] > 0:
                    cap_sh[si_h, d] += cap
                hourly_cap[wi, t] = cap
                if cap > 0.0 and backlog:
                    if r == 0:     # niveau de service d'abord, puis date promise
                        keys = sorted(backlog, key=lambda b: (ub_rank[b], ub_promise[b]))
                    else:          # date promise la plus proche, puis ancienneté (premier arrivé)
                        keys = sorted(backlog, key=lambda b: (ub_promise[b], head_release(b)))
                    rem = cap
                    for b in keys:
                        q = backlog[b]
                        take = q if q <= rem else rem
                        rem -= take
                        served_cum[b] += take
                        hist_b.append(b)
                        hist_t.append(t)
                        hist_s.append(served_cum[b])
                        if q - take <= 1e-9:
                            del backlog[b]
                        else:
                            backlog[b] = q - take
                        if rem <= 1e-9:
                            break
                    used = cap - rem
                    hourly_served[wi, t] = used
                    if si_h >= 0:
                        served_sh[si_h, d] += used
                    if is_ot:
                        ot_used += (used / cap) * present[nsh - 1, d] * ot_frac
                hourly_backlog[wi, t] = sum(backlog.values())
            bl_eod[d] = hourly_backlog[wi, d * 24 + 23]
            ot_hours[d] = ot_used
            # boucle d'équilibrage : renfort intérimaire réactif si l'en-cours reste trop élevé plusieurs jours
            if rt_on and cal.is_working[d]:
                daycap = caps_h.sum()
                if daycap > 0 and bl_eod[d] > float(RT["trigger_backlog_days"]) * daycap:
                    streak += 1
                else:
                    streak = 0
                if streak >= int(RT["consecutive_days"]):
                    a_ = d + int(RT["delay_days"])
                    lvl = min(float(RT["max_frac"]), react[a_] + float(RT["step_frac"]))
                    react[a_:a_ + int(RT["duration_days"])] = np.maximum(react[a_:a_ + int(RT["duration_days"])], lvl)
                    streak = 0
            # fatigue de l'équipe la plus tardive (heures sup.) ; les autres équipes récupèrent
            for si in range(nsh):
                sched_h = present[si, d] * (int(shifts[si]["end"]) - int(shifts[si]["start"]))
                ratio = (ot_used / sched_h) if (si == nsh - 1 and sched_h > 0) else 0.0
                util = served_sh[si, d] / cap_sh[si, d] if cap_sh[si, d] > 0 else 0.0
                load = ratio * float(fat.get("ot_weight", 1.0)) + max(0.0, util - float(fat.get("util_threshold", 0.92))) * float(fat.get("util_weight", 0.0))
                if cap_sh[si, d] > 0 or cal.is_working[d]:
                    F[si, d + 1] = F[si, d] + (load - F[si, d]) / tau
                else:
                    F[si, d + 1] = F[si, d]
        # temps de fin de préparation de chaque commande (courbes cumulées servies)
        if hist_b:
            hb = np.array(hist_b, dtype=np.int64)
            ht = np.array(hist_t, dtype=np.int64)
            hs = np.array(hist_s)
            oo = np.lexsort((hs, hb))
            hb, ht, hs = hb[oo], ht[oo], hs[oo]
            big = float(max(hs.max(), cuml.max()) + 10.0)
            flat = hb * big + hs
            key = inv_b * big + cuml - 1e-6
            j = np.searchsorted(flat, key)
            ok = (j < len(flat))
            jj = np.minimum(j, len(flat) - 1)
            ok &= hb[jj] == inv_b
            prev_s = np.where((jj > 0) & (hb[np.maximum(jj - 1, 0)] == inv_b), hs[np.maximum(jj - 1, 0)], 0.0)
            span = np.maximum(hs[jj] - prev_s, 1e-9)
            frac = np.clip((cuml - prev_s) / span, 0.0, 1.0)
            tmin = ht[jj] * 60 + (frac * 60).astype(np.int64)
            tmin = np.maximum(tmin, O["release"][sel] + 8)
            picked[sel[ok]] = tmin[ok]
        for si, s in enumerate(shifts):
            k = (w["code"], s["code"])
            hr_out["planned"][k] = plans[(wi, si)]["perm"]
            hr_out["temps"][k] = plans[(wi, si)]["temps"] + react_tmp[si]
            hr_out["present"][k] = present[si]
            hr_out["absent_slots"][k] = absent_slots[si]
            hr_out["fatigue"][k] = F[si, :N]
            hr_out["abs_rate"][k] = absr[si]
            hr_out["cap_lines"][k] = cap_sh[si]
            hr_out["served_lines"][k] = served_sh[si]
        hr_out["ot_hours"][w["code"]] = ot_hours
        hr_out["backlog_eod"][w["code"]] = bl_eod
        slot_off += slots * nsh
    hr_out["hourly_served"] = hourly_served
    hr_out["hourly_cap"] = hourly_cap
    hr_out["hourly_backlog"] = hourly_backlog
    O["picked"] = picked
    return hr_out, waves


# ---------------------------------------------------------------------------------------------
def _pickup_times(P: dict, world: World, cal: Calendar, N: int) -> list[np.ndarray]:
    W = P["world"]
    out = []
    for w in world.warehouses:
        hours = _schedule_array(N, cal, [e for e in W.get("pickup_schedule", []) if e["warehouse"] == w["code"]],
                                "hours", list(w["pickups"]))
        sat = list(w.get("saturday_pickups", []))
        ts = []
        for d in range(N):
            if cal.is_working[d]:
                ts.extend(d * 1440 + int(h * 60) for h in hours[d])
            elif cal.is_saturday_open[d]:
                ts.extend(d * 1440 + int(h * 60) for h in sat)
        out.append(np.array(sorted(ts), dtype=np.int64))
    return out


def _carrier(P: dict, world: World, cal: Calendar, O: dict) -> np.ndarray:
    W = P["world"]
    n = len(O["day"])
    car = np.full(n, -1, dtype=np.int16)
    u = O["U"][:, O_CAR]
    segc = np.array([s["code"] for s in world.segments])[O["seg"]]
    regc = np.array([r["code"] for r in world.regions])[O["region"]]
    todo = np.ones(n, dtype=bool)
    for rule in W["carrier_rules"]:
        m = todo.copy()
        if "segments" in rule:
            m &= np.isin(segc, rule["segments"])
        if "regions" in rule:
            m &= np.isin(regc, rule["regions"])
        if "weight_max" in rule:
            m &= O["weight"] <= float(rule["weight_max"])
        if "weight_min" in rule:
            m &= O["weight"] > float(rule["weight_min"])
        if not m.any():
            continue
        codes = list(rule["carriers"])
        cum = np.cumsum([rule["carriers"][c] for c in codes])
        cum = cum / cum[-1]
        k = np.searchsorted(cum, u[m], side="right").clip(0, len(codes) - 1)
        car[m] = np.array([world.car_index[c] for c in codes])[k]
        todo &= ~m
    if todo.any():
        raise ValueError("règles transporteurs incomplètes")
    # réaffectations datées (mécanisme « changement de transporteur sur un périmètre »)
    for ra in W.get("carrier_reassignments", []):
        if not ra.get("enabled", True):
            continue
        a, b = _window(cal, cal.n_days, ra)
        m = (car == world.car_index[ra["from"]]) & (O["day"] >= a) & (O["day"] < b)
        if "regions" in ra:
            m &= np.isin(regc, ra["regions"])
        car[m] = world.car_index[ra["to"]]
    return car


def _ship(P: dict, world: World, cal: Calendar, O: dict, L: dict, D: dict, N: int) -> dict:
    """Expéditions : enlèvement, transit, tentatives de livraison, échecs, retours à l'expéditeur."""
    W = P["world"]
    n = len(O["day"])
    US = D["us"][O["src"]]
    Z = D["z"][O["src"]]
    car = _carrier(P, world, cal, O)
    O["carrier"] = car
    ok = O["picked"] >= 0
    packed = O["picked"] + 4 + (US[:, S_PACK] * 20).astype(np.int64)
    ready = packed + int(W.get("handover_buffer_min", 20))
    pts = _pickup_times(P, world, cal, N)
    hand = np.full(n, -1, dtype=np.int64)
    for wi in range(len(world.warehouses)):
        m = ok & (O["wh"] == wi)
        j = np.searchsorted(pts[wi], ready[m])
        v = np.where(j < len(pts[wi]), pts[wi][np.minimum(j, len(pts[wi]) - 1)], -1)
        hand[m] = v
    # scissions d'expédition (rares) : une seconde expédition part à l'enlèvement suivant
    split = ok & (O["n_lines"] >= 2) & (O["U"][:, O_SPLIT] < float(W.get("split_rate", 0.01)))
    hand2 = np.full(n, -1, dtype=np.int64)
    for wi in range(len(world.warehouses)):
        m = split & (O["wh"] == wi) & (hand >= 0)
        j = np.searchsorted(pts[wi], hand[m], side="right")
        hand2[m] = np.where(j < len(pts[wi]), pts[wi][np.minimum(j, len(pts[wi]) - 1)], -1)
    # tableau des expéditions : principale (part 0) + secondes (part 1)
    i2 = np.flatnonzero(hand2 >= 0)
    s_order = np.r_[np.arange(n), i2]
    s_part = np.r_[np.zeros(n, np.int8), np.ones(len(i2), np.int8)]
    s_hand = np.r_[hand, hand2[i2]]
    s_z = np.r_[Z[:, 0], Z[i2, 1]]
    s_car = car[s_order]
    s_reg = O["region"][s_order]
    US2 = US[s_order]
    ns = len(s_order)
    hday = np.where(s_hand >= 0, s_hand // 1440, 0)
    # --- transit : T = p50 × exp(σ z), σ = ln(p90/p50)/1.2816 ; jours de livraison k = max(1, ceil(T))
    p50 = np.zeros(ns)
    p90 = np.zeros(ns)
    pexc = np.zeros(ns)
    fail = np.zeros(ns)
    tr = W["transit"]
    fr = W["fail_rate"]
    for ci, c in enumerate(world.carriers):
        for ri, r in enumerate(world.regions):
            m = (s_car == ci) & (s_reg == ri)
            if not m.any():
                continue
            v = tr[c["code"]][r["code"]]
            p50[m], p90[m], pexc[m] = v[0], v[1], v[2]
            fail[m] = fr[c["code"]][r["code"]]
    segf = np.array([s.get("fail_mult", 1.0) for s in world.segments])[O["seg"][s_order]]
    fail *= segf
    med_mult = np.ones(ns)
    disp_mult = np.ones(ns)
    fail_add = np.zeros(ns)
    codes_c = np.array([c["code"] for c in world.carriers])[s_car]
    codes_r = np.array([r["code"] for r in world.regions])[s_reg]
    for tm in _active(W, "transit_modifiers"):
        a, b = _window(cal, N, tm)
        m = (hday >= a) & (hday < b)
        if tm.get("carrier"):
            m &= codes_c == tm["carrier"]
        if tm.get("region"):
            m &= codes_r == tm["region"]
        med_mult[m] *= float(tm.get("median_mult", 1.0))
        disp_mult[m] *= float(tm.get("dispersion_mult", 1.0))
        fail_add[m] += float(tm.get("fail_add", 0.0))
    sigma = np.log(p90 / p50) / 1.2816 * disp_mult
    Tt = p50 * med_mult * np.exp(sigma * s_z)
    k = np.maximum(1, np.ceil(Tt)).astype(np.int64)
    exc = US2[:, S_EXC] < pexc
    k += np.where(exc, 1 + (US2[:, S_EXCD] * 3).astype(np.int64), 0)
    att1 = cal.add_delivery_days(np.minimum(hday, N - 1), k)
    # incidents de transit (blocage régional, ex. intempéries) : tentatives reportées après l'incident
    for ti in _active(W, "transit_incidents"):
        a, b = _window(cal, N, ti)
        m = (codes_r == ti["region"]) & (att1 >= a) & (att1 < b) & (s_hand >= 0)
        extra = (US2[m, S_STORM] * (int(ti.get("extra_days_max", 2)) + 1)).astype(np.int64)
        att1[m] = cal.add_delivery_days(np.full(m.sum(), b - 1), 1 + extra)
        fail_add[m] += float(ti.get("fail_add", 0.0))
    fail = np.clip(fail + fail_add, 0, 0.9)
    f1 = US2[:, S_F1] < fail
    f2 = US2[:, S_F2] < fail * 1.2
    f3 = US2[:, S_F3] < fail * 1.5
    att2 = cal.add_delivery_days(att1, 1)
    att3 = cal.add_delivery_days(att2, 1)
    n_att = np.where(~f1, 1, np.where(~f2, 2, 3))
    delivered = ~(f1 & f2 & f3) & (s_hand >= 0)
    dday = np.where(n_att == 1, att1, np.where(n_att == 2, att2, att3))
    dmin = (8 * 60 + 30 + US2[:, S_D1] * 600).astype(np.int64)
    deliv = np.where(delivered, dday * 1440 + dmin, -1)
    # coût transporteur (tarif contractuel par région + poids + frais de représentation)
    rate = np.zeros(ns)
    perkg = np.zeros(ns)
    refee = np.zeros(ns)
    for ci, c in enumerate(world.carriers):
        m = s_car == ci
        rb = np.array([c["rate_eur"][r["code"]] for r in world.regions])
        rate[m] = rb[s_reg[m]]
        perkg[m] = c["per_kg_eur"]
        refee[m] = c["failed_attempt_eur"]
    wfac = np.r_[np.where(hand2 >= 0, 0.65, 1.0), np.full(len(i2), 0.35)]
    wt = O["weight"][s_order] * wfac
    cost = np.where(s_hand >= 0, rate + perkg * wt + refee * (n_att - 1), 0.0)
    return {
        "order": s_order, "part": s_part, "carrier": s_car, "region": s_reg, "wh": O["wh"][s_order],
        "handover": s_hand, "packed": packed[s_order], "transit_T": Tt, "k": k, "att1": att1, "n_att": n_att,
        "f1": f1, "f2": f2, "f3": f3, "delivered": deliv, "is_delivered": delivered, "cost": cost, "weight": wt,
        "US": US2, "rts": (~delivered) & (s_hand >= 0),
    }


# ---------------------------------------------------------------------------------------------
def _measure(P: dict, world: World, cal: Calendar, O: dict, S: dict, D: dict, n_days: int):
    """Dates de livraison vues par la mesure : première livraison réelle et dernier événement DELIVERED
    (doublons de ré-émission d'un connecteur compris), agrégées par commande (scissions)."""
    W = P["world"]
    n = len(O["day"])
    ur = D["ur"][O["src"]][S["order"]]
    dup = np.zeros(len(S["order"]), dtype=bool)
    dup_ts = np.full(len(S["order"]), -1, dtype=np.int64)
    codes_c = np.array([c["code"] for c in world.carriers])[S["carrier"]]
    for ce in W.get("connector_reemissions", []):
        if not ce.get("enabled", True):
            continue
        a, b = _window(cal, cal.n_days, ce)
        dd = S["delivered"] // 1440
        m = S["is_delivered"] & (codes_c == ce["carrier"]) & (dd >= a) & (dd < b) & (ur[:, R_DUP] < float(ce["rate"]))
        lo, hi = ce.get("delay_days", [1, 4])
        # ré-émission par le traitement de nuit du connecteur, 1 à 4 jours plus tard (entre 3 h et 6 h locales :
        # la date UTC et la date locale coïncident)
        ddays = lo + (ur[:, R_DUPD] * (hi - lo + 1)).astype(np.int64).clip(0, hi - lo)
        tod = 180 + (ur[:, R_DUPI] * 180).astype(np.int64)
        dup |= m
        dup_ts = np.where(m, (dd + ddays) * 1440 + tod, dup_ts)
    S["dup"] = dup
    S["dup_ts"] = dup_ts
    # vérité physique (non censurée) : commande livrée quand toutes ses expéditions le sont
    any_undel = np.zeros(n, dtype=bool)
    np.logical_or.at(any_undel, S["order"], ~S["is_delivered"])
    first_deliv = np.full(n, -1, dtype=np.int64)
    np.maximum.at(first_deliv, S["order"], np.where(S["is_delivered"], S["delivered"], -1))
    first_deliv[any_undel] = -1
    O["first_delivered"] = first_deliv


def _returns(P: dict, world: World, cal: Calendar, O: dict, L: dict, S: dict, D: dict, n_days: int) -> dict:
    W = P["world"]
    ur = D["ur"][O["src"]]
    n = len(O["day"])
    rate = np.array([c.get("return_rate", 0.03) for c in world.categories])[O["first_cat"]]
    rate = rate * np.array([s.get("return_mult", 1.0) for s in world.segments])[O["seg"]]
    dd = np.where(O["first_delivered"] >= 0, O["first_delivered"] // 1440, -1)
    for rm in _active(W, "return_modifiers"):
        a, b = _window(cal, cal.n_days, rm)
        ci = next(i for i, c in enumerate(world.categories) if c["code"] == rm["category"])
        m = (O["first_cat"] == ci) & (dd >= a) & (dd < b)
        rate = np.where(m, rate * float(rm["mult"]), rate)
    ret = (O["first_delivered"] >= 0) & (ur[:, R_RET] < rate) & ~O["cancel"]
    req = O["first_delivered"] + ((2 + ur[:, R_REQ] * 18) * 1440).astype(np.int64)
    recv = req + ((3 + ur[:, R_RECV] * 5) * 1440).astype(np.int64)
    reasons = W.get("return_reasons", ["AUTRE"])
    reason = (ur[:, R_REASON] * len(reasons)).astype(np.int64).clip(0, len(reasons) - 1)
    # la catégorie en défaut fournisseur renvoie surtout des « DEFECTUEUX »
    for rm in _active(W, "return_modifiers"):
        ci = next(i for i, c in enumerate(world.categories) if c["code"] == rm["category"])
        if "reason" in rm:
            a, b = _window(cal, cal.n_days, rm)
            m = ret & (O["first_cat"] == ci) & (dd >= a) & (ur[:, R_REASON] < 0.6)
            reason[m] = reasons.index(rm["reason"])
    O["returned"] = ret
    return {"mask": ret, "req": req, "recv": recv, "reason": reason}
