"""(d) « Prédire puis simuler » : un levier tiré au sort, prédire le sens et l'ordre de grandeur de son effet, puis voir.

Le générateur tire un état de départ (effectifs, volume, période), un levier et un indicateur, simule la situation de
référence et la variante **avec les mêmes tirages** (nombres aléatoires communs), et classe l'écart dans cinq classes.
Les tirages dont l'écart tombe trop près d'une frontière de classe sont rejetés : la bonne réponse n'est jamais une
affaire d'arrondi. Avant la réponse, le joueur ne voit que la référence ; la variante est révélée après.
"""
from __future__ import annotations

from . import simtools as st
from .base import Instance, date_fr, fr, rng_for

TYPE = "predire-simuler"
DAYS = 56
BUCKETS = [
    {"id": "forte-baisse", "label": "Forte baisse"},
    {"id": "legere-baisse", "label": "Légère baisse"},
    {"id": "stable", "label": "Quasi inchangé"},
    {"id": "legere-hausse", "label": "Légère hausse"},
    {"id": "forte-hausse", "label": "Forte hausse"},
]
# indicateur : (clé de série, libellé, unité, mode d'écart, seuils (quasi, fort))
INDICATORS = {
    "sojourn_a": ("sojourn_hours.WH-A", "temps de séjour dans la file de A", "h", "rel", (3.0, 20.0)),
    "overtime": ("overtime_hours", "heures supplémentaires (réseau)", "h/jour", "rel", (3.0, 20.0)),
    "cost": ("cost_total", "coût total par jour", "€", "rel", (1.0, 5.0)),
    "backlog_a": ("backlog_eod.WH-A", "en-cours à minuit à A", "lignes", "rel", (3.0, 20.0)),
}


def _levers(r) -> list[dict]:
    k = r.randint(3, 5)
    t = r.randint(2, 4)
    vol = round(r.uniform(1.12, 1.3), 2)
    prod = r.choice([0.85, 1.15])
    return [
        {"id": "headcount.WH-A.SOIR", "delta": -k, "text": f"supprimer **{k} postes** dans l'équipe du soir de l'entrepôt A (économie de salaires)",
         "indicators": ["sojourn_a", "overtime", "cost"]},
        {"id": "headcount.WH-A.SOIR", "delta": +k, "text": f"ajouter **{k} préparateurs** à l'équipe du soir de l'entrepôt A",
         "indicators": ["sojourn_a", "overtime", "cost"]},
        {"id": "volume_multiplier", "value": vol, "text": f"signer un nouveau client qui apporterait **+{fr((vol - 1) * 100, 0)} % de lignes à préparer**, sans embaucher",
         "indicators": ["sojourn_a", "overtime", "backlog_a", "cost"]},
        {"id": "ot_max_hours", "value": 0.0, "text": "**interdire les heures supplémentaires** à l'entrepôt A (accord social)",
         "indicators": ["sojourn_a", "backlog_a", "cost"]},
        {"id": "staff_transfer.SOIR.WH-B.WH-A", "value": t, "text": f"**transférer {t} préparateurs** de l'équipe du soir de B vers celle de A (effectif total inchangé)",
         "indicators": ["sojourn_a", "overtime"]},
        {"id": "productivity.WH-A", "value": round(10.0 * prod, 1),
         "text": ("déployer un nouveau système de préparation à A qui **augmente la productivité de 15 %**" if prod > 1
                  else "imposer à A une procédure de contrôle qui **réduit la productivité de 15 %**"),
         "indicators": ["sojourn_a", "overtime", "backlog_a"]},
    ]


def _delta(ind: str, base: float, var: float) -> float:
    mode = INDICATORS[ind][3]
    if mode == "pts":
        return var - base
    return 0.0 if base == 0 and var == 0 else (var - base) / abs(base or 1e-9) * 100.0


def bucket(ind: str, d: float) -> str:
    q, f = INDICATORS[ind][4]
    if abs(d) < q:
        return "stable"
    if d > 0:
        return "forte-hausse" if d >= f else "legere-hausse"
    return "forte-baisse" if d <= -f else "legere-baisse"


