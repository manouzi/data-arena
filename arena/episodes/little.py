"""(c) « Loi de Little » : en-cours moyen = débit × temps de séjour moyen (Little, 1961), sur des séries simulées.

Deux pièges réalistes, tirés au sort (la question porte toujours sur la grandeur **non publiée**, le temps de séjour ;
l'ancienne variante qui demandait l'en-cours, déjà visible dans le tableau hebdomadaire, a été retirée) :

- ``unites`` : le débit est publié en lignes **par jour**, le temps demandé en **heures** ;
- ``fenetre`` : régime **non stationnaire** (montée saisonnière) ; la question porte sur les deux dernières semaines,
  mais le rapport ne donne que le débit moyen des huit semaines.

La réponse attendue est l'estimation de Little faite avec les données publiées. Le générateur vérifie, sur la mesure
**cachée** du simulateur (temps de séjour réellement mesuré), que cette estimation est juste à 12 % près,
et que la réponse « piégée » tombe nettement hors tolérance.
"""
from __future__ import annotations

from . import simtools as st
from .base import Instance, date_fr, fr, rng_for

TYPE = "little"
VARIANTS = ["unites", "fenetre"]
DAYS = 56
TOL = 0.10


def _weeks(v: list, n_weeks: int) -> list[float]:
    return [st.mean(v, 7 * k, 7 * k + 7) for k in range(n_weeks)]


