"""Chargement des configurations et application des leviers (``overrides``).

Une configuration = un **profil** (facteur d'échelle du volume) + un **scénario** (fichier JSON qui décrit
le monde et les mécanismes actifs). Le code générique ne connaît que des mécanismes paramétrables ;
c'est le fichier du scénario qui décide lesquels sont actifs, quand, et avec quelle intensité.

Grammaire des leviers (décrite dans le scénario, section ``levers``) :
``{"id", "label", "type", "default", "min"/"max"/"options", "unit", "cost_model", "effective_from",
   "apply": [{"op": "set"|"append", "path": "...", "value": <valeur | "$value" | "@effective">}]}``

- ``$value`` est remplacé par la valeur choisie pour le levier ;
- ``@effective`` (ou ``@effective+N``) par la date d'effet du levier (+ N jours) ;
- un chemin ``a.b[ID].c`` sélectionne dans une liste l'élément dont ``id`` ou ``code`` vaut ``ID``,
  ``[3]`` sélectionne par position.

Clés spéciales de ``overrides`` :
- ``_effective_from`` : date d'effet par défaut des leviers (sinon celle du scénario, sinon le début) ;
- ``_disable_causes`` : liste d'identifiants de causes à neutraliser (vérité, contrefactuels) ;
- ``_disable_mechanisms`` : liste de mécanismes à neutraliser (fausses pistes, labo).
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_SCENARIOS = Path(__file__).resolve().parent / "scenarios"
SEALED_SCENARIOS = ROOT / "sealed" / "scenarios"

PROFILES = {
    "demo": 0.15,
    "normal": 1.0,
    "avance": 3.0,
    "volumineux": 10.0,
}


@dataclass
class Config:
    profile: str
    scale: float
    scenario: str
    params: dict
    source: str
    meta: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Empreinte courte de la configuration (sert de clé de cache)."""
        h = hashlib.sha256(json.dumps(self.params, sort_keys=True, default=str).encode())
        h.update(f"{self.profile}:{self.scale}".encode())
        return h.hexdigest()[:16]


def scenario_path(scenario: str) -> Path:
    for base in (PUBLIC_SCENARIOS, SEALED_SCENARIOS):
        p = base / f"{scenario}.json"
        if p.exists():
            return p
    raise FileNotFoundError(f"scénario introuvable : {scenario}")


def load_config(profile: str = "demo", scenario: str = "orvane-otd", scale: float | None = None) -> Config:
    if profile not in PROFILES and scale is None:
        raise ValueError(f"profil inconnu : {profile} (attendus : {', '.join(PROFILES)})")
    p = scenario_path(scenario)
    params = json.loads(p.read_text(encoding="utf-8"))
    return Config(profile=profile, scale=float(scale if scale is not None else PROFILES[profile]),
                  scenario=scenario, params=params, source=str(p.relative_to(ROOT)))


# ---------------------------------------------------------------------------------------------
# chemins dans l'arbre de paramètres
_TOKEN = re.compile(r"([^.\[\]]+)|\[([^\]]+)\]")


def _tokens(path: str) -> list:
    out = []
    for name, sel in _TOKEN.findall(path):
        out.append(("k", name) if name else ("s", sel))
    return out


def _select(lst: list, sel: str):
    if sel.lstrip("-").isdigit():
        return int(sel)
    for i, it in enumerate(lst):
        if isinstance(it, dict) and (it.get("id") == sel or it.get("code") == sel):
            return i
    raise KeyError(f"élément [{sel}] introuvable")


def get_path(tree, path: str):
    cur = tree
    for kind, t in _tokens(path):
        cur = cur[t] if kind == "k" else cur[_select(cur, t)]
    return cur


def set_path(tree, path: str, value, op: str = "set"):
    toks = _tokens(path)
    cur = tree
    for kind, t in toks[:-1]:
        if kind == "k":
            cur = cur.setdefault(t, {}) if isinstance(cur, dict) else cur[t]
        else:
            cur = cur[_select(cur, t)]
    kind, t = toks[-1]
    key = t if kind == "k" else _select(cur, t)
    if op == "set":
        cur[key] = value
    elif op == "append":
        if kind == "k":
            cur.setdefault(key, []).append(value)
        else:
            cur[key].append(value)
    elif op == "mul":
        cur[key] = cur[key] * value
    elif op == "add":
        cur[key] = cur[key] + value
    elif op == "sub":
        cur[key] = cur[key] - value
    else:
        raise ValueError(op)


def _shift_date(s: str, days: int) -> str:
    return (dt.date.fromisoformat(s) + dt.timedelta(days=days)).isoformat()


def _subst(v, value, eff: str):
    if isinstance(v, str):
        if v == "$value":
            return value
        m = re.fullmatch(r"@effective([+-]\d+)?", v)
        if m:
            return _shift_date(eff, int(m.group(1) or 0))
        return v
    if isinstance(v, list):
        return [_subst(x, value, eff) for x in v]
    if isinstance(v, dict):
        return {k: _subst(x, value, eff) for k, x in v.items()}
    return v


def resolve(cfg: Config, overrides: dict | None, sim_start: str) -> dict:
    """Renvoie l'arbre de paramètres effectif après neutralisations et leviers."""
    P = copy.deepcopy(cfg.params)
    ov = dict(overrides or {})
    causes = {c["id"]: c for c in P.get("causes", [])}
    for cid in ov.pop("_disable_causes", []) or []:
        for a in causes[cid].get("neutralize", []):
            set_path(P, a["path"], a["value"], a.get("op", "set"))
    mechs = {m["id"]: m for m in P.get("red_herrings", []) + P.get("mechanisms", [])}
    for mid in ov.pop("_disable_mechanisms", []) or []:
        for a in mechs[mid].get("neutralize", []):
            set_path(P, a["path"], a["value"], a.get("op", "set"))
    eff_default = ov.pop("_effective_from", None) or P.get("decision_effective_from") or sim_start
    levers = {lv["id"]: lv for lv in P.get("levers", [])}
    for lid, value in ov.items():
        if lid not in levers:
            raise KeyError(f"levier inconnu : {lid}")
        lv = levers[lid]
        if value is None or value == lv.get("default") and not lv.get("apply_default", False):
            continue
        eff = eff_default
        delay = int(lv.get("delay_days", 0))
        eff = _shift_date(eff, delay)
        for a in lv.get("apply", []):
            set_path(P, a["path"], _subst(a.get("value", "$value"), value, eff), a.get("op", "set"))
    return P


def levers(cfg: Config) -> list[dict]:
    """Liste publique des leviers (sans les chemins internes)."""
    out = []
    for lv in cfg.params.get("levers", []):
        out.append({k: v for k, v in lv.items() if k not in ("apply",)})
    return out
