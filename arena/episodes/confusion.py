"""(f) « Corrélation n'est pas causalité » : dans un cabinet comptable fictif, une formation semble réduire les erreurs
de saisie des factures ; un facteur confondant (ancienneté ou agence) explique l'essentiel de l'écart.

Données générées à effet connu : dans chaque strate du facteur confondant, le taux d'erreur des collaborateurs formés
diffère de celui des non formés d'exactement ``effet`` points (aux arrondis près). Le facteur confondant agit à la fois
sur la probabilité d'être formé et sur le taux d'erreur. La comparaison brute « formés contre non formés » est donc
biaisée ; la comparaison **à strate égale** retrouve l'effet.
"""
from __future__ import annotations

from .base import Instance, Table, fr, rng_for, schema_of

TYPE = "confusion"
BANDS = ["moins d'un an", "1 à 3 ans", "plus de 3 ans"]
SITES = ["Agence historique", "Agence numérique"]


def _draw(r, variant: str) -> dict:
    strata = BANDS if variant == "anciennete" else SITES
    if variant == "anciennete":
        share = sorted([r.uniform(0.08, 0.2), r.uniform(0.35, 0.5), r.uniform(0.65, 0.85)])
        base = sorted([r.uniform(3.8, 5.2), r.uniform(2.2, 3.0), r.uniform(1.0, 1.6)], reverse=True)
        n = [r.randint(45, 70), r.randint(45, 70), r.randint(40, 60)]
    else:
        share = [r.uniform(0.1, 0.25), r.uniform(0.6, 0.8)]
        base = [r.uniform(3.5, 4.8), r.uniform(1.0, 1.8)]
        n = [r.randint(70, 100), r.randint(60, 90)]
    effect = round(r.uniform(-0.9, 0.35), 2)
    return {"strata": strata, "share": share, "base": base, "n": n, "effect": effect}


def build_rows(r, p: dict, variant: str) -> list[tuple]:
    rows = []
    pid = 0
    for i, s in enumerate(p["strata"]):
        n_tr = round(p["n"][i] * p["share"][i])
        for trained, count in ((True, n_tr), (False, p["n"][i] - n_tr)):
            people = []
            for _ in range(count):
                pid += 1
                years = ((r.uniform(0.1, 0.95) if i == 0 else r.uniform(1.0, 2.95) if i == 1 else r.uniform(3.0, 12.0))
                         if variant == "anciennete" else r.uniform(0.2, 10.0))
                site = (r.choice(SITES) if variant == "anciennete" else s)
                people.append([f"P-{pid:04d}", site, round(years, 1), trained, r.randint(1800, 6500)])
            lines = sum(x[4] for x in people)
            rate = p["base"][i] + (p["effect"] if trained else 0.0)
            errors_total = round(lines * rate / 100)
            # répartition exacte des erreurs de la cellule entre les personnes (proportionnelle aux factures, reste au hasard)
            alloc = [int(errors_total * x[4] / lines) for x in people]
            rest = errors_total - sum(alloc)
            for j in r.sample(range(len(people)), rest):
                alloc[j] += 1
            for x, e in zip(people, alloc):
                rows.append((x[0], x[1], x[2], (s if variant == "anciennete" else _band(x[2])), x[3], x[4], e))
    r.shuffle(rows)
    return rows


def _band(years: float) -> str:
    return BANDS[0] if years < 1 else BANDS[1] if years < 3 else BANDS[2]


def reference(rows: list[tuple], variant: str) -> dict:
    """Estimations de référence : écart brut et écart à strate égale (pondéré par les factures de chaque strate)."""
    key = (lambda x: x[3]) if variant == "anciennete" else (lambda x: x[1])
    agg: dict = {}
    for x in rows:
        k = (key(x), x[4])
        n, e = agg.get(k, (0, 0))
        agg[k] = (n + x[5], e + x[6])
    def rate(n, e):
        return 100.0 * e / n
    tot = {t: (sum(v[0] for k, v in agg.items() if k[1] == t), sum(v[1] for k, v in agg.items() if k[1] == t)) for t in (True, False)}
    naive = rate(*tot[True]) - rate(*tot[False])
    strata = sorted({k[0] for k in agg})
    diffs, weights = {}, {}
    for s in strata:
        diffs[s] = rate(*agg[(s, True)]) - rate(*agg[(s, False)])
        weights[s] = agg[(s, True)][0] + agg[(s, False)][0]
    adj = sum(diffs[s] * weights[s] for s in strata) / sum(weights.values())
    return {"naive": naive, "adjusted": adj, "diffs": diffs, "rates": {f"{k[0]}|{k[1]}": rate(*v) for k, v in agg.items()}}


