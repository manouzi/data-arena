"""Enquêtes éclair : épisodes courts générés, vérifiables automatiquement, avec retour immédiat.

Chaque type a un générateur ``generate(seed) -> Instance`` déterministe : même type et même graine, même instance.
Les paramètres et les défauts sont tirés au sort à partir de la graine : personne ne connaît la réponse d'une
instance avant de la générer. Le service (``service.py``) enregistre les instances, sert le bac à sable SQL de
chaque instance, vérifie les réponses et calcule la calibration.
"""
from __future__ import annotations

from . import composition, confusion, goulot, kpi, little, predire
from .base import CONFIDENCE_LEVELS, EpisodeError, Instance

TYPES: list[dict] = [
    {"id": kpi.TYPE, "label": "KPI douteux", "duration_min": 20, "needs": "sql",
     "summary": "La requête d'un tableau de bord s'écarte de la définition validée. Trouvez l'écart, recalculez la valeur juste en SQL.",
     "skills": ["kpi", "sql", "data_quality"], "module": kpi,
     "concept": {"label": "Construire un KPI", "href": "/docs/03-entreprises/construire-un-kpi.html"}},
    {"id": goulot.TYPE, "label": "Où est le goulot ?", "duration_min": 12, "needs": "series",
     "summary": "Huit semaines de séries d'un réseau de deux entrepôts. Désignez l'étape qui contraint le système.",
     "skills": ["systems", "investigation"], "module": goulot,
     "concept": {"label": "Goulots et saturation", "href": "/docs/07-systemique/goulots-et-saturation.html"}},
    {"id": little.TYPE, "label": "Loi de Little", "duration_min": 10, "needs": "series",
     "summary": "En-cours, débit, temps de séjour : déduisez la grandeur manquante sans tomber dans le piège des unités ou de la fenêtre.",
     "skills": ["systems", "modeling"], "module": little,
     "concept": {"label": "Stocks et flux", "href": "/docs/07-systemique/stocks-et-flux.html"}},
    {"id": predire.TYPE, "label": "Prédire puis simuler", "duration_min": 10, "needs": "series",
     "summary": "Une décision, un indicateur : pariez sur le sens et l'ordre de grandeur de l'effet, puis le moteur école rejoue la période.",
     "skills": ["systems", "decision"], "module": predire,
     "concept": {"label": "Goulots et saturation", "href": "/docs/07-systemique/goulots-et-saturation.html"}},
    {"id": composition.TYPE, "label": "Effet de composition", "duration_min": 15, "needs": "sql",
     "summary": "Tous les segments s'améliorent et le taux global baisse (ou l'inverse). Expliquez et chiffrez en SQL.",
     "skills": ["kpi", "sql", "root_cause"], "module": composition,
     "concept": {"label": "Construire un KPI", "href": "/docs/03-entreprises/construire-un-kpi.html"}},
    {"id": confusion.TYPE, "label": "Corrélation ou causalité ?", "duration_min": 15, "needs": "sql",
     "summary": "Une formation semble réduire les erreurs. Cherchez le facteur confondant et estimez l'effet à situation comparable.",
     "skills": ["root_cause", "sql", "investigation"], "module": confusion,
     "concept": {"label": "Corrélation, causalité et facteur confondant", "href": "/docs/05-data-analysis/calibration-et-enquetes-eclair.html#correlation-causalite"}},
]
BY_ID = {t["id"]: t for t in TYPES}


def public_types() -> list[dict]:
    return [{k: v for k, v in t.items() if k != "module"} for t in TYPES]


def generate(type_id: str, seed: int) -> Instance:
    if type_id not in BY_ID:
        raise EpisodeError(f"Type d'épisode inconnu : {type_id}")
    return BY_ID[type_id]["module"].generate(int(seed))


__all__ = ["TYPES", "BY_ID", "CONFIDENCE_LEVELS", "EpisodeError", "Instance", "generate", "public_types"]
