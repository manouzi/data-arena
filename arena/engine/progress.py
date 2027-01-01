"""Progression : agrégation des preuves de compétences et recommandations déterministes.

Règles (explicites, volontairement simples) — pour chaque compétence :

- on ne considère que les **preuves** enregistrées (``skill_evidence``), jamais l'activité seule ;
- ``niveau_auto`` = moyenne des 3 dernières preuves ``auto`` ; ``niveau_self`` = idem pour ``self`` ;
- statut :
  - ``non_evaluee``     : aucune preuve ;
  - ``maitrisee``       : niveau_auto ≥ 0,75 **et** dernière preuve auto ≥ 0,75 ;
  - ``a_retravailler``  : niveau_auto < 0,5 (ou, sans preuve auto, niveau_self < 0,5) ;
  - ``declaree``        : seulement des preuves ``self`` ≥ 0,5 (jugement personnel, jamais « maîtrisée ») ;
  - ``en_progres``      : les autres cas.
- tendance : différence entre la dernière preuve auto et la précédente (``null`` s'il n'y en a qu'une).

Recommandations : pour chaque compétence ``a_retravailler`` (puis ``non_evaluee`` parmi celles des missions
disponibles), une ressource fixe par compétence (page du portail qui existe réellement, expérience du laboratoire,
mission). Seules les soumissions « evaluated » produisent des preuves ; les entraînements n'en produisent jamais.
"""
from __future__ import annotations

from .content import SKILLS

SKILL_LABELS = {
    "business": "Compréhension métier",
    "sql": "SQL et exploration",
    "data_quality": "Qualité des données",
    "kpi": "Indicateurs (KPI)",
    "investigation": "Démarche d'investigation",
    "root_cause": "Analyse des causes",
    "systems": "Pensée systémique",
    "decision": "Prise de décision",
    "communication": "Communication avec la direction",
    "modeling": "Modélisation",
}

# Pages du portail par compétence, par ordre de préférence : la première page qui existe réellement est proposée
# (``resolve_doc``), jamais un lien mort. Les espaces en cours d'écriture sont listés en tête et prendront le relais
# dès qu'ils seront construits. Chemins relatifs au montage ``/docs``.
RESOURCES = {
    "business": {"docs": ["03-entreprises/comment-fonctionne-une-entreprise-logistique.html", "03-entreprises/index.html"], "lab": None,
                 "action": "Relire la présentation de l'entreprise et ses processus avant d'interroger les données."},
    "sql": {"docs": ["05-data-analysis/index.html", "04-data-engineering/index.html", "03-entreprises/construire-un-kpi.html"], "lab": None,
            "action": "Citer dans chaque affirmation les requêtes du journal qui la prouvent (requêtes réussies sur les tables métier)."},
    "data_quality": {"docs": ["03-entreprises/construire-un-kpi.html", "04-data-engineering/index.html"], "lab": None,
                     "action": "Recalculer un indicateur depuis les tables sources et comparer à la vue officielle."},
    "kpi": {"docs": ["03-entreprises/construire-un-kpi.html", "05-data-analysis/index.html"], "lab": None,
            "action": "Écrire la définition exacte de l'indicateur (numérateur, dénominateur, exclusions) avant de le calculer."},
    "investigation": {"docs": ["05-data-analysis/index.html", "03-entreprises/construire-un-kpi.html"], "lab": None,
                      "action": "Formuler des hypothèses réfutables et en écarter explicitement, preuves à l'appui."},
    "root_cause": {"docs": ["07-systemique/index.html", "03-entreprises/comment-fonctionne-une-entreprise-logistique.html"], "lab": "ecole",
                   "action": "Découper l'écart par périmètre (entrepôt, transporteur, région) et par date de rupture."},
    "systems": {"docs": ["07-systemique/index.html", "04-data-engineering/moteur-de-simulation.html"], "lab": "ecole",
                "action": "Dans le laboratoire, comparer deux scénarios qui ne diffèrent que d'un levier."},
    "decision": {"docs": ["07-systemique/index.html", "04-data-engineering/moteur-de-simulation.html"], "lab": "ecole",
                 "action": "Comparer chaque option à « ne rien faire » et à son coût, pas seulement à son effet principal."},
    "communication": {"docs": ["01-commencer/ce-que-je-vais-apprendre.html", "01-commencer/index.html"], "lab": None,
                      "action": "Réécrire le mémo : conclusion d'abord, trois chiffres, une recommandation, les limites."},
    "modeling": {"docs": ["10-laboratoire/index.html", "04-data-engineering/moteur-de-simulation.html"], "lab": "ecole",
                 "action": "Identifier les hypothèses du modèle du laboratoire et tester leur sensibilité."},
}
DOCS_HOME = "index.html"