def _near_edge(ind: str, d: float) -> bool:
    q, f = INDICATORS[ind][4]
    return any(0.75 * t <= abs(d) <= 1.25 * t for t in (q, f))


SATURATION = 0.85  # au-delà, l'attente croît de façon non linéaire (seuil d'usage, cohérent avec le type « goulot »)


def _relevant_teams(lever_id: str) -> list[str]:
    if lever_id.startswith("headcount.WH-A.SOIR") or lever_id.startswith("staff_transfer"):
        return ["A soir"]
    if lever_id in ("productivity.WH-A", "ot_max_hours"):
        return ["A matin", "A soir"]
    return ["A matin", "A soir", "B matin", "B soir"]


def _lever_kind(lever: dict) -> str:
    lid = lever["id"]
    if lid == "volume_multiplier":
        return "charge"
    if lid.startswith("staff_transfer"):
        return "transfert"
    if lid == "ot_max_hours":
        return "heures_sup"
    if "delta" in lever:
        return "ajout" if lever["delta"] > 0 else "retrait"
    return "ajout" if lever["value"] > 10.0 else "retrait"  # productivité (référence 10 lignes/h)


def _reasoning(lever: dict, s0: dict, s1: dict, u0: dict, u1: dict) -> tuple[str, dict]:
    """Explication calculée sur le tirage : la saturation n'est invoquée que si l'utilisation observée la justifie,
    les heures supplémentaires seulement si l'instance les autorise."""
    teams = _relevant_teams(lever["id"])
    team = max(teams, key=lambda k: max(u0[k], u1[k]))
    a, b = u0[team], u1[team]
    kind = _lever_kind(lever)
    parts = []
    if a >= SATURATION:
        parts.append(f"au départ, l'équipe {team} tournait à **{fr(a * 100, 0)} %** de sa capacité : près de la saturation, "
                     "le temps d'attente croît de façon non linéaire, et une petite variation de capacité ou de charge produit un grand effet.")
    elif a >= 0.7:
        parts.append(f"au départ, l'équipe {team} tournait à **{fr(a * 100, 0)} %** de sa capacité : il restait une marge, "
                     "mais modeste ; tout dépend de ce qu'il en reste après la décision.")
    else:
        parts.append(f"au départ, l'équipe {team} ne tournait qu'à **{fr(a * 100, 0)} %** de sa capacité : avec une telle marge, "
                     "la file se vide presque chaque jour.")
    if b >= SATURATION > a:
        parts.append(f"Avec la décision, elle passe à **{fr(b * 100, 0)} %** : elle bascule dans la zone de saturation, "
                     "et c'est ce basculement qui fait l'ampleur de l'effet.")
    elif a >= SATURATION > b:
        parts.append(f"Avec la décision, elle redescend à **{fr(b * 100, 0)} %** : elle sort de la zone de saturation, "
                     "d'où un effet marqué sur l'attente.")
    else:
        parts.append(f"Avec la décision, elle passe à **{fr(b * 100, 0)} %**.")
    parts.append({
        "retrait": "La décision **retire de la capacité** : son effet dépend de la marge restante, pas de la taille du retrait.",
        "ajout": "La décision **ajoute de la capacité** : elle ne réduit l'attente que là où il y en avait.",
        "charge": "La décision **ajoute de la charge sans capacité** : l'utilisation monte dans toutes les équipes.",
        "transfert": (f"Le transfert **déplace de la capacité** : ce que A gagne, B le perd (B soir : {fr(u0['B soir'] * 100, 0)} % → "
                      f"{fr(u1['B soir'] * 100, 0)} %)."),
        "heures_sup": "La décision **supprime un tampon** : les heures supplémentaires de A absorbaient les fins de journée chargées.",
    }[kind])
    ot0_a = st.mean(s0["values"]["overtime_hours.WH-A"])
    ot0 = st.mean(s0["values"]["overtime_hours"])
    if kind == "heures_sup":
        parts.append(f"En référence, A faisait **{fr(ot0_a, 1)} h** supplémentaires par jour ; interdites, ce travail reste dans la file "
                     "et attend le lendemain.")
    elif ot0 >= 0.1:
        ot1 = st.mean(s1["values"]["overtime_hours"])
        role = ("le renfort en économise une partie" if kind == "ajout" else
                "elles absorbent une partie du choc, tant que leur plafond n'est pas atteint")
        parts.append(f"Les heures supplémentaires, autorisées ici, passent de {fr(ot0, 1)} à {fr(ot1, 1)} h/jour sur le réseau : {role}.")
    facts = {"team": team, "u0": a, "u1": b, "kind": kind, "saturation_invoked": max(a, b) >= SATURATION,
             "overtime_allowed": kind != "heures_sup", "overtime_ref": ot0}
    return " ".join(parts), facts


