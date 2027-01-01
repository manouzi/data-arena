"""(a) « KPI douteux » : la requête d'un tableau de bord s'écarte de la définition validée.

Domaine : le service client d'un éditeur de logiciels fictif, et son taux de résolution des tickets en 48 heures.
Le défaut est tiré au sort parmi six familles (dénominateur, rattachement temporel, mauvais grain, exclusion abusive,
exclusion oubliée, moyenne de ratios). Les données d'une instance contiennent toujours tous les phénomènes (tickets
jamais résolus, résolutions du mois suivant, tickets rouverts puis résolus à nouveau, mises en attente du client,
comptes de test, tickets sans objet, centres de tailles différentes) : la structure des données ne trahit donc pas la
famille tirée. Seule la comparaison attentive de la requête et de la définition, puis un calcul SQL, donnent la bonne
valeur.

La réponse est calculée en Python, ligne à ligne, indépendamment du SQL ; la valeur affichée par le tableau de bord
est obtenue en exécutant réellement la requête fautive sur les données de l'instance.
"""
from __future__ import annotations

import datetime as _dt

from .base import Instance, Table, fr, memory_db, month_label, rng_for, schema_of

TYPE = "kpi-douteux"
FAMILIES = ["denominateur", "rattachement", "doublons", "exclusion_abusive", "exclusion_oubliee", "moyenne_ratios"]
FAMILY_LABEL = {
    "denominateur": "dénominateur amputé",
    "rattachement": "rattachement temporel",
    "doublons": "mauvais grain (plusieurs lignes par ticket)",
    "exclusion_abusive": "exclusion abusive",
    "exclusion_oubliee": "exclusion oubliée",
    "moyenne_ratios": "moyenne de ratios",
}
MIN_GAP = 1.0  # écart minimal (points) entre la valeur du tableau de bord et la valeur juste
CENTRES = ["Lyon", "Nantes", "Rennes"]
DELAI = _dt.timedelta(hours=48)


def _month_bounds(year: int, month: int) -> tuple[_dt.date, _dt.date]:
    a = _dt.date(year, month, 1)
    b = _dt.date(year + (month == 12), month % 12 + 1, 1)
    return a, b


