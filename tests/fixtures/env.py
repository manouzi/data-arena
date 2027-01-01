"""Fabrique un environnement isolé (racine temporaire) : contenu, scellé, données et état de test."""
from __future__ import annotations

import shutil
from pathlib import Path

from arena.engine.config import Settings

FIX = Path(__file__).resolve().parent
PROFILE = "test"
CANARIES = ["CANARI-GRILLE", "CANARI-INDICE-1", "CANARI-INDICE-2", "CANARI-INDICE-3", "CANARI-CORRIGE", "CANARI-VUE2", "CANARI-VERITE"]

_DB_CACHE: dict[str, Path] = {}


def shared_db(cache_dir: Path) -> Path:
    from build_db import build
    key = str(cache_dir)
    if key not in _DB_CACHE:
        _DB_CACHE[key] = build(cache_dir / "arena.duckdb")
    return _DB_CACHE[key]


def make_settings(root: Path, db_cache: Path, **overrides) -> Settings:
    root = Path(root)
    shutil.copytree(FIX / "content", root / "content")
    shutil.copytree(FIX / "sealed", root / "sealed")
    data = root / "data" / PROFILE
    data.mkdir(parents=True)
    shutil.copy(shared_db(db_cache), data / "arena.duckdb")
    shutil.copy(FIX / "truth.json", data / "truth.json")
    (root / "web" / "app").mkdir(parents=True)
    (root / "web" / "app" / "index.html").write_text("<!DOCTYPE html><title>app test</title>", encoding="utf-8")
    (root / "docs" / "portal" / "site").mkdir(parents=True)
    (root / "docs" / "portal" / "site" / "index.html").write_text("<!DOCTYPE html><title>portail test</title>", encoding="utf-8")
    kw = dict(root=root, profile=PROFILE, data_dir=root / "data", var_dir=root / "var", content_dir=root / "content",
              sealed_dir=root / "sealed", web_dir=root / "web", docs_site_dir=root / "docs" / "portal" / "site")
    kw.update(overrides)
    return Settings(**kw)


LONG_JUSTIF = ("Nous retenons ces décisions parce que la baisse se concentre sur un entrepôt et un transporteur précis ; "
               "chaque levier traite une cause chiffrée, le coût mensuel reste sous l'enveloppe, et nous suivrons "
               "l'indicateur corrigé chaque semaine pour vérifier l'effet attendu avant d'étendre la mesure aux autres sites du réseau.")
LONG_MEMO = ("Constat : l'indicateur officiel affiche une baisse de 5 % entre janvier et mai, et le service réellement vécu par les "
             "clients baisse davantage, parce que la définition officielle retient le premier événement de livraison. Causes : "
             "une capacité insuffisante dans un entrepôt depuis février et un transporteur en difficulté dans une région. "
             "Décisions : renforcer l'équipe de l'entrepôt et réallouer une partie des volumes, pour un coût de 25 000 € par mois. "
             "Incertitude : l'effet exact reste à confirmer sur deux mois ; nous suivrons l'indicateur corrigé chaque semaine.")


def complete_deliverable(**over) -> dict:
    """Livrable minimal accepté par POST submit (règles de complétude publiques)."""
    d = {"kpi": {"official_value_check": 91.2, "corrected_value": 86.1, "definition_md": "premier événement, mois de livraison"},
         "causes": [{"category": "capacite", "scope": {"warehouse": "WH-A"}, "start_month": "2026-02", "impact_pts": 3},
                    {"category": "transport", "scope": {"carrier": "CAR-X"}, "start_month": "2026-03", "impact_pts": 2}],
         "decisions": {"selected": ["D1"], "justification_md": LONG_JUSTIF},
         "memo_md": LONG_MEMO}
    d.update(over)
    return d