def resolve_doc(candidates: list[str], exists) -> str | None:
    """Premier chemin existant (``exists(rel) -> bool``), préfixé de ``/docs/`` ; sinon l'accueil du portail s'il existe."""
    for rel in list(candidates) + [DOCS_HOME]:
        if exists(rel):
            return "/docs/" + rel
    return None



def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 4) if xs else None


def compute_progress(evidence: list[dict], runs: list[dict], missions: list[dict], doc_exists=None) -> dict:
    by_skill: dict[str, list[dict]] = {s: [] for s in SKILLS}
    for e in evidence:
        by_skill.setdefault(e["skill"], []).append(e)
    skills = []
    for sk, evs in by_skill.items():
        auto = [e for e in evs if e["source"] == "auto"]
        selfs = [e for e in evs if e["source"] == "self"]
        lvl_auto = _mean([e["score"] for e in auto[-3:]])
        lvl_self = _mean([e["score"] for e in selfs[-3:]])
        if not evs:
            status = "non_evaluee"
        elif lvl_auto is not None and lvl_auto >= 0.75 and auto[-1]["score"] >= 0.75:
            status = "maitrisee"
        elif (lvl_auto is not None and lvl_auto < 0.5) or (lvl_auto is None and lvl_self is not None and lvl_self < 0.5):
            status = "a_retravailler"
        elif lvl_auto is None:
            status = "declaree"
        else:
            status = "en_progres"
        trend = round(auto[-1]["score"] - auto[-2]["score"], 4) if len(auto) >= 2 else None
        skills.append({
            "skill": sk, "label": SKILL_LABELS.get(sk, sk), "status": status,
            "level_auto": lvl_auto, "level_self": lvl_self, "trend_auto": trend,
            "evidence_count": len(evs),
            "evidence": [{k: e.get(k) for k in ("score", "source", "run_id", "mission_id", "section", "evidence_md", "created_at")} for e in evs],
        })
    recos = []
    order = {"a_retravailler": 0, "non_evaluee": 1}
    mission_skills = {s for m in missions for s in m.get("skills", [])}
    for s in sorted(skills, key=lambda x: (order.get(x["status"], 9), x["level_auto"] if x["level_auto"] is not None else 1)):
        if s["status"] not in order:
            continue
        if s["status"] == "non_evaluee" and s["skill"] not in mission_skills:
            continue
        r = RESOURCES.get(s["skill"], {})
        mission = next((m["id"] for m in missions if s["skill"] in m.get("skills", [])), None)
        recos.append({"skill": s["skill"], "label": s["label"], "reason": "à retravailler" if s["status"] == "a_retravailler" else "pas encore évaluée",
                      "action": r.get("action"), "doc": resolve_doc(r.get("docs", []), doc_exists) if doc_exists else None,
                      "lab_model": r.get("lab"), "lab_url": "/#/labo" if r.get("lab") else None, "mission": mission})
    history = [{"run_id": r["id"], "mission_id": r["mission_id"], "status": r["status"], "mode": r.get("mode"),
                "created_at": r["created_at"], "submitted_at": r["submitted_at"]} for r in runs]
    return {"skills": skills, "recommendations": recos[:5], "history": history,
            "rules_md": (__doc__ or "").split("Règles", 1)[-1].strip()}