def _build(r, family: str, variant: str, year: int, month: int) -> dict:
    m1, m2 = _month_bounds(year, month)
    prev1, _ = _month_bounds(year - (month == 1), (month - 2) % 12 + 1)
    obs = _dt.datetime.combine(m2 + _dt.timedelta(days=14), _dt.time(0, 0))
    t_m1 = _dt.datetime.combine(m1, _dt.time(0, 0))
    weights = sorted([r.uniform(0.45, 0.6), r.uniform(0.25, 0.35), r.uniform(0.08, 0.15)], reverse=True)
    base = {c: r.uniform(0.88, 0.95) for c in CENTRES}
    if family == "moyenne_ratios":
        # petit centre très différent des autres : la moyenne simple lui donne le même poids qu'au plus gros
        base["Rennes"] = r.choice([r.uniform(0.62, 0.72), r.uniform(0.985, 0.995)])
        base["Lyon"] = r.uniform(0.84, 0.9)
    month_shift = r.uniform(-0.015, 0.015)
    if family == "rattachement":
        month_shift = r.choice([-1, 1]) * r.uniform(0.05, 0.09)
    p_open = r.uniform(0.004, 0.01) if family == "rattachement" else r.uniform(0.01, 0.02)
    if family == "denominateur":
        p_open = r.uniform(0.035, 0.07)
    p_reopen = r.uniform(0.015, 0.03)
    if family == "doublons":
        p_reopen = r.uniform(0.045, 0.08)
    p_wait = r.uniform(0.02, 0.035)
    if family == "exclusion_abusive":
        p_wait = r.uniform(0.07, 0.12)
    p_void = r.uniform(0.01, 0.02)
    if family == "exclusion_oubliee" and variant == "sans_objet":
        p_void = r.uniform(0.05, 0.08)
    p_test = r.uniform(0.01, 0.02)
    if family == "exclusion_oubliee" and variant == "comptes_test":
        p_test = r.uniform(0.07, 0.12)

    n_clients = 60
    clients = []
    n_test = 4
    for i in range(1, n_clients + 1):
        test = i > n_clients - n_test
        name = f"Client {i:03d}" if not test else f"Recette interne {i - n_clients + n_test}"
        clients.append((f"CL-{i:03d}", name, test))
    real_ids = [c[0] for c in clients if not c[2]]
    test_ids = [c[0] for c in clients if c[2]]

    tickets, history = [], []
    start = prev1 - _dt.timedelta(days=4)
    n_per_day = r.randint(45, 70)
    d = start
    tid = 0
    hid = 0

    def add(ticket_id, status, ts):
        nonlocal hid
        hid += 1
        history.append((f"H-{hid:06d}", ticket_id, status, ts))

    while d < m2:
        k = n_per_day if d.weekday() < 5 else (n_per_day // 3 if d.weekday() == 5 else n_per_day // 6)
        for _ in range(k):
            tid += 1
            cid = r.choice(test_ids) if r.random() < p_test else r.choice(real_ids)
            centre = r.choices(CENTRES, weights=weights)[0]
            opened = _dt.datetime.combine(d, _dt.time(r.randint(7, 19), r.randint(0, 59)))
            void = r.random() < p_void
            waiting = (not void) and r.random() < p_wait
            ticket_id = f"TK-{tid:05d}"
            tickets.append((ticket_id, cid, centre, opened, void, waiting))
            t0 = opened + _dt.timedelta(minutes=r.randint(5, 240))
            add(ticket_id, "PRIS_EN_CHARGE", t0)
            if void:
                add(ticket_id, "CLASSE_SANS_OBJET", t0 + _dt.timedelta(minutes=r.randint(2, 30)))
                continue
            is_test = cid in test_ids
            if not is_test and r.random() < p_open:
                resolved = None
            else:
                p = base[centre] + (month_shift if opened >= t_m1 else 0.0)
                if waiting:
                    p = 0.25
                if is_test:
                    p = 1.0
                if r.random() < p:
                    resolved = t0 + _dt.timedelta(minutes=r.randint(10, 40 * 60))
                    resolved = min(resolved, opened + DELAI)
                else:
                    resolved = opened + DELAI + _dt.timedelta(minutes=r.randint(60, 200 * 60))
                if resolved > obs:
                    resolved = None
            if waiting:
                add(ticket_id, "ATTENTE_CLIENT", t0 + _dt.timedelta(minutes=r.randint(30, 300)))
            if resolved is not None:
                add(ticket_id, "RESOLU", resolved)
                if r.random() < p_reopen:
                    again = resolved + _dt.timedelta(days=r.choice([1, 2, 3, 4]), hours=r.randint(0, 5))
                    if again <= obs:
                        add(ticket_id, "ROUVERT", resolved + (again - resolved) / 2)
                        add(ticket_id, "RESOLU", again)
        d += _dt.timedelta(days=1)
    history.sort(key=lambda e: (e[3], e[0]))
    return {"tickets": tickets, "history": history, "clients": clients, "m1": m1, "m2": m2, "obs": obs,
            "params": {"weights": weights, "base": base, "month_shift": month_shift, "p_open": p_open,
                       "p_reopen": p_reopen, "p_wait": p_wait, "p_void": p_void, "p_test": p_test}}


def correct_value(w: dict) -> tuple[float, int, int]:
    """Calcul de référence en Python : taux de résolution en 48 h conforme à la définition validée."""
    first: dict[str, _dt.datetime] = {}
    for _, tid, status, ts in w["history"]:
        if status == "RESOLU" and (tid not in first or ts < first[tid]):
            first[tid] = ts
    test = {c[0] for c in w["clients"] if c[2]}
    a = _dt.datetime.combine(w["m1"], _dt.time(0, 0))
    b = _dt.datetime.combine(w["m2"], _dt.time(0, 0))
    n = ok = 0
    for tid, cid, _, opened, void, _ in w["tickets"]:
        if not (a <= opened < b) or void or cid in test:
            continue
        n += 1
        if tid in first and first[tid] <= opened + DELAI:
            ok += 1
    return round(100.0 * ok / n, 2), ok, n


HEADER = "-- Taux de résolution des tickets en 48 h du mois (tableau de bord)"


def _sql(family: str, variant: str, m1: _dt.date, m2: _dt.date) -> str:
    a, b = m1.isoformat(), m2.isoformat()
    period = f"t.ouvert_le >= TIMESTAMP '{a} 00:00:00'\n  AND t.ouvert_le < TIMESTAMP '{b} 00:00:00'"
    ok_expr = ("CASE WHEN r.resolu_le IS NOT NULL\n                               AND r.resolu_le <= t.ouvert_le + INTERVAL 48 HOUR\n"
               "                              THEN 1 ELSE 0 END")
    if family == "moyenne_ratios":
        return f"""{HEADER}
WITH resolution AS (
  SELECT ticket_id, MIN(horodatage) AS resolu_le
  FROM historique_statuts
  WHERE statut = 'RESOLU'
  GROUP BY ticket_id
),
par_centre AS (
  SELECT t.centre,
         100.0 * AVG({ok_expr.replace(chr(10) + '   ', chr(10))}) AS taux
  FROM tickets t
  JOIN clients cl ON cl.client_id = t.client_id
  LEFT JOIN resolution r ON r.ticket_id = t.ticket_id
  WHERE {period.replace(chr(10), chr(10) + '  ')}
    AND NOT t.sans_objet
    AND NOT cl.compte_test
  GROUP BY t.centre
)
SELECT ROUND(AVG(taux), 2) AS taux_48h_pct
FROM par_centre;"""
    agg = "MAX" if (family == "doublons" and variant == "derniere") else "MIN"
    join = "JOIN" if family == "denominateur" else "LEFT JOIN"
    where = [period, "NOT t.sans_objet", "NOT cl.compte_test"]
    if family == "rattachement":
        where[0] = f"r.resolu_le >= TIMESTAMP '{a} 00:00:00'\n  AND r.resolu_le < TIMESTAMP '{b} 00:00:00'"
    if family == "exclusion_abusive":
        where.append("NOT t.attente_client  /* délais « imputables au client » */")
    if family == "exclusion_oubliee":
        where.remove("NOT t.sans_objet" if variant == "sans_objet" else "NOT cl.compte_test")
    cond = chr(10).join(('  AND ' if i else '') + x for i, x in enumerate(where))
    if family == "doublons" and variant == "lignes":
        return f"""{HEADER}
SELECT ROUND(100.0 * AVG({ok_expr}), 2) AS taux_48h_pct
FROM tickets t
JOIN clients cl ON cl.client_id = t.client_id
LEFT JOIN (SELECT ticket_id, horodatage AS resolu_le
           FROM historique_statuts WHERE statut = 'RESOLU') r
       ON r.ticket_id = t.ticket_id
WHERE {cond};"""
    label = "dernière" if agg == "MAX" else "première"
    return f"""{HEADER}
WITH resolution AS (
  SELECT ticket_id, {agg}(horodatage) AS resolu_le   -- {label} résolution connue
  FROM historique_statuts
  WHERE statut = 'RESOLU'
  GROUP BY ticket_id
)
SELECT ROUND(100.0 * AVG({ok_expr}), 2) AS taux_48h_pct
FROM tickets t
JOIN clients cl ON cl.client_id = t.client_id
{join} resolution r ON r.ticket_id = t.ticket_id
WHERE {cond};"""


def tables_of(w: dict) -> dict[str, Table]:
    return {
        "tickets": Table(
            "Tickets du service client (une ligne par ticket), toutes périodes confondues.",
            [("ticket_id", "VARCHAR", "Identifiant du ticket"),
             ("client_id", "VARCHAR", "Client (voir la table clients)"),
             ("centre", "VARCHAR", "Centre de support qui traite le ticket : Lyon, Nantes ou Rennes"),
             ("ouvert_le", "TIMESTAMP", "Date et heure d'ouverture du ticket"),
             ("sans_objet", "BOOLEAN", "Ticket ouvert par erreur ou en double par le client, classé sans objet"),
             ("attente_client", "BOOLEAN", "Le ticket a été mis en attente d'une réponse du client à un moment de son traitement")],
            w["tickets"]),
        "clients": Table(
            "Référentiel des comptes clients.",
            [("client_id", "VARCHAR", "Identifiant du client"),
             ("nom", "VARCHAR", "Raison sociale"),
             ("compte_test", "BOOLEAN", "Compte interne de recette : ses tickets sont fictifs")],
            w["clients"]),
        "historique_statuts": Table(
            "Historique des changements de statut des tickets. Un ticket rouvert par le client puis résolu à nouveau "
            "a plusieurs lignes RESOLU.",
            [("ligne_id", "VARCHAR", "Identifiant de la ligne d'historique"),
             ("ticket_id", "VARCHAR", "Ticket concerné"),
             ("statut", "VARCHAR", "PRIS_EN_CHARGE, ATTENTE_CLIENT, RESOLU, ROUVERT ou CLASSE_SANS_OBJET"),
             ("horodatage", "TIMESTAMP", "Date et heure du changement de statut")],
            w["history"]),
    }


DEFINITION_MD = (
    "> **Définition validée par la direction.** Pour un mois M : on prend les tickets **ouverts dans M**, "
    "**hors tickets sans objet**, **hors comptes de test**. Un ticket est résolu en 48 h si sa **première** résolution "
    "(statut `RESOLU`) intervient **au plus tard 48 heures après son ouverture**. Un ticket **jamais résolu** compte comme "
    "un échec. Les tickets mis **en attente du client** **comptent** : le client, lui, attend une solution. Le taux est "
    "calculé sur l'ensemble des tickets du périmètre, tous centres confondus."
)

EXPLAIN = {
    "denominateur": ("La requête fait une **jointure interne** avec les résolutions : les tickets **jamais résolus** disparaissent "
                     "du dénominateur au lieu de compter comme des échecs. Le taux est flatteur exactement là où la situation est la pire : "
                     "plus il y a de tickets oubliés ou bloqués, plus l'écart grandit."),
    "rattachement": ("La requête filtre sur la **date de résolution** et non sur la **date d'ouverture**. Elle rattache donc au mois M des "
                     "tickets ouverts le mois précédent (souvent les plus lents, résolus début M) et renvoie au mois suivant les tickets "
                     "de M résolus après la fin du mois. Quand la performance change d'un mois à l'autre, l'indicateur mélange deux "
                     "mois ; au passage, les tickets jamais résolus disparaissent aussi."),
    "doublons": ("Un ticket rouvert par le client puis résolu à nouveau a **plusieurs lignes `RESOLU`**. La requête ne garde pas "
                 "la **première** résolution : soit elle prend la dernière (un ticket résolu en 48 h devient un échec parce que le "
                 "client l'a rouvert plus tard), soit elle compte chaque ligne de résolution (un ticket pèse deux fois). Il faut "
                 "ramener les données au grain de l'indicateur, **une ligne par ticket**, avant de calculer."),
    "exclusion_abusive": ("La requête exclut les tickets mis **en attente du client**, au motif que le délai lui serait « imputable ». Or la "
                          "définition dit que ces tickets comptent : le client attend une solution. Ce sont surtout des tickets lents ; les "
                          "retirer améliore l'indicateur sans rien améliorer pour le client. C'est la forme la plus courante de défaut "
                          "« politique » d'un KPI."),
    "exclusion_oubliee": ("La requête **oublie une exclusion** prévue par la définition (comptes de test ou tickets sans objet). Les "
                          "tickets fictifs de recette sont tous résolus vite et gonflent le taux ; les tickets sans objet ne sont jamais "
                          "résolus et comptent à tort comme des échecs."),
    "moyenne_ratios": ("La requête calcule un taux **par centre** puis en fait la **moyenne simple**. Le petit centre pèse alors autant "
                       "que le grand. La définition demande le taux sur l'ensemble des tickets, c'est-à-dire une moyenne **pondérée** par "
                       "le nombre de tickets. Une moyenne de ratios n'est presque jamais le ratio global."),
}

EXPLAIN_VARIANT = {
    ("exclusion_oubliee", "comptes_test"): (
        "La requête **oublie d'exclure les comptes de test** prévus par la définition. Les tickets fictifs de recette sont tous "
        "résolus vite : ils tirent le taux vers le haut, et d'autant plus que la recette a été active ce mois-là."),
    ("exclusion_oubliee", "sans_objet"): (
        "La requête **oublie d'exclure les tickets sans objet** prévus par la définition. Ces tickets, ouverts par erreur, ne sont "
        "jamais résolus : ils comptent à tort comme des échecs et tirent le taux vers le bas."),
}

TRANSFER = {
    "denominateur": "Dans un indicateur que vous suivez au travail, quels cas **n'arrivent jamais** jusqu'au calcul (dossiers ouverts, demandes sans clôture, cas abandonnés) ? Comptent-ils comme des échecs, ou disparaissent-ils ?",
    "rattachement": "Choisissez un indicateur mensuel de votre travail : à quelle date un cas y est-il rattaché (création, échéance, clôture) ? Que se passe-t-il pour un dossier ouvert fin de mois et clos début du mois suivant ?",
    "doublons": "Dans vos données, quelles entités peuvent avoir **plusieurs lignes** pour un même fait (réouvertures, reprises de données, corrections manuelles) ? À quel grain vos indicateurs sont-ils calculés, et qui l'a vérifié ?",
    "exclusion_abusive": "Avez-vous déjà vu un indicateur exclure des cas « non imputables » ? Qui a décidé de l'exclusion, et le client (ou l'utilisateur final) voit-il la même chose que l'indicateur ?",
    "exclusion_oubliee": "Votre entreprise a-t-elle des données de test, de recette ou internes dans ses bases de production ? Comment sont-elles repérées dans les indicateurs ?",
    "moyenne_ratios": "Où voyez-vous des moyennes de taux (par agence, par équipe, par produit) présentées comme un taux global ? Le résultat changerait-il si l'on pondérait par les volumes ?",
}


def generate(seed: int) -> Instance:
    r = rng_for(TYPE, seed)
    family = r.choice(FAMILIES)
    variant = {"doublons": r.choice(["derniere", "lignes"]), "exclusion_oubliee": r.choice(["comptes_test", "sans_objet"])}.get(family, "")
    year, month = 2026, r.randint(2, 11)
    for _attempt in range(40):
        w = _build(r, family, variant, year, month)
        answer, ok, n = correct_value(w)
        tables = tables_of(w)
        sql = _sql(family, variant, w["m1"], w["m2"])
        con = memory_db(tables)
        try:
            shown = float(con.execute(sql).fetchone()[0])
        finally:
            con.close()
        if abs(shown - answer) >= MIN_GAP:
            break
    else:  # pragma: no cover - les paramètres garantissent un écart en quelques tirages
        raise RuntimeError("kpi-douteux : aucun tirage avec un écart suffisant")
    mlabel = month_label(w["m1"])
    a, b = w["m1"].isoformat(), w["m2"].isoformat()
    prompt = (
        f"Le comité de direction d'un éditeur de logiciels suit chaque mois le **taux de résolution des tickets en 48 h** "
        f"de son service client. Pour **{mlabel}**, le tableau de bord affiche **{fr(shown, 2)} %**. La responsable qualité "
        "doute du chiffre et vous demande de le vérifier avant la réunion.\n\n"
        f"{DEFINITION_MD}\n\n"
        "La requête du tableau de bord est reproduite ci-dessous. Vous pouvez l'exécuter, puis interroger librement les trois "
        "tables de l'instance (`tickets`, `clients`, `historique_statuts`).\n\n"
        f"**Votre tâche** : trouvez en quoi la requête s'écarte de la définition, puis donnez la valeur **conforme à la définition** "
        f"pour {mlabel}, en %, avec deux décimales."
    )
    gap = answer - shown
    explanation = (
        f"**Défaut : {FAMILY_LABEL[family]}.** {EXPLAIN_VARIANT.get((family, variant), EXPLAIN[family])}\n\n"
        f"- Valeur du tableau de bord : **{fr(shown, 2)} %**\n"
        f"- Valeur conforme à la définition : **{fr(answer, 2)} %** ({ok} tickets résolus en 48 h sur {n})\n"
        f"- Écart : **{'+' if gap > 0 else ''}{fr(gap, 2)} points**\n\n"
        "Requête conforme (une façon de l'écrire) :\n\n"
        "```sql\n"
        "WITH premiere AS (\n"
        "  SELECT ticket_id, MIN(horodatage) AS resolu_le\n"
        "  FROM historique_statuts WHERE statut = 'RESOLU'\n"
        "  GROUP BY ticket_id\n"
        ")\n"
        "SELECT ROUND(100.0 * AVG(CASE WHEN p.resolu_le <= t.ouvert_le + INTERVAL 48 HOUR\n"
        "                             THEN 1 ELSE 0 END), 2)\n"
        "FROM tickets t\n"
        "JOIN clients cl ON cl.client_id = t.client_id\n"
        "LEFT JOIN premiere p ON p.ticket_id = t.ticket_id\n"
        f"WHERE t.ouvert_le >= TIMESTAMP '{a} 00:00:00'\n"
        f"  AND t.ouvert_le < TIMESTAMP '{b} 00:00:00'\n"
        "  AND NOT t.sans_objet AND NOT cl.compte_test;\n"
        "```\n\n"
        "**Méthode transférable** : avant de recalculer, lisez la requête clause par clause en face de la définition "
        "(population, date de rattachement, grain, exclusions, agrégation). Un seul écart suffit à déplacer le chiffre de plusieurs points. "
        "Les autres phénomènes présents dans les données (réouvertures, tickets sans objet, comptes de test, tickets jamais résolus…) "
        "étaient déjà bien traités par la requête, sauf celui-ci."
    )
    return Instance(
        type=TYPE, seed=seed, title=f"Le taux de résolution de {mlabel} est-il juste ?", prompt_md=prompt,
        question={"kind": "numeric", "label": f"Taux de résolution en 48 h conforme à la définition, {mlabel}", "unit": "%",
                  "tolerance": 0.15, "tolerance_kind": "abs", "placeholder": "ex. 91,37", "min": 0.0, "max": 100.0},
        answer=answer, explanation_md=explanation,
        concept={"label": "Construire un KPI", "href": "/docs/03-entreprises/construire-un-kpi.html"},
        transfer_question_md=TRANSFER[family],
        data={"kind": "sql", "tables": schema_of(tables), "dashboard_sql": sql, "dashboard_value": shown,
              "starter_sql": sql},
        meta={"family": family, "variant": variant, "month": w["m1"].isoformat(), "shown": shown, "ok": ok, "n": n,
              "params": w["params"]},
        tables=tables,
    )
