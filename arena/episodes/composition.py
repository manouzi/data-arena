"""(e) « Effet de composition » : chaque segment s'améliore (ou se dégrade) et le taux global fait l'inverse.

Domaine : un organisme de formation fictif et le taux de réussite à sa certification, par parcours de candidats.
Données générées : une ligne par candidat (session, parcours, centre d'examen, réussite). Les effectifs par cellule sont fixés
exactement à partir des paramètres tirés, puis les lignes sont mélangées. Deux questions possibles :

- ``mix_constant`` : taux global de la seconde période **si la répartition par segment était restée celle de la première** ;
- ``effet_structure`` : part de la variation globale due au **changement de composition**, avec la convention publiée
  (effet de taux = Σ w₁ (r₂ − r₁), effet de structure = Σ (w₂ − w₁) r₂, la somme des deux = variation globale).
"""
from __future__ import annotations

from .base import Instance, Table, fr, rng_for, schema_of

TYPE = "composition"
SEGMENTS = ["Formation initiale", "Reconversion", "Alternance"]
PERIODS = [("Session de printemps 2025", "Session de printemps 2026"), ("Session d'automne 2025", "Session d'automne 2026"), ("Session de printemps 2026", "Session d'automne 2026")]
REGIONS = ["Bordeaux", "Dijon", "Grenoble", "Rouen"]


def _draw(r, n_seg: int, direction: str) -> dict:
    segs = SEGMENTS[:n_seg]
    hi, lo = r.uniform(94, 97.5), r.uniform(74, 84)
    rates1 = [hi, lo] + ([r.uniform(86, 91)] if n_seg == 3 else [])
    sign = 1 if direction == "paradoxe" else -1
    rates2 = [x + sign * r.uniform(0.8, 2.5) for x in rates1]
    w_lo1 = r.uniform(0.18, 0.3)
    w_lo2 = r.uniform(0.5, 0.65)
    if direction == "inverse":
        w_lo1, w_lo2 = w_lo2, w_lo1
    def weights(wlo):
        if n_seg == 2:
            return [1 - wlo, wlo]
        w3 = r.uniform(0.1, 0.18)
        return [1 - wlo - w3, wlo, w3]
    return {"segments": segs, "rates": [rates1, rates2], "weights": [weights(w_lo1), weights(w_lo2)],
            "n": [r.randint(2400, 4200), r.randint(2400, 4200)]}


def cells(p: dict) -> dict:
    """Effectifs exacts par (période, segment) : n candidats, k reçus."""
    out = {}
    for t in range(2):
        for i, s in enumerate(p["segments"]):
            n = round(p["n"][t] * p["weights"][t][i])
            out[(t, s)] = (n, round(n * p["rates"][t][i] / 100))
    return out


def reference(c: dict, segments: list[str]) -> dict:
    """Calcul de référence à partir des effectifs (taux, poids, décomposition)."""
    N = [sum(c[(t, s)][0] for s in segments) for t in range(2)]
    r = {(t, s): 100.0 * c[(t, s)][1] / c[(t, s)][0] for t in range(2) for s in segments}
    w = {(t, s): c[(t, s)][0] / N[t] for t in range(2) for s in segments}
    g = [sum(c[(t, s)][1] for s in segments) / N[t] * 100 for t in range(2)]
    mix_const = sum(w[(0, s)] * r[(1, s)] for s in segments)
    rate_eff = sum(w[(0, s)] * (r[(1, s)] - r[(0, s)]) for s in segments)
    struct_eff = sum((w[(1, s)] - w[(0, s)]) * r[(1, s)] for s in segments)
    return {"global": g, "rates": r, "weights": w, "mix_constant": mix_const, "rate_effect": rate_eff, "structure_effect": struct_eff}