def generate(seed: int) -> Instance:
    r = rng_for(TYPE, seed)
    variant = r.choice(VARIANTS)
    site = r.choice(["WH-A", "WH-B"])
    L_ = site[-1]
    # Le piège de la fenêtre exige que les deux dernières semaines diffèrent assez du reste : environ un tirage
    # sur sept n'y parvient pas en 30 essais. On repasse alors à la variante « unités », toujours soluble.
    plan = [(variant, n) for n in range(30)] + ([("unites", n) for n in range(30)] if variant == "fenetre" else [])
    for variant, attempt in plan:
        if variant == "fenetre":
            start = st.monday_between(r, "2026-09-14", "2026-10-12")
        else:
            start = st.monday_between(r, "2026-02-02", "2026-09-28")
        a, b = st.window(start, DAYS)
        tight = variant == "fenetre"
        ov = {"headcount.WH-A.MATIN": r.randint(17, 20) if tight else r.randint(19, 24),
              "headcount.WH-A.SOIR": r.randint(10, 12) if tight else r.randint(11, 15),
              "headcount.WH-B.MATIN": r.randint(11, 13) if tight else r.randint(13, 17),
              "headcount.WH-B.SOIR": r.randint(7, 8) if tight else r.randint(8, 11),
              "volume_multiplier": round(r.uniform(0.95, 1.05), 2)}
        sim_seed = r.randint(1, 10**6)
        s = st.simulate(sim_seed, a, b, ov)
        v = s["values"]
        wip, lines, orders, soj = (v[f"wip_lines_mean.{site}"], v[f"picked_lines.{site}"], v[f"picked_orders.{site}"],
                                   v[f"sojourn_hours.{site}"])
        wk_wip, wk_lines, wk_orders = _weeks(wip, 8), _weeks(lines, 8), _weeks(orders, 8)
        wk_wip = [round(x, 1) for x in wk_wip]
        wk_lines = [round(x, 1) for x in wk_lines]
        wk_orders = [round(x, 1) for x in wk_orders]
        lo = 42 if variant == "fenetre" else 0
        L = sum(wk_wip[lo // 7:]) / len(wk_wip[lo // 7:])
        lam_day = sum(wk_lines[lo // 7:]) / len(wk_lines[lo // 7:])
        lam_all = sum(wk_lines) / 8
        # temps de séjour mesuré (caché), pondéré par les lignes sorties
        pairs = [(w, l) for w, l in zip(soj[lo:], lines[lo:]) if w is not None and l]
        W_meas = sum(w * l for w, l in pairs) / sum(l for _, l in pairs)
        L_meas = st.mean(wip, lo)
        if variant == "unites":
            answer = L / (lam_day / 24)
            trap = L / lam_day
            ok = abs(answer - W_meas) <= 0.12 * W_meas
        else:  # fenetre
            answer = L / (lam_day / 24)
            trap = L / (lam_all / 24)
            ok = abs(answer - W_meas) <= 0.12 * W_meas and abs(trap - answer) >= 0.15 * answer
        if ok and abs(trap - answer) > 1.5 * TOL * answer and W_meas >= 1.0:
            break
    else:  # pragma: no cover
        raise RuntimeError("little : aucun tirage conforme")
    weeks = [f"S{k + 1} (du {date_fr(s['dates'][7 * k])})" for k in range(8)]
    table = {"title": f"Moyennes hebdomadaires à l'entrepôt {L_} (jours calendaires, dimanches compris)",
             "columns": ["semaine", "en-cours moyen (lignes)", "lignes préparées / jour", "commandes préparées / jour"],
             "rows": [[weeks[k], wk_wip[k], wk_lines[k], wk_orders[k]] for k in range(8)]}
    panels = [
        st.panel(f"En-cours moyen de la file de préparation, entrepôt {L_}", "lignes", s["dates"], [(L_, wip)], digits=0),
        st.panel(f"Débit : lignes préparées par jour, entrepôt {L_}", "lignes/jour", s["dates"], [(L_, lines)], digits=0),
    ]
    period = f"du **{date_fr(a)}** au **{date_fr(b)}**"
    if variant == "unites":
        report = (f"> **Rapport d'activité, entrepôt {L_}.** Débit moyen : **{fr(lam_day, 0)} lignes par jour**. "
                  "L'en-cours de la file est relevé chaque heure ; ses moyennes hebdomadaires sont dans le tableau ci-dessous.")
        ask = "estimez le **temps moyen (en heures)** qu'une ligne passe dans la file de préparation sur la période."
        qlabel, unit = "Temps de séjour moyen dans la file", "h"
    else:
        report = (f"> **Rapport d'activité, entrepôt {L_}.** Débit moyen sur les huit semaines : **{fr(lam_all, 0)} lignes par jour**. "
                  "La direction a constaté que la file s'allonge avec la montée saisonnière de novembre.")
        ask = ("estimez le **temps moyen (en heures)** qu'une ligne passe dans la file pendant les **deux dernières semaines** "
               "(S7 et S8).")
        qlabel, unit = "Temps de séjour moyen, semaines S7–S8", "h"
    prompt = (
        f"L'entrepôt {L_} du réseau école a été suivi {period}. La file de préparation reçoit des lignes de commande, les "
        "prépare et les libère vers l'expédition. La **loi de Little** relie trois grandeurs moyennes d'un système stable : "
        "en-cours = débit × temps de séjour.\n\n"
        f"{report}\n\n"
        "Les moyennes hebdomadaires et les séries journalières sont ci-dessous.\n\n"
        f"**Votre tâche** : {ask} Tolérance : ±{int(TOL * 100)} %."
    )
    if variant == "unites":
        detail = (f"W = L / λ = {fr(L, 0)} lignes ÷ ({fr(lam_day, 0)} lignes/jour ÷ 24 h) = **{fr(answer, 2)} h**. "
                  f"Piège : diviser directement par le débit journalier donne {fr(trap, 3)}, c'est-à-dire des **jours**, pas des heures. "
                  "Les unités de L, de λ et de W doivent être cohérentes : lignes, lignes **par heure**, heures.")
        meas = f"Le simulateur a mesuré un temps de séjour moyen de {fr(W_meas, 2)} h (pondéré par les lignes)."
    else:
        detail = (f"Sur S7–S8 : L = {fr(L, 0)} lignes, λ = {fr(lam_day, 0)} lignes/jour, donc W = {fr(L, 0)} ÷ ({fr(lam_day, 0)} ÷ 24) = "
                  f"**{fr(answer, 2)} h**. Piège : utiliser le débit moyen des huit semaines ({fr(lam_all, 0)} lignes/jour) avec "
                  f"l'en-cours des deux dernières donne {fr(trap, 2)} h. La loi de Little relie des moyennes **prises sur la même "
                  "fenêtre** ; quand le régime change (saison, renfort, incident), une moyenne longue mélange deux régimes.")
        meas = f"Le simulateur a mesuré {fr(W_meas, 2)} h sur S7–S8."
    explanation = (
        f"**Réponse : {fr(answer, 2 if unit == 'h' else 0)} {unit}** (tolérance ±{int(TOL * 100)} %).\n\n{detail}\n\n"
        f"**Vérification par la simulation** : {meas} L'estimation de Little en est proche ; l'écart résiduel vient de "
        "l'échantillonnage horaire et des bords de la fenêtre (une file non vide au début ou à la fin).\n\n"
        "**Méthode transférable** : la loi de Little ne suppose ni loi d'arrivée ni règle de priorité, seulement des moyennes "
        "cohérentes (mêmes unités, même fenêtre, système qui ne dérive pas sans limite). C'est un contrôle de vraisemblance "
        "très puissant : si un tableau de bord publie en-cours, débit et délai incompatibles, l'un des trois est faux."
    )
    transfer = ("Prenez un flux de votre travail (tickets, demandes, dossiers). Connaissez-vous deux des trois grandeurs : le nombre "
                "de dossiers en cours, le nombre traité par semaine, le délai moyen ? Déduisez la troisième et comparez-la à ce "
                "que l'on vous annonce.")
    return Instance(
        type=TYPE, seed=seed, title="Loi de Little : combien de temps dans la file ?" if unit == "h" else "Loi de Little : quelle taille de file ?",
        prompt_md=prompt,
        question={"kind": "numeric", "label": qlabel, "unit": unit, "tolerance": TOL, "tolerance_kind": "rel",
                  "placeholder": "ex. 3,5", "min": 0.0, "max": 500.0},
        answer=round(answer, 3), explanation_md=explanation,
        concept={"label": "Stocks et flux (loi de Little)", "href": "/docs/07-systemique/stocks-et-flux.html"},
        transfer_question_md=transfer,
        data={"kind": "series", "dates": s["dates"], "panels": panels, "tables": [table]},
        meta={"variant": variant, "site": site, "overrides": ov, "sim_seed": sim_seed, "start": a, "end": b, "trap": trap,
              "W_measured": W_meas, "L_measured": L_meas, "attempts": attempt + 1},
    )