def generate(seed: int) -> Instance:
    r = rng_for(TYPE, seed)
    variant = r.choice(["anciennete", "site"])
    for _ in range(30):
        p = _draw(r, variant)
        rows = build_rows(r, p, variant)
        ref = reference(rows, variant)
        if abs(ref["naive"] - ref["adjusted"]) >= 1.0 and max(abs(d - ref["adjusted"]) for d in ref["diffs"].values()) <= 0.1:
            break
    else:  # pragma: no cover
        raise RuntimeError("confusion : aucun tirage conforme")
    tables = {"collaborateurs": Table(
        "Collaborateurs du cabinet sur le dernier trimestre : formation « saisie et contrôle » reçue ou non, volume et erreurs.",
        [("collaborateur_id", "VARCHAR", "Identifiant anonymisé"),
         ("agence", "VARCHAR", "Agence d'affectation : " + " ou ".join(SITES)),
         ("anciennete_ans", "DOUBLE", "Ancienneté dans le poste, en années"),
         ("tranche_anciennete", "VARCHAR", "Tranche d'ancienneté : " + ", ".join(BANDS)),
         ("formation_recue", "BOOLEAN", "A reçu la formation au cours de l'année (inscription volontaire, proposée en priorité dans certaines agences)"),
         ("factures_saisies", "INTEGER", "Factures saisies sur le trimestre"),
         ("erreurs", "INTEGER", "Erreurs de saisie relevées en contrôle (montant, compte, TVA) sur le trimestre")],
        rows)}
    factor = "tranche d'ancienneté" if variant == "anciennete" else "agence"
    the_factor = "la **tranche d'ancienneté**" if variant == "anciennete" else "l'**agence**"
    answer = round(ref["adjusted"], 2) + 0.0  # pas de « -0,0 »
    prompt = (
        "Dans un cabinet comptable, la responsable formation présente un bilan : « Les collaborateurs formés font "
        f"**{fr(abs(ref['naive']), 2)} point{'s' if abs(ref['naive']) >= 2 else ''} d'erreur en {'moins' if ref['naive'] < 0 else 'plus'}** "
        "que les autres (erreurs pour 100 factures saisies). Généralisons la formation à tous. »\n\n"
        "La table `collaborateurs` de l'instance contient, pour chaque collaborateur, son agence, son ancienneté, s'il a reçu la "
        "formation, ses factures saisies et ses erreurs. La formation était volontaire.\n\n"
        "**Votre tâche** : estimez l'effet de la formation sur le taux d'erreur **à situation comparable**, en points pour 100 factures "
        "(négatif si la formation réduit les erreurs). Convention : comparez formés et non formés **à l'intérieur de chaque strate** "
        "du facteur qui vous semble fausser la comparaison, puis faites la moyenne des écarts pondérée par les factures de chaque strate."
    )
    diffs = "\n".join(f"| {s} | {fr(ref['rates'][f'{s}|True'], 2)} | {fr(ref['rates'][f'{s}|False'], 2)} | {fr(d, 2)} |"
                      for s, d in ref["diffs"].items())
    explanation = (
        f"**Réponse : {fr(answer, 2)} point{'s' if abs(answer) >= 2 else ''}** pour 100 factures (écart brut présenté : {fr(ref['naive'], 2)}).\n\n"
        f"Le facteur confondant est {the_factor} : il influence **à la fois** la probabilité d'avoir reçu la formation et le taux "
        + ("d'erreur. Les collaborateurs anciens se forment plus volontiers et font moins d'erreurs, avec ou sans formation."
           if variant == "anciennete" else
           "d'erreur. L'agence numérique a proposé la formation en priorité, et ses collaborateurs font moins d'erreurs grâce aux contrôles automatiques de son logiciel.")
        + f"\n\n| {factor} | taux formés | taux non formés | écart |\n|---|---|---|---|\n{diffs}\n\n"
        "À strate égale, l'écart est petit (voire nul ou de signe contraire) : l'essentiel de l'écart brut venait de **qui** se forme, "
        "pas de **ce que** la formation change.\n\n"
        "Requête utile :\n\n```sql\nSELECT " + ("tranche_anciennete" if variant == "anciennete" else "agence") +
        ", formation_recue,\n       SUM(factures_saisies) AS factures, 100.0 * SUM(erreurs) / SUM(factures_saisies) AS taux_erreur\n"
        "FROM collaborateurs\nGROUP BY ALL\nORDER BY 1, 2;\n```\n\n"
        "**Limites** : même stratifiée, une comparaison observationnelle ne contrôle que les facteurs **mesurés**. Une motivation "
        "personnelle (non mesurée) pourrait encore expliquer une partie de l'écart. Seule une affectation tirée au sort (ou un "
        "déploiement progressif par vagues) mesurerait l'effet causal sans ce doute."
    )
    transfer = ("Citez un bilan de votre entreprise du type « ceux qui ont X ont de meilleurs résultats » (outil, formation, programme). "
                "Qui a choisi d'avoir X ? Quel facteur pourrait pousser à la fois vers X et vers de meilleurs résultats ?")
    return Instance(
        type=TYPE, seed=seed, title="La formation réduit-elle vraiment les erreurs ?", prompt_md=prompt,
        question={"kind": "numeric", "label": "Effet de la formation à situation comparable", "unit": "points pour 100 factures",
                  "tolerance": 0.15, "tolerance_kind": "abs", "placeholder": "ex. -0,40", "min": -100.0, "max": 100.0},
        answer=answer, explanation_md=explanation,
        concept={"label": "Corrélation, causalité et facteur confondant", "href": "/docs/05-data-analysis/calibration-et-enquetes-eclair.html#correlation-causalite"},
        transfer_question_md=transfer,
        data={"kind": "sql", "tables": schema_of(tables),
              "starter_sql": "SELECT formation_recue,\n       COUNT(*) AS collaborateurs,\n       100.0 * SUM(erreurs) / SUM(factures_saisies) AS erreurs_pour_100_factures\nFROM collaborateurs\nGROUP BY formation_recue;"},
        meta={"variant": variant, "effect": p["effect"], "naive": ref["naive"], "adjusted": ref["adjusted"], "diffs": ref["diffs"]},
        tables=tables,
    )