def generate(seed: int) -> Instance:
    r = rng_for(TYPE, seed)
    n_seg = r.choice([2, 2, 3])
    direction = r.choice(["paradoxe", "paradoxe", "inverse"])
    variant = r.choice(["mix_constant", "effet_structure"])
    p1, p2 = r.choice(PERIODS)
    for _ in range(30):
        p = _draw(r, n_seg, direction)
        c = cells(p)
        ref = reference(c, p["segments"])
        sign = 1 if direction == "paradoxe" else -1
        seg_ok = all(sign * (ref["rates"][(1, s)] - ref["rates"][(0, s)]) >= 0.6 for s in p["segments"])
        glob = ref["global"][1] - ref["global"][0]
        if seg_ok and -sign * glob >= 0.8:
            break
    else:  # pragma: no cover
        raise RuntimeError("composition : aucun tirage conforme")
    rows = []
    k = 0
    for (t, s), (n, ok) in c.items():
        flags = [True] * ok + [False] * (n - ok)
        for f in flags:
            k += 1
            rows.append([(p1, p2)[t], s, r.choice(REGIONS), f])
    r.shuffle(rows)
    rows = [(f"CA-{i + 1:05d}", *row) for i, row in enumerate(rows)]
    tables = {"candidats": Table(
        f"Candidats présentés à la certification sur deux sessions ({p1}, {p2}), une ligne par candidat.",
        [("candidat_id", "VARCHAR", "Identifiant anonymisé du candidat"),
         ("periode", "VARCHAR", f"Session d'examen : « {p1} » ou « {p2} »"),
         ("parcours", "VARCHAR", "Parcours du candidat : " + ", ".join(p["segments"])),
         ("centre", "VARCHAR", "Centre d'examen"),
         ("reussi", "BOOLEAN", "Certification obtenue à cette session")],
        rows)}
    g1, g2 = ref["global"]
    if variant == "mix_constant":
        answer = round(ref["mix_constant"], 2)
        ask = (f"calculez le **taux de réussite global de {p2} si la répartition des candidats entre parcours était restée celle "
               f"de {p1}** (taux de chaque parcours en {p2}, pondérés par les parts de {p1}), en %.")
        qlabel, unit = f"Taux global de {p2} à composition de {p1}", "%"
    else:
        answer = round(ref["structure_effect"], 2)
        ask = (f"décomposez la variation du taux global entre {p1} et {p2} selon la convention ci-dessous et donnez l'**effet de "
               "structure**, en points (négatif s'il fait baisser le taux).\n\n"
               "> Convention : effet de taux = Σ w₁ × (r₂ − r₁) ; effet de structure = Σ (w₂ − w₁) × r₂, où w est la part d'un "
               "parcours parmi les candidats de la session et r son taux de réussite. La somme des deux est exactement la variation globale.")
        qlabel, unit = "Effet de structure", "points"
    trend = "baisse" if g2 < g1 else "hausse"
    prompt = (
        f"Le taux de réussite global à la certification de l'organisme est passé de **{fr(g1, 2)} %** ({p1}) à **{fr(g2, 2)} %** ({p2}) : "
        f"une {trend} de {fr(abs(g2 - g1), 2)} point{'s' if abs(g2 - g1) >= 2 else ''}. "
        + ("Le conseil d'administration en conclut que « la pédagogie se dégrade » et demande un plan d'action. "
           if trend == "baisse" else
           "Le directeur pédagogique présente ce résultat comme le fruit de sa réforme des cours. ")
        + "Avant la réunion, vous interrogez la table `candidats` de l'instance.\n\n"
        f"**Votre tâche** : {ask}"
    )
    seg_lines = "\n".join(
        f"| {s} | {fr(ref['weights'][(0, s)] * 100, 1)} % | {fr(ref['rates'][(0, s)], 2)} % | {fr(ref['weights'][(1, s)] * 100, 1)} % | {fr(ref['rates'][(1, s)], 2)} % |"
        for s in p["segments"])
    explanation = (
        f"**Réponse : {fr(answer, 2)} {'%' if unit == '%' else 'points'}.**\n\n"
        f"| parcours | part {p1} | taux {p1} | part {p2} | taux {p2} |\n|---|---|---|---|---|\n{seg_lines}\n\n"
        + (f"Chaque parcours s'est **amélioré**, mais la part du parcours qui réussit le moins a fortement augmenté : le taux global baisse "
           "alors que rien ne s'est dégradé à l'intérieur d'un parcours. C'est un **effet de composition** (paradoxe de Simpson)."
           if direction == "paradoxe" else
           "Chaque parcours s'est **dégradé**, mais la part du parcours qui réussit le mieux a augmenté : le taux global monte alors que la "
           "réussite baisse partout. Une réforme pédagogique ne peut pas revendiquer ce résultat.")
        + f"\n\n- Taux de {p2} à composition de {p1} : **{fr(ref['mix_constant'], 2)} %**\n"
        f"- Effet de taux : **{fr(ref['rate_effect'], 2)} pt** ; effet de structure : **{fr(ref['structure_effect'], 2)} pt** ; "
        f"somme : {fr(ref['rate_effect'] + ref['structure_effect'], 2)} pt = variation globale ({fr(g2 - g1, 2)} pt).\n\n"
        "Requête utile :\n\n```sql\nSELECT periode, parcours, COUNT(*) AS n,\n       100.0 * AVG(CASE WHEN reussi THEN 1 ELSE 0 END) AS taux\n"
        "FROM candidats\nGROUP BY periode, parcours\nORDER BY periode, parcours;\n```\n\n"
        "**Méthode transférable** : avant d'interpréter la variation d'un taux global, regardez-le **par segment** (ici, par parcours) et regardez la "
        "**répartition**. Une décomposition en effet de taux et effet de structure dépend d'une convention (ici, poids de la première "
        "session) : annoncez-la, car une autre convention donne des parts un peu différentes."
    )
    transfer = ("Quel taux global suivez-vous (conversion, satisfaction, réussite, taux d'erreur) dont la **composition** peut changer "
                "d'un mois à l'autre (nouveaux clients, nouveau canal, saison) ? Comment sauriez-vous si sa variation vient de la "
                "performance ou de la composition ?")
    return Instance(
        type=TYPE, seed=seed, title="Le taux global dit-il la vérité ?", prompt_md=prompt,
        question={"kind": "numeric", "label": qlabel, "unit": unit, "tolerance": 0.15, "tolerance_kind": "abs", "placeholder": "ex. 92,40" if unit == "%" else "ex. -1,25",
                  "min": 0.0 if unit == "%" else -100.0, "max": 100.0},
        answer=answer, explanation_md=explanation,
        concept={"label": "Construire un KPI (effet de composition)", "href": "/docs/03-entreprises/construire-un-kpi.html"},
        transfer_question_md=transfer,
        data={"kind": "sql", "tables": schema_of(tables),
              "starter_sql": "SELECT periode, COUNT(*) AS candidats,\n       100.0 * AVG(CASE WHEN reussi THEN 1 ELSE 0 END) AS taux_global\nFROM candidats\nGROUP BY periode\nORDER BY periode;"},
        meta={"variant": variant, "direction": direction, "segments": p["segments"], "periods": [p1, p2], "global": [g1, g2],
              "mix_constant": ref["mix_constant"], "rate_effect": ref["rate_effect"], "structure_effect": ref["structure_effect"]},
        tables=tables,
    )
