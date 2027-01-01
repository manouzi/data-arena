"""Lecture de la vérité scellée ``data/<profil>/truth.json`` et substitution ``{{truth.xxx}}``.

Chemins pointés : ``{{truth.kpi.definitions.officielle.monthly.2026-05}}``. Dans une liste d'objets,
un segment peut être un indice (``causes.0``) ou un identifiant (``causes.C1`` sélectionne l'objet dont
``id == "C1"``). Sélecteur ``causes[id=C1]`` accepté. Filtres facultatifs, cumulables : ``|abs``, ``|pct`` (fraction → %), ``|1`` / ``|0`` / ``|2`` (décimales),
``|int``, ``|raw``. Nombres formatés à la française (virgule décimale).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_MISSING = object()
_TPL = re.compile(r"\{\{\s*truth\.([^}|\s]+)\s*((?:\|\s*\w+\s*)*)\}\}")


def load_truth(path: Path) -> dict | None:
    p = Path(path)
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


_SEL = re.compile(r"^([^\[\]]+)\[id=([^\]]+)\]$")


def _segments(path: str) -> list[str]:
    """``causes[id=X].contribution_pts.2026-05`` → ``["causes", "X", "contribution_pts", "2026-05"]``."""
    out: list[str] = []
    for seg in path.split("."):
        m = _SEL.match(seg)
        if m:
            out += [m.group(1), m.group(2)]
        elif seg:
            out.append(seg)
    return out


def get_path(data: Any, path: str, default: Any = None) -> Any:
    cur = data
    for seg in _segments(path):
        if isinstance(cur, dict):
            if seg in cur:
                cur = cur[seg]
                continue
            return default
        if isinstance(cur, list):
            if seg.isdigit() and int(seg) < len(cur):
                cur = cur[int(seg)]
                continue
            match = [x for x in cur if isinstance(x, dict) and str(x.get("id")) == seg]
            if match:
                cur = match[0]
                continue
        return default
    return cur


def fr_number(v: float, decimals: int = 1) -> str:
    s = f"{v:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return s


def format_value(v: Any, filt: str | None = None) -> str:
    if filt == "raw":
        return json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, (int, float)):
        if filt == "pct":
            return fr_number(v * 100 if abs(v) <= 1.0 else v, 1) + " %"
        if filt == "int":
            return fr_number(round(v), 0)
        if filt and filt.isdigit():
            return fr_number(float(v), int(filt))
        return fr_number(float(v), 1) if isinstance(v, float) else fr_number(v, 0)
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def render(template: str, truth: dict | None) -> str:
    def _sub(m: re.Match) -> str:
        path = m.group(1)
        filters = [f.strip() for f in (m.group(2) or "").split("|") if f.strip()]
        val = get_path(truth or {}, path, _MISSING)
        if val is _MISSING:
            return f"[valeur indisponible : truth.{path}]"
        if "abs" in filters and isinstance(val, (int, float)) and not isinstance(val, bool):
            val = abs(val)
        rest = [f for f in filters if f != "abs"]
        return format_value(val, rest[-1] if rest else None)

    return _TPL.sub(_sub, template)


_SINGLES = re.compile(r"truth\.decisions\.singles\.([A-Za-z0-9_-]+)\.")


def complete_decision_truth(truth: dict | None, template: str | None, evaluate) -> dict:
    """Vérité des décisions calculée à la demande (``truth.decisions.mode`` = « à la demande ») : les marqueurs
    ``truth.decisions.singles.<D>.…`` du corrigé sont résolus en appelant ``evaluate([D])`` (contrefactuel du moteur,
    cache disque d'``arena.sim``). Renvoie une copie enrichie ; une décision dont le calcul échoue reste absente."""
    truth = dict(truth or {})
    ids = sorted(set(_SINGLES.findall(template or "")))
    dec = dict(truth.get("decisions") or {})
    singles = dict(dec.get("singles") or {})
    missing = [d for d in ids if d not in singles]
    if not missing or evaluate is None:
        return truth
    for d in missing:
        try:
            res = evaluate([d])
        except Exception:  # moteur absent ou erreur : le marqueur restera « valeur indisponible »
            continue
        if isinstance(res, dict):
            singles[d] = res
    dec["singles"] = singles
    truth["decisions"] = dec
    return truth
