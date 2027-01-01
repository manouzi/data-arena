# SCELLÉ — conception du scénario « orvane-otd »

> Ne pas lire si vous jouez la mission ou si vous la testez en joueur. Propriétaire : Team Lead.
> Destinataires : Agent 1 (implémentation dans le moteur), Agent 2 (contenu, grille, corrigé, indices).

## Situation visible
Orvane Logistique (4 entrepôts, 4 transporteurs, ~1 800 commandes/jour à l'échelle normale) voit son OTD officiel (tableau `bi.kpi_otd_monthly`) passer d'environ **93–94 % en 2025** (hors creux de pic de fin d'année) à environ **79–80 % en mai 2026**. Le directeur général, Bastien Morand, demande un diagnostic et des décisions avant le comité de direction du **lundi 15 juin 2026**.

## Vérité : quatre causes qui interagissent (ordres de grandeur visés en mai 2026, échelle normale)

| # | id | Catégorie | Périmètre | Début | Effet visé |
|---|---|---|---|---|---|
| C1 | `cutoff_capacity` | capacité de préparation (déclenchée par une décision commerciale) | WH-NOR, équipe du soir | 2026-02-02 | ≈ −5 pts |
| C2 | `express_mix` | mix de la demande / promesse plus exigeante | segment B2B-KEY, niveau EXPRESS, tous entrepôts | 2026-02-02, montée progressive | ≈ −3 pts |
| C3 | `carrier_switch_htr` | transporteur | CAR-BRUME vers REG-HTR | 2026-03-02 | ≈ −3 pts |
| C4 | `tracking_duplicates` | qualité des données / mesure (apparent seulement) | flux CAR-COURLIS | 2026-04-07 | ≈ −2 à −3 pts sur l'OTD **officiel**, 0 sur l'OTD réel |

Le total officiel ≈ −13/−14 pts ; l'OTD « réel » (bonne définition) ≈ 82–83 % en mai 2026.

### C1 — heure limite repoussée, capacité du soir saturée (cause principale, systémique)
- Note commerciale du 2026-01-20 (document interne) : lancement de l'offre **« Engagement J+1 »** pour les grands comptes à partir du 2 février : commande passée avant **17 h** livrée le jour ouvré suivant. Auparavant, toutes les commandes : heure limite **14 h**, promesse **J+2 ouvrés**.
- Les commandes EXPRESS de 14 h à 17 h doivent être préparées par l'équipe du soir (14 h–22 h) et partir avec l'enlèvement transporteur de **19 h**. L'effectif du soir n'a pas changé.
- Règle de priorité « EXPRESS d'abord » : les commandes STANDARD déjà en attente glissent → l'OTD **STANDARD de WH-NOR baisse aussi** (effet de second ordre : on protège l'express en sacrifiant le standard).
- Boucle de renforcement retardée : surcharge → heures supplémentaires → fatigue → **absentéisme du soir à WH-NOR en hausse à partir de mars** (visible dans `hr.absences`) → capacité réelle en baisse → surcharge. Délai ≈ 3–6 semaines.
- Non-linéarité : le retard explose quand l'utilisation dépasse ≈ 90 % (lundis, fin de mois). La file d'attente s'accumule (stock) quand le flux d'entrée du soir dépasse la capacité.
- WH-NOR sert surtout REG-PLN et une partie de REG-VAL, et la majorité des grands comptes.

### C2 — effet de mix : la promesse s'est durcie
- La part d'EXPRESS dans les commandes passe de 0 % (janvier) à ≈ 25 % (mai), adoption progressive (courbe en S) par les grands comptes.
- À exécution égale, une promesse J+1 est plus difficile à tenir que J+2 : l'OTD du segment EXPRESS est structurellement plus bas (≈ 80–85 % même hors WH-NOR).
- Piège pédagogique : l'OTD **STANDARD hors WH-NOR est stable** ; la moyenne globale baisse en partie par composition (paradoxe de Simpson léger). Contribution mesurée par contrefactuel « pas d'offre EXPRESS » **en neutralisant C1** (ordre de décomposition expliqué dans le corrigé ; on présente une décomposition de Shapley sur les causes opérationnelles).

### C3 — changement de transporteur vers les Hautes-Terres (optimisation locale)
- Mémo achats du 2026-02-16 : à partir du 2 mars, les envois vers REG-HTR passent de CAR-CELER à **CAR-BRUME** (−11 % de coût par colis), « conforme au SLA » : le contrat Brume engage un **délai moyen** de 1,8 jour, sans engagement sur la dispersion.
- Réalité : délai moyen proche (≈ 1,9–2,0 j) mais **dispersion bien plus forte** (queue de distribution : p90 ≈ 3,5 j contre 2,2 j pour Celer) en région montagneuse ; plus d'échecs de livraison (`DELIVERY_FAILED`).
- Le KPI de coût des achats s'améliore, l'OTD global se dégrade, et des **pénalités contractuelles** des grands comptes de REG-HTR augmentent (coût caché qui annule une partie de l'économie).

### C4 — doublons d'événements de suivi (artefact de mesure)
- Journal des changements informatiques : le 2026-04-07, migration du connecteur de flux de suivi de CAR-COURLIS (ligne noyée parmi ~40 changements).
- Depuis, le connecteur **ré-émet** certains événements `DELIVERED` (≈ 18 % des colis Courlis) avec un horodatage de réception postérieur de 1 à 4 jours (`event_ts` = heure de ré-émission, `source_event_id` identique, `ingested_at` différent).
- La vue officielle `bi.v_otd_orders` prend la **date du dernier événement DELIVERED (MAX)** : ces colis paraissent en retard. Le bon calcul prend le premier DELIVERED (ou dédoublonne par `source_event_id`).
- Courlis transporte surtout du colis léger B2C (REG-LIT, REG-BAS). Fausse piste induite : « Courlis s'est effondré en avril ».

## Ambiguïtés de définition du KPI (à investiguer, plusieurs réponses valides)
- Dictionnaire des KPI (document interne) : « Taux de commandes livrées à la date promise ». Non précisé : mois de rattachement (commande, promesse ou livraison), traitement des commandes non livrées dont la promesse est dépassée (la vue officielle les **exclut** → biais optimiste, censure), commandes annulées (exclues, correct), livraisons partielles (une commande = une expédition dans ce monde, sauf rares scissions : ~1 %).
- Définitions de référence dans `truth.json` : `official` (MAX, rattachement mois de livraison, exclut non livrées), `first_delivered_by_delivery_month`, `first_delivered_by_promise_month_incl_open` (recommandée). La grille accepte toute définition explicitée et cohérente ; les valeurs attendues dépendent de la définition déclarée.

## Fausses pistes (réelles dans les données, mais pas la cause de la tendance)
1. **Nouveau responsable de WH-SUD** (arrivé le 2026-03-09, des collègues le mettent en cause dans la messagerie) : WH-SUD est stable.
2. **Tempête sur le Littoral** du 9 au 13 février 2026 : creux net mais transitoire (une semaine).
3. **Mise à jour du WMS à WH-EST** du 16 au 18 mars 2026 : 2 jours dégradés puis rattrapage.
4. **Hausse des retours** sur la catégorie « Petit électroménager » (défaut fournisseur, depuis mars) : sans lien avec l'OTD.
5. **Ruptures de stock** ponctuelles en janvier 2026 sur 2 références : léger, terminé avant la baisse.
6. **Pic de fin d'année 2025** : creux d'OTD en novembre–décembre 2025 (≈ 88–89 %), puis retour à la normale en janvier : montre qu'une baisse n'est pas toujours une tendance ; sert de point de comparaison.

## Interlocuteurs (intérêts divergents)
- **Bastien Morand**, directeur général : veut une réponse claire et des décisions chiffrées ; budget supplémentaire d'au plus **45 000 €/mois**.
- **Claire Vasseur**, directrice commerciale : a lancé l'offre J+1, convaincue que « ce sont les transporteurs » ; défend l'offre (elle a fait gagner deux grands comptes).
- **Hugo Lemaire**, directeur des opérations : « le commercial promet n'importe quoi » ; demande des intérimaires partout (solution coûteuse et diffuse).
- **Nadia Ferhat**, responsable achats transport : défend Brume, « conforme au SLA », économie de 11 %.
- **Julien Baret**, responsable BI : a construit le tableau de bord, défensif sur la définition, mais honnête si on lui montre une preuve ; connaît la migration Courlis sans en avoir mesuré l'effet.
- **Sofia Almeida**, cheffe d'équipe du soir à WH-NOR : sait que l'équipe est débordée depuis février ; n'ose pas le remonter ; ne répond qu'à des questions précises.
- **Marc Dupuis**, responsable de WH-SUD (le nouveau) : vexé d'être soupçonné, données à l'appui.

## Décisions proposées (D1…D10) et effets dans le moteur
| id | Décision | Effet modélisé | Coût mensuel indicatif |
|---|---|---|---|
| D1 | Renforcer l'équipe du soir de WH-NOR (+6 préparateurs) | capacité du soir +25 % à WH-NOR, effective après 2 semaines (recrutement/formation) | ≈ 19 000 € |
| D2 | Ramener l'heure limite EXPRESS à 15 h | moins de flux tardif ; part EXPRESS −20 % relatif (perte commerciale) | ≈ 9 000 € de marge perdue |
| D3 | Ajouter un enlèvement transporteur à 21 h à WH-NOR | commandes préparées entre 19 h et 21 h partent le jour même | ≈ 11 000 € |
| D4 | Revenir à CAR-CELER pour REG-HTR | annule C3 ; supprime l'économie | ≈ 14 000 € |
| D5 | Règle de priorité « date promise la plus proche » au lieu de « EXPRESS d'abord » | réduit le sacrifice du STANDARD, légère baisse de l'OTD EXPRESS | ≈ 0 € |
| D6 | Corriger la définition du KPI et dédoublonner le flux Courlis | supprime l'artefact (aucun effet opérationnel) | ≈ 1 000 € (une fois) |
| D7 | Renégocier le contrat Brume sur le 90e centile | dispersion réduite de moitié **après 2 mois** | ≈ 4 000 € |
| D8 | Intérimaires dans les 4 entrepôts (+10 % de capacité partout) | aide peu là où ce n'est pas le goulot | ≈ 38 000 € |
| D9 | Suspendre l'offre EXPRESS | annule C1 et C2, mais perte de revenus et risque grands comptes | ≈ 30 000 € de marge perdue + risque |
| D10 | Transférer des grands comptes de WH-NOR vers WH-EST | déplace la saturation vers WH-EST (dont l'équipe du soir est plus petite) | ≈ 6 000 € |

Le contrefactuel de juin à août 2026 calcule pour chaque combinaison : OTD réel, OTD officiel, coût, pénalités, heures supplémentaires, absentéisme, revenu. Les bonnes combinaisons sous budget (D5 + D3 ou D1, D6, D4 ou D7) existent et ne sont pas uniques. D8 et D10 illustrent « ajouter des ressources au mauvais endroit » et « déplacer le problème ».

## Indices (trois niveaux, coût affiché)
Niveau 1 : méthode (« segmentez avant de conclure », « vérifiez comment le KPI est calculé »). Niveau 2 : direction (« comparez les entrepôts par heure de création de commande »). Niveau 3 : quasi-réponse sur une cause. Agent 2 les écrit dans `hints.json`.
