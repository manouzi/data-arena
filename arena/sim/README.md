# `arena.sim` — moteur causal logistique

Moteur de simulation horaire d'un réseau d'entrepôts et de transporteurs. Il produit les **systèmes
sources** vus par le joueur (DuckDB, CONTRACTS §4), des **séries agrégées** rapides pour le laboratoire et
les contrefactuels (§3.2), et la **vérité scellée** d'une mission (`truth.json`, §6).

Le code est **générique** : il ne connaît ni les causes ni les fausses pistes d'une mission. Tout ce qui est
propre à un monde (entrepôts, transporteurs, calendrier, mécanismes datés, leviers, décisions) vient d'un
fichier de scénario :

| Scénario | Emplacement | Usage |
|---|---|---|
| `ecole` | `arena/sim/scenarios/ecole.json` (source : `scenarios/tools/build_ecole.py`) | laboratoire, portail, tests ; 2 entrepôts, aucune cause cachée |
| `orvane-otd` | `sealed/scenarios/orvane-otd.json` (source : `sealed/scenarios/tools/build_orvane_otd.py`) | mission scellée ; ne pas lire en joueur |

`ENGINE_VERSION = "logistics-1.0.0"` est écrit dans `manifest.json` et `truth.json`.

## API (CONTRACTS §3)

```python
from arena.sim import logistics
cfg = logistics.load_config(profile="demo", scenario="orvane-otd")
res = logistics.simulate(cfg, seed=20260603, start="2025-01-01", end="2026-05-31",
                         overrides=None, outputs="tables")     # ou "series"
logistics.write_duckdb(res, "data/demo/arena.duckdb")
logistics.write_truth(res, cfg, "data/demo/truth.json")
logistics.levers(cfg)                                        # leviers publiés (id, label, type, default, min/max/options…)
logistics.evaluate_decisions(cfg, ["D1", "D5"], n_seeds=20)   # médiane, p10–p90, « ne rien faire » apparié
logistics.fingerprint(res)                                    # empreinte SHA-256 des tableaux logiques
```

En ligne de commande :

```bash
uv run python -m arena.sim generate --profile demo --seed 20260603 --out data/demo   # arena.duckdb, truth.json, manifest.json
uv run python -m arena.sim generate --profile normal --out data/normal                  # vérité essentielle, décisions à la demande
uv run python -m arena.sim warm-cache --profile demo                                  # précalcule en cache les combinaisons de référence
uv run python -m arena.sim series --scenario ecole --profile demo --months 6          # mesure du mode séries
uv run python -m arena.sim evaluate D1 D5 --seeds 20                                   # évaluation d'un ensemble de décisions
```

`evaluate_decisions` utilise un `ProcessPoolExecutor` (au plus 4 processus, un tiers des cœurs). Sous
Python 3.14, la méthode de démarrage est `forkserver` : un script qui l'appelle doit protéger son code par
`if __name__ == "__main__":`.

## Architecture

```
calendar.py   jours ouvrés, jours de livraison (lun.–sam.), jours fériés d'Esterre, heure d'été (décalage UTC)
params.py     profils, chargement du scénario, grammaire des leviers, résolution des overrides
engine.py     tirages (CRN) → commandes → lignes → stocks → effectifs → file de préparation → enlèvements
              → transit et tentatives → mesure (événements de suivi) → retours
kpi.py        trois définitions de l'OTD, censure à la date d'observation, agrégats mensuels par dimension
series.py     séries journalières et mensuelles (laboratoire, contrefactuels)
tables.py     écriture DuckDB (schémas erp, wms, tms, hr, ref, bi), COMMENT sur chaque table et colonne, défauts
truth.py      Shapley, contrefactuels des fausses pistes, évaluation multi-graines des décisions, truth.json
logistics.py  façade publique
__main__.py   CLI
```

Chaîne de causalité, dans l'ordre d'exécution :

1. **Tirages en amont.** Pour chaque jour et chaque famille (nombre de commandes, attributs de commande, lignes,
   expédition, retours, défauts, RH, clients), un générateur `numpy.random.default_rng([graine, famille, jour])`.
   Les commandes sont tirées au volume maximal (`volume_headroom`) puis **amincies** par une uniforme propre à
   chaque candidate. Ainsi un levier de volume, d'heure limite ou d'adoption ne redistribue pas les tirages
   des autres commandes.
2. **Commandes.** Intensité = base × jour de semaine × mois × férié × croissance × jours spéciaux ; heure de
   passage selon un profil horaire par segment ; niveau de service (adoption logistique datée) ; date promise
   = heure limite + délai en jours ouvrés de livraison ; annulations (≈ 1 %).