def generate(seed: int) -> Instance:
    r = rng_for(TYPE, seed)
    for attempt in range(30):
        start = st.monday_between(r, "2026-02-02", "2026-10-05")
        a, b = st.window(start, DAYS)
        base_ov = {"headcount.WH-A.MATIN": r.randint(19, 23), "headcount.WH-A.SOIR": r.randint(11, 15),
                   "headcount.WH-B.MATIN": r.randint(13, 16), "headcount.WH-B.SOIR": r.randint(8, 10),
                   "volume_multiplier": round(r.uniform(0.92, 1.08), 2)}
        lever = r.choice(_levers(r))
        ind = r.choice(lever["indicators"])
        var_ov = dict(base_ov)
        if "delta" in lever:
            var_ov[lever["id"]] = base_ov[lever["id"]] + lever["delta"]
        elif lever["id"] == "volume_multiplier":
            var_ov["volume_multiplier"] = round(base_ov["volume_multiplier"] * lever["value"], 2)
            if var_ov["volume_multiplier"] > 1.6:
                continue
        else:
            var_ov[lever["id"]] = lever["value"]
        sim_seed = r.randint(1, 10**6)
        s0 = st.simulate(sim_seed, a, b, base_ov)
        s1 = st.simulate(sim_seed, a, b, var_ov)
        key = INDICATORS[ind][0]
        m0, m1 = st.mean(s0["values"][key]), st.mean(s1["values"][key])
        d = _delta(ind, m0, m1)
        if not _near_edge(ind, d) and max(st.util(s0, si, t) for si, t in st.TEAMS) < 1.15:
            break
    else:  # pragma: no cover
        raise RuntimeError("predire-simuler : aucun tirage conforme")
    answer = bucket(ind, d)
    key, ilabel, unit, mode, (q, f) = INDICATORS[ind]
    v0, dates = s0["values"], s0["dates"]
    panels = [
        st.panel("Taux d'utilisation des équipes (lignes servies / capacité)", "", dates,
                 [(f"{si[-1]} {st.TEAM_LABEL[t]}", v0[f"utilization.{si}.{t}"]) for si, t in st.TEAMS], digits=2),
        st.panel("En-cours de préparation à minuit", "lignes", dates, [("A", v0["backlog_eod.WH-A"]), ("B", v0["backlog_eod.WH-B"])], digits=0),
        st.panel("Heures supplémentaires par jour", "h", dates, [("A", v0["overtime_hours.WH-A"]), ("B", v0["overtime_hours.WH-B"])], digits=1),
    ]
    panels.insert(0, st.panel(f"Indicateur visé : {ilabel}", unit, dates, [("référence", v0[key])]))
    thr = (f"moins de {fr(q, 1)} point" if mode == "pts" else f"moins de {fr(q, 0)} %")
    scale = (f"« quasi inchangé » : écart de {thr} ; « léger » : entre {fr(q, 1)} et {fr(f, 0)} points ; « fort » : plus de {fr(f, 0)} points"
             if mode == "pts" else
             f"« quasi inchangé » : écart de {thr} ; « léger » : entre {fr(q, 0)} % et {fr(f, 0)} % ; « fort » : plus de {fr(f, 0)} %")
    summary = [[INDICATORS[k][1], round(st.mean(v0[INDICATORS[k][0]]), 2), INDICATORS[k][2]] for k in INDICATORS]
    prompt = (
        f"Réseau école, période du **{date_fr(a)}** au **{date_fr(b)}**. Le comité envisage de {lever['text']}, à partir du "
        "premier jour de la période.\n\n"
        "Vous voyez la situation **de référence** (sans la décision) ci-dessous : indicateur visé, utilisation des quatre équipes, "
        "en-cours et heures supplémentaires.\n\n"
        f"**Votre tâche** : **avant de simuler**, prédisez l'effet de la décision sur **{ilabel}** (moyenne sur la période), "
        f"par rapport à la référence. Échelle : {scale}. Le moteur école rejouera ensuite la période avec exactement les mêmes "
        "tirages aléatoires : seul le levier change."
    )
    def _fmt(x):
        return fr(x, 2 if abs(x) < 100 else 0)
    dtxt = f"{'+' if d > 0 else ''}{fr(d, 2)} {'points' if mode == 'pts' else '%'}"
    u0 = {f"{si[-1]} {st.TEAM_LABEL[t]}": st.util(s0, si, t) for si, t in st.TEAMS}
    u1 = {f"{si[-1]} {st.TEAM_LABEL[t]}": st.util(s1, si, t) for si, t in st.TEAMS}
    ut = ", ".join(f"{k} {fr(u0[k] * 100, 0)} % → {fr(u1[k] * 100, 0)} %" for k in u0)
    reasoning, facts = _reasoning(lever, s0, s1, u0, u1)
    explanation = (
        f"**Résultat simulé : {next(x['label'] for x in BUCKETS if x['id'] == answer).lower()}** de {ilabel} : "
        f"{_fmt(m0)} → {_fmt(m1)} {unit} ({dtxt}).\n\n"
        f"Utilisation des équipes, référence → décision : {ut}.\n\n"
        f"**Comment raisonner** : {reasoning}\n\n"
        "Si votre prédiction était fausse, cherchez **quel mécanisme** vous avez sous-estimé (marge de capacité, amortisseur, délai) "
        "plutôt que de retenir le chiffre."
    )
    transfer = ("Pensez à une décision récente de votre organisation qui retirait ou ajoutait de la capacité (effectif, outil, délai). "
                "Quelqu'un avait-il mesuré la **marge** de départ ? L'effet observé était-il proportionnel à la taille de la décision ?")
    reveal = {"indicator": ind, "label": ilabel, "unit": unit, "baseline_mean": m0, "decision_mean": m1, "delta": d, "delta_mode": mode,
              "dates": dates,
              "panels": [st.panel(f"{ilabel[0].upper() + ilabel[1:]} : référence et décision", unit, dates,
                                  [("référence", v0[key]), ("décision", s1["values"][key])])]}
    return Instance(
        type=TYPE, seed=seed, title="Prédire puis simuler", prompt_md=prompt,
        question={"kind": "choice", "label": f"Effet de la décision sur {ilabel}", "options": BUCKETS},
        answer=answer, explanation_md=explanation,
        concept={"label": "Goulots et saturation", "href": "/docs/07-systemique/goulots-et-saturation.html"},
        transfer_question_md=transfer,
        data={"kind": "series", "dates": dates, "panels": panels,
              "tables": [{"title": "Référence : moyennes sur la période", "columns": ["indicateur", "moyenne", "unité"], "rows": summary}],
              "lever": {"id": lever["id"], "text_md": lever["text"]}},
        reveal=reveal,
        meta={"lever": lever["id"], "lever_text": lever["text"], "indicator": ind, "base_overrides": base_ov, "var_overrides": var_ov,
              "sim_seed": sim_seed, "start": a, "end": b, "delta": d, "attempts": attempt + 1, "reasoning": facts},
    )
