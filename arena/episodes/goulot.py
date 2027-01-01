"""(b) « Où est le goulot ? » : huit semaines de séries d'un entrepôt école simulé, paramètres tirés au sort.

Le générateur tire un cas (préparation contrainte à A, à B, ou aucun entrepôt saturé), règle les effectifs en
conséquence, simule, puis **vérifie sur les séries cachées** (taux d'utilisation par équipe) que le cas tiré est bien
le seul vrai. Sinon il retire.

Le joueur ne voit pas les taux d'utilisation : il doit raisonner sur des indicateurs observables (en-cours, temps de
séjour, heures supplémentaires, débit, effectifs). Piège fréquent : l'entrepôt A traite plus de
volume, donc son en-cours **absolu** est souvent plus grand même quand il n'est pas contraint.
"""
from __future__ import annotations

from . import simtools as st
from .base import Instance, date_fr, fr, rng_for

TYPE = "goulot"
OPTIONS = [
    {"id": "prep-A", "label": "La préparation de commandes à l'entrepôt A"},
    {"id": "prep-B", "label": "La préparation de commandes à l'entrepôt B"},
    {"id": "aucun", "label": "Aucun des deux : les deux entrepôts ont de la marge"},
]
DAYS = 56
SATURATION = 0.85  # seuil d'usage au-delà duquel l'attente croît de façon non linéaire


def _draw(r, case: str) -> dict:
    ov = {
        "headcount.WH-A.MATIN": r.randint(25, 29), "headcount.WH-A.SOIR": r.randint(17, 20),
        "headcount.WH-B.MATIN": r.randint(18, 21), "headcount.WH-B.SOIR": r.randint(12, 14),
        "volume_multiplier": round(r.uniform(0.92, 1.08), 2),
        "transit_dispersion.CAR-ECO": round(r.uniform(0.8, 1.1), 2),
    }
    if case == "prep-A":
        ov["headcount.WH-A.MATIN"], ov["headcount.WH-A.SOIR"] = r.randint(13, 16), r.randint(8, 11)
    elif case == "prep-B":
        ov["headcount.WH-B.MATIN"], ov["headcount.WH-B.SOIR"] = r.randint(8, 10), r.randint(5, 7)
    return ov


def _check(case: str, s: dict) -> bool:
    u = {(site, team): st.util(s, site, team) for site, team in st.TEAMS}
    v = s["values"]
    soj = {w: st.mean(v[f"sojourn_hours.{w}"]) for w in ("WH-A", "WH-B")}
    if case in ("prep-A", "prep-B"):
        site = "WH-A" if case == "prep-A" else "WH-B"
        other = "WH-B" if site == "WH-A" else "WH-A"
        otd = {w: st.mean(v[f"otd_true.{w}"]) for w in ("WH-A", "WH-B")}
        return (max(u[(site, "MATIN")], u[(site, "SOIR")]) >= 0.85 and max(u[(other, "MATIN")], u[(other, "SOIR")]) <= 0.75
                and 1.8 * soj[other] <= soj[site] <= 24 and otd[site] <= otd[other] - 1.0)
    return max(u.values()) <= 0.75 and 0.6 <= soj["WH-A"] / max(soj["WH-B"], 0.01) <= 1.6