3. **Stocks.** Politique (s, S) adaptative par (entrepôt, article), stock de sécurité sur variabilité composée,
   délai fournisseur ; une ligne non disponible retarde la libération de sa commande (courbes cumulées).
4. **Effectifs.** Titulaires + intérimaires (saison), absentéisme = base × jour × mois + terme de fatigue décalé :
   `F ← F + (charge − F)/τ`, charge = ratio d'heures sup. + excès d'utilisation ; absence(d) = base + min(max,
   gain × (F(d − lag) − seuil)⁺). Une uniforme par (jour, poste) : les mêmes personnes manquent d'un scénario à
   l'autre tant que le taux est le même. La grille des tirages est **fixe** (400 postes par équipe, 4 équipes
   par site, position = (site, équipe, poste)) : modifier l'effectif d'une équipe ne décale jamais les tirages d'une
   autre équipe ni d'un autre site (testé dans `tests/sim/test_crn_sites.py`). Boucle d'équilibrage optionnelle : renfort intérimaire réactif quand
   l'en-cours reste élevé plusieurs jours.
5. **File de préparation.** Modèle fluide heure par heure, par classes (date promise × rang de service),
   FIFO dans une classe. Capacité horaire = présents × productivité × échelle × incident. Heures supplémentaires :
   après la dernière équipe, au prorata de `ot_max_hours`, avec un **plafond réel de 24 h − fin de la dernière
   équipe** (2 h quand l'équipe du soir finit à 22 h), car la file est simulée jour par jour. Règles :
   `service_first` (rang puis date promise) et `earliest_due` (date promise puis ancienneté). Heures
   supplémentaires jusqu'à `ot_max_hours` après la dernière équipe. Fin de préparation de chaque commande par
   interpolation sur les courbes cumulées servies (`searchsorted`).
6. **Enlèvements et transport.** Départ au premier enlèvement après préparation + tampon ; transporteur par
   règles (segment, niveau, région) et réaffectations datées ; transit lognormal
   `T = p50 · exp(σ z)`, `σ = ln(p90/p50)/1,2816`, jours de livraison `max(1, ⌈T⌉)` + exceptions ; jusqu'à
   3 tentatives puis retour expéditeur ; modificateurs et incidents datés ; fractionnements rares.
7. **Mesure.** Événements de suivi (PICKED_UP, IN_TRANSIT, OUT_FOR_DELIVERY, FAILED_ATTEMPT, DELIVERED,
   RETURNED) ; réémissions de connecteur datées (doublons DELIVERED 1 à 4 jours plus tard) ; censure à la date
   d'observation.
8. **Argent.** Coûts : préparation (titulaires), intérim, heures sup. (majoration), transport, pénalités
   contractuelles, coûts fixes des décisions, et forfait `structure` (personnel hors préparation, sites, siège).
   Revenus : prix par commande (segment + prime de niveau de service) et forfait `fixed_revenue_eur_month`
   (stockage, services, refacturation). Tout est exprimé **en équivalent entreprise entière** : les effectifs sont
   réels et les flux proportionnels au volume sont divisés par l'échelle du profil, si bien que les montants ne
   dépendent pas du profil (testé à 2 % près). Calage orvane : CA 2025 ≈ 118,3 M€, marge opérationnelle 2025
   4,1 % (demo et normal), comme les chiffres clés du monde. École : marge sur coûts directs ≈ 4 % (CA ≈ 650 k€/mois,
   prix 29 € par commande professionnelle et 16 € par commande particulier, sans forfait de structure) ; elle
   monte avec le volume (effectifs fixes) et baisse avec les effectifs ou les heures supplémentaires. Les forfaits sont identiques dans tout
   contrefactuel : ils n'entrent pas dans les écarts.

### Profils

`demo` 0,15 · `normal` 1,0 · `avance` 3,0 · `volumineux` 10,0. La structure est identique. Les effectifs
restent à leur valeur réelle (lisible par le joueur) ; c'est la productivité qui est multipliée par l'échelle,
pour que le taux d'utilisation ne dépende pas du profil.

## Leviers

Grammaire du scénario : `apply: [{op: set|append, path, value}]`, `value` = `"$value"` ou
`"@effective[+N]"` (date d'effet, éventuellement décalée). Chemins : `world.warehouses[WH-A].shifts[SOIR].headcount`
(sélection par `code`/`id` ou par indice). Clés spéciales d'`overrides` : `_effective_from` (date d'effet des
leviers datés), `_disable_causes`, `_disable_mechanisms` (réservées à la vérité).

Leviers du scénario `ecole` : `headcount.WH-A.MATIN|SOIR`, `headcount.WH-B.MATIN|SOIR`, `productivity.WH-A`,
`volume_multiplier` (≤ `volume_headroom` = 1,6), `priority_rule`, `express_enabled`, `express_cutoff_hour`,
`pickup_hours.WH-A`, `fatigue_gain`, `ot_max_hours` (site A, 0 à 2 h), `ot_max_hours.WH-B`,
`staff_transfer.SOIR.WH-B.WH-A` (préparateurs du soir déplacés de B vers A, négatif pour l'inverse ; effectif
total constant), `reactive_temps` (renfort intérimaire réactif), `transit_dispersion.CAR-ECO`. Opérations de la
grammaire : `set`, `append`, `mul`, `add`, `sub`. Il n'existe **pas** de levier « objectif d'utilisation » qui
piloterait les effectifs : on le représente en choisissant les effectifs correspondants (expérience
`indicateur-utilisation` du laboratoire).

## Séries (`outputs="series"`)

`res.series = {"dates": [...], "values": {clé: liste journalière}, "months": [...], "monthly": {clé: liste}}`.

| Clé | Sens |
|---|---|
| `orders`, `orders_cancelled` | commandes créées, annulées (par jour de création) |
| `otd_true`, `otd_official`, `otd_first_by_delivery` (+ `_n`) | OTD des trois définitions (%) et effectifs |
| `otd_true.<NIVEAU>`, `share_orders.<NIVEAU>` | OTD réel et part des commandes par niveau de service |
| `otd_true.<ENTREPÔT>` | OTD réel par entrepôt |
| `backlog_eod.<ENTREPÔT>` | lignes en attente de préparation à minuit |
| `utilization.<ENTREPÔT>.<ÉQUIPE>` | lignes servies / capacité de l'équipe |
| `overtime_hours`, `overtime_hours.<ENTREPÔT>` | heures supplémentaires |
| `picked_orders.<ENTREPÔT>`, `picked_lines.<ENTREPÔT>` | débit : commandes et lignes préparées par jour (échelle entreprise) |
| `sojourn_hours.<ENTREPÔT>`, `sojourn_hours_orders.<ENTREPÔT>` | temps de séjour moyen dans la file (libération → fin de préparation), pondéré par les lignes / par commande |
| `wip_lines_mean.<ENTREPÔT>` | en-cours moyen de la file (lignes, moyenne des 24 h) ; loi de Little : ≈ `picked_lines`/24 × `sojourn_hours` (écart ≈ 5 % dû à l'échantillonnage horaire) |
| `absenteeism_rate`, `absenteeism_rate.<ENTREPÔT>.<ÉQUIPE>` | taux d'absence (%) |
| `present_headcount.<ENTREPÔT>.<ÉQUIPE>` | présents |
| `transit_days_p50|p90.<TRANSPORTEUR>.<RÉGION>` | délai remise → première présentation (mensuel seulement) |
| `cost_by_component.{labour,temps,overtime,carrier,penalties,fixed}`, `cost_total` | coûts (€) |
| `penalties`, `revenue`, `margin` | pénalités, revenus, marge (€) |

## Définitions de l'OTD (`kpi.py`)

- `official` : dernier DELIVERED reçu par commande (doublons compris), mois de livraison, commandes non livrées exclues.
- `first_delivered_by_delivery_month` : premier DELIVERED de chaque expédition, mois de livraison.
- `first_delivered_by_promise_month_incl_open` (**OTD réel**) : premier DELIVERED, mois de la date promise,
  commandes échues non livrées comptées en retard.

## Vérité et attribution (`truth.py`)

- **Causes opérationnelles** : valeur de Shapley sur toutes les coalitions (2ⁿ simulations, mêmes tirages).
  Convention : la somme des contributions est **exactement** `OTD(scénario) − OTD(aucune cause)` (testé).
  Une décomposition séquentielle (ordre `attribution_order`) est fournie pour comparaison : elle attribue
  l'interaction au dernier entré.
- **Cause de mesure** : `officiel(scénario) − officiel(mesure corrigée)`, le monde physique étant identique.
- **Fausses pistes** : contrefactuel mécanisme neutralisé (ou simple observation), effet mensuel, drapeau `transient`.
- **Décisions** (à la demande : `arena.sim.evaluate_decisions(profile, scenario, decisions, start, end, seeds)`,
  appelé par l'API à la soumission ; cache disque `$ARENA_DATA_DIR/<profil>/cache/`, une entrée par (graine,
  combinaison), clé = version du moteur + empreinte du scénario ; préchauffage depuis `evaluation_warmup_start`
  = 2025-10-01) : juin–août, N graines (20 par défaut, profil demo), comparaison **appariée** à « ne rien faire »
  sur les mêmes graines ; médiane et p10–p90 de chaque indicateur et de chaque écart ; coût budgétaire selon la
  règle du scénario ; cache en mémoire.

## Mesures (graine 20260603, machine de la station, 12 cœurs, plafond mémoire 7,6 Gio par cgroup)

Génération = simulation + DuckDB + vérité essentielle (les décisions sont évaluées à la demande).

| Mesure | demo | normal | avance |
|---|---|---|---|
| Commandes (17 mois) | 140 805 (273/jour) | 939 545 (1 821/jour) | 2 819 659 (5 465/jour) |
| Événements de suivi | 1,14 M | 7,62 M | 22,9 M |
| Simulation complète (`tables`) | 1,1 s | 3,8 s | 11,6 s |
| Écriture DuckDB | 5,3 s, 42 Mio | 21 s, 236 Mio | 51 s, 680 Mio |
| Vérité essentielle (Shapley 2³ + mesure + 4 fausses pistes, en parallèle) | 6,2 s | 38 s | 38 s (contrefactuels au profil normal) |
| **Génération totale** | **12,5 à 15 s** | **63 s** | **100 s** |
| Mémoire maximale du processus principal | 0,7 Gio | 1,8 Gio | 3,9 Gio |
| `series` 6 mois (`ecole` / `orvane-otd`) | 0,16 s / 0,27 s | — | — |
| `evaluate_decisions`, 1 ensemble, 20 graines, sans cache | 8 à 10 s | — | — |
| idem, cache disque présent | < 0,2 s | — | — |
| Suite `tests/sim` (30 tests) | 23 s | — | — |

Leviers de mémoire : les événements de suivi sont construits et écrits par blocs de 250 000 expéditions, les tables
par blocs d'un million de lignes (`memory_limit` DuckDB 2 Go, débordement sur disque) ; le parallélisme est borné à
≈ 4 Gio pour les processus auxiliaires (4 au profil demo, 2 au normal, 1 au-delà). Au-delà du profil normal, les
contrefactuels de la vérité sont calculés au profil normal (les KPI restent exacts, calculés sur les données
écrites ; `truth.json` l'indique par `counterfactual_profile`). `volumineux` (10,0) n'est pas mesuré : environ
10 M de commandes, 75 M d'événements, mémoire principale estimée à 12 Gio — il faudrait simuler par blocs de mois
(état de file, stocks et fatigue reportés d'un bloc à l'autre).

Ancienne mesure (vérité avec les 14 ensembles de décisions précalculés) : ≈ 150 s au profil demo, d'où la
séparation en deux étages (`generate --with-decisions` reste disponible, ainsi que `warm-cache`).

## Hypothèses

- Mathématiques : processus de Poisson non homogènes (amincissement), file fluide à capacité horaire déterministe
  conditionnellement aux présents, transit lognormal à queue (p50, p90) plus exceptions, absences de Bernoulli par
  poste, fatigue en lissage exponentiel. Pas d'équilibre imposé : les effets non linéaires (saturation) émergent.
- Métier : préparation par lignes, équipes matin et soir, enlèvements à heures fixes, pas de livraison le dimanche,
  délai promis en jours ouvrés, pénalités contractuelles par niveau de service pour les grands comptes.

## Limites

- File fluide : pas de tournées de préparation, d'interruptions ni de compétences individuelles.
- Les stocks ne suivent ni emplacements ni lots ; réapprovisionnement sans rupture fournisseur hors incidents datés.
- Les clients ne réagissent pas au retard (pas d'attrition endogène) ; les transporteurs n'ont pas de capacité finie.
- L'évaluation des décisions est faite au profil demo (bruit d'échantillonnage plus fort qu'au profil normal,
  d'où la médiane et l'intervalle p10–p90).
- Certains états extrêmes (entrepôt saturé) provoquent des arriérés croissants sans mécanisme de rejet des commandes.
- Règle de priorité « date promise d'abord » : effet quasi nul dans ce modèle. Une commande STANDARD non préparée
  le soir part le lendemain matin, quand l'équipe du matin a de la marge, donc elle reste à l'heure ; les retards
  STANDARD viennent du transport. Pour que la règle compte, il faudrait un matin saturé ou des promesses STANDARD
  à J+1 : ce n'est pas le cas dans le monde calibré, et rien n'a été forcé.