def generate(seed: int) -> Instance:
    r = rng_for(TYPE, seed)
    case = r.choice(["prep-A", "prep-B", "aucun"])  # tirage uniforme : aucune réponse ne domine
    for attempt in range(25):
        start = st.monday_between(r, "2026-02-02", "2026-08-31")
        a, b = st.window(start, DAYS)
        ov = _draw(r, case)
        sim_seed = r.randint(1, 10**6)
        s = st.simulate(sim_seed, a, b, ov)
        if _check(case, s):
            break
    else:  # pragma: no cover
        raise RuntimeError("goulot : aucun tirage conforme")
    v, dates = s["values"], s["dates"]
    u = {f"{site}.{team}": round(st.util(s, site, team), 3) for site, team in st.TEAMS}
    soj = {w: st.mean(v[f"sojourn_hours.{w}"]) for w in ("WH-A", "WH-B")}
    back = {w: st.mean(v[f"backlog_eod.{w}"]) for w in ("WH-A", "WH-B")}
    lines = {w: st.mean(v[f"picked_lines.{w}"]) for w in ("WH-A", "WH-B")}
    ot = {w: st.mean(v[f"overtime_hours.{w}"]) for w in ("WH-A", "WH-B")}
    pres = {f"{site}.{team}": round(st.mean(v[f"present_headcount.{site}.{team}"]), 1) for site, team in st.TEAMS}
    panels = [
        st.panel("En-cours de préparation à minuit", "lignes", dates, [("A", v["backlog_eod.WH-A"]), ("B", v["backlog_eod.WH-B"])], digits=0),
        st.panel("Temps de séjour moyen dans la file de préparation", "h", dates, [("A", v["sojourn_hours.WH-A"]), ("B", v["sojourn_hours.WH-B"])], digits=1),
        st.panel("Lignes préparées par jour", "lignes", dates, [("A", v["picked_lines.WH-A"]), ("B", v["picked_lines.WH-B"])], digits=0),
        st.panel("Heures supplémentaires par jour", "h", dates, [("A", v["overtime_hours.WH-A"]), ("B", v["overtime_hours.WH-B"])], digits=1),
    ]
    big_back = max(("WH-A", "WH-B"), key=lambda w: back[w])
    prompt = (
        f"Réseau école, du **{date_fr(a)}** au **{date_fr(b)}**. Avant la haute saison, le directeur des opérations peut financer "
        "**un seul renfort d'équipe** et veut le placer là où la capacité limite le réseau. Chacun plaide pour son périmètre : "
        "les responsables de A et de B réclament tous deux le renfort ; le contrôleur de gestion pense qu'aucun renfort n'est "
        "nécessaire. Les données, elles, ne plaident pour personne.\n\n"
        "Vous disposez de huit semaines de séries journalières (ci-dessous) et des effectifs présents. "
        "Les taux d'utilisation ne sont pas mesurés dans ce réseau.\n\n"
        "**Votre tâche** : désignez l'étape **contrainte**, celle dont la capacité limite le système sur la période, "
        "ou indiquez qu'aucun entrepôt n'est saturé."
    )
    site = {"prep-A": "WH-A", "prep-B": "WH-B"}.get(case)
    umax = {w: max(u[f"{w}.MATIN"], u[f"{w}.SOIR"]) for w in ("WH-A", "WH-B")}
    tlabel = {w: ("matin" if u[f"{w}.MATIN"] >= u[f"{w}.SOIR"] else "soir") for w in ("WH-A", "WH-B")}
    top = max(umax.values())
    saturated = top >= SATURATION
    if site:
        why = (f"la préparation de **{site[-1]}** est la contrainte : son équipe du {tlabel[site]} tourne en moyenne à "
               f"**{fr(umax[site] * 100, 0)} %** de sa capacité"
               + (", dans la zone de saturation" if umax[site] >= SATURATION else "")
               + f", contre {fr(umax['WH-B' if site == 'WH-A' else 'WH-A'] * 100, 0)} % au plus dans l'autre entrepôt")
    else:
        why = (f"aucune équipe de préparation n'est saturée (la plus chargée tourne à {fr(top * 100, 0)} %) : "
               "un renfort n'améliorerait presque rien aujourd'hui")
    signals = []
    if site:
        other = "WH-B" if site == "WH-A" else "WH-A"
        L, O = site[-1], other[-1]
        signals.append(f"- **Temps de séjour** dans la file : {fr(soj[site])} h en moyenne à {L} contre {fr(soj[other])} h à {O}. "
                       "C'est l'indicateur **relatif** qui compte : une file longue rapportée au débit (loi de Little).")
        note = ""
        if big_back != site:
            note = (f" Le piège : {O} traite plus de volume, son en-cours **absolu** est plus grand alors qu'il n'est pas contraint ; "
                    f"rapporté au débit, c'est {L} qui accumule.")
        signals.append(f"- **En-cours à minuit** : {fr(back[site], 0)} lignes à {L}, {fr(back[other], 0)} à {O}, pour un débit de "
                       f"{fr(lines[site], 0)} et {fr(lines[other], 0)} lignes/jour.{note}")
        if ot[site] >= ot[other]:
            signals.append(f"- **Heures supplémentaires** : {fr(ot[site])} h/jour à {L}, {fr(ot[other])} h/jour à {O}. Elles vont "
                           "dans le même sens : la capacité normale de " + L + " ne suffit pas.")
        else:
            signals.append(f"- **Heures supplémentaires** : {fr(ot[site])} h/jour à {L}, {fr(ot[other])} h/jour à {O}. {O} en fait "
                           f"davantage, mais sa file se vide : ses heures sup absorbent des pics. Elles ne suffisent pas à désigner une contrainte.")
    else:
        signals.append(f"- Les files de préparation se vident : temps de séjour de {fr(soj['WH-A'])} h à A et {fr(soj['WH-B'])} h à B, "
                       "du même ordre dans les deux entrepôts.")
        signals.append(f"- L'en-cours à minuit ({fr(back['WH-A'], 0)} lignes à A, {fr(back['WH-B'], 0)} à B) est proportionné au débit "
                       f"({fr(lines['WH-A'], 0)} et {fr(lines['WH-B'], 0)} lignes/jour) : ni l'un ni l'autre ne s'accumule.")
        signals.append(f"- Heures supplémentaires : {fr(ot['WH-A'])} h/jour à A, {fr(ot['WH-B'])} h/jour à B. Sans file qui s'allonge, "
                       "elles absorbent des pics plutôt qu'un manque durable de capacité.")
    hidden = ", ".join(f"{k.replace('WH-', '').replace('.', ' ').replace('MATIN', 'matin').replace('SOIR', 'soir')} {fr(x * 100, 0)} %" for k, x in u.items())
    sat_txt = (f"Au-delà d'environ {fr(SATURATION * 100, 0)} %, le temps d'attente croît très vite : c'est le cas ici de l'équipe du "
               f"{tlabel[site]} de {site[-1]}." if site and umax[site] >= SATURATION else
               f"Toutes les équipes restent sous {fr(SATURATION * 100, 0)} % : l'attente reste faible et proportionnée à la charge.")
    label = next(o['label'] for o in OPTIONS if o['id'] == case)
    explanation = (
        f"**Réponse : {label[0].lower() + label[1:]}.** Sur la période, {why}.\n\n"
        "Ce que les séries montraient :\n\n" + "\n".join(signals) + "\n\n"
        f"Taux d'utilisation moyens **cachés** pendant l'épisode (simulation) : {hidden}. {sat_txt}\n\n"
        "**Méthode transférable** : un goulot se repère à ce qui **s'accumule devant lui** et à ce qui **attend après lui**, pas au "
        "volume traité ni à l'agitation visible. Comparez des grandeurs relatives (attente, en-cours rapporté au débit) et cherchez "
        "aussi l'hypothèse « pas de contrainte » : renforcer une étape qui a de la marge ne change presque rien."
    )
    transfer = ("Dans un processus que vous connaissez (validation de demandes, déploiement, recrutement…), où le travail **s'accumule-t-il** ? "
                "Est-ce l'étape la plus chargée en volume, ou celle dont l'attente relative est la plus longue ? Que se passerait-il si "
                "l'on renforçait une autre étape ?")
    return Instance(
        type=TYPE, seed=seed, title="Où est le goulot ?", prompt_md=prompt,
        question={"kind": "choice", "label": "Quelle étape contraint le système sur la période ?", "options": OPTIONS},
        answer=case, explanation_md=explanation,
        concept={"label": "Goulots et saturation", "href": "/docs/07-systemique/goulots-et-saturation.html"},
        transfer_question_md=transfer,
        data={"kind": "series", "dates": dates, "panels": panels,
              "tables": [
                  {"title": "Effectifs présents en moyenne par équipe", "columns": ["équipe", "présents (moyenne)"],
                   "rows": [[f"{k[3]} · {st.TEAM_LABEL[k.split('.')[1]]}", x] for k, x in pres.items()]},
              ]},
        meta={"case": case, "overrides": ov, "sim_seed": sim_seed, "start": a, "end": b, "utilization": u,
              "sojourn": soj, "backlog": back, "overtime": ot, "saturation_invoked": saturated, "attempts": attempt + 1},
    )
