---
title: "Corrigé — Treize points de moins (mission orvane-otd)"
author: "Agent 2 — métier et pédagogie"
date: "2027-01-01"
kind: "corrigé"
sealed: true
---

# Corrigé : Treize points de moins

> **Scellé.** Ce corrigé n'est affiché qu'après la soumission du livrable. Les valeurs chiffrées de ce corrigé sont calculées par le simulateur pour **votre** profil de données. Les ordres de grandeur écrits en toutes lettres (« environ huit points ») ont été mesurés sur le profil de démonstration ; ils peuvent varier légèrement selon le profil.

## 1. En deux minutes

Le tableau de bord affichait {{truth.kpi.definitions.official.monthly.2026-05}} % en mai 2026. Corrigée, la ponctualité réelle (premier événement de livraison, rattachement au mois de la date promise, commandes en souffrance comptées en retard) est de {{truth.kpi.definitions.first_delivered_by_promise_month_incl_open.monthly.2026-05}} %. Sans aucune des causes, elle serait restée autour de {{truth.attribution.otd_true_no_cause.2026-05}} %.

Quatre phénomènes expliquent l'écart :

| | Cause | Où | Depuis | Poids en mai (pts), moyenne des ordres (Shapley) | Poids en retrait séquentiel |
|---|---|---|---|---|---|
| C2 | La promesse J+1 est plus difficile à tenir, et sa part monte jusqu'à près de 30 % des commandes | EXPRESS, grands comptes | février, progressif | {{truth.causes.express_mix.contribution_pts.2026-05|abs}} | {{truth.causes.express_mix.contribution_pts_sequential.2026-05|abs}} |
| C1 | À Ferlac, les commandes EXPRESS reçues entre 14 h et 17 h ratent de plus en plus le départ de 19 h ; l'équipe du soir, non renforcée, s'épuise | WH-NOR, équipe du soir | février 2026 | {{truth.causes.cutoff_capacity.contribution_pts.2026-05|abs}} | {{truth.causes.cutoff_capacity.contribution_pts_sequential.2026-05|abs}} |
| C3 | Les Hautes-Terres passent entièrement chez un transporteur moins cher, conforme en moyenne mais irrégulier | CAR-BRUME × REG-HTR | mars 2026 | {{truth.causes.carrier_switch_htr.contribution_pts.2026-05|abs}} | {{truth.causes.carrier_switch_htr.contribution_pts_sequential.2026-05|abs}} |
| C4 | Doublons d'événements de livraison depuis une migration de connecteur, amplifiés par le calcul de la vue officielle | flux CAR-COURLIS | avril 2026 | {{truth.causes.tracking_duplicates.contribution_pts_by_definition.official.2026-05|abs}} (officiel seulement) | — |

Deux leçons dominent cette mission. D'abord, **C1 et C2 ne s'additionnent pas** : la saturation du soir n'existe qu'à cause du volume EXPRESS, si bien que le poids de chacune dépend de la méthode d'attribution. Ensuite, **la meilleure décision agit sur la promesse, pas sur les moyens** : avancer l'heure limite EXPRESS à 15 h rapporte plus que n'importe quel renfort, et changer la règle de priorité ne rapporte rien.

## 2. Ce qui s'est réellement passé

**Novembre-décembre 2025.** Le pic de fin d'année fait baisser l'indicateur, comme chaque année ; il remonte en janvier. Rien d'anormal : ce creux sert de point de comparaison. Janvier 2026 reste un peu bas (deux ruptures de stock ponctuelles, réglées mi-janvier).

**20 janvier 2026.** La direction commerciale annonce l'offre « Engagement J+1 » : pour les grands comptes, une commande reçue avant 17 h est livrée le lendemain. Jusque-là, toutes les commandes avaient une heure limite à 14 h et une promesse à J+2. La note affirme que l'impact opérationnel est faible : elle raisonne sur un **volume** (5 à 8 % des commandes), pas sur **l'heure** à laquelle il arrive, ni sur la vitesse d'adoption.

**2 février.** L'offre démarre. L'adoption est beaucoup plus rapide que prévu : les grands comptes passent environ les trois quarts de leurs commandes en EXPRESS dès avril, et l'EXPRESS approche 30 % de toutes les commandes en mai. C'est l'**effet de mix** (C2) : même exécutée correctement, une promesse J+1 n'est tenue qu'à 65–78 % hors Ferlac, contre plus de 90 % pour le J+2. La moyenne baisse mécaniquement.

**Février-mai, à Ferlac.** Ferlac sert la majorité des grands comptes. Les commandes EXPRESS reçues entre 14 h et 17 h doivent être préparées par l'équipe du soir et partir à 19 h. L'effectif planifié du soir n'a pas changé. En février, presque toutes partent le jour même ; en mai, à peine une sur deux. L'EXPRESS de Ferlac tombe autour de 60 %. Pour tenir, l'équipe fait des heures supplémentaires (multipliées par plus de trois entre janvier et mai) ; la fatigue s'accumule ; à partir de mars, les absences du soir montent, de 15 % à plus de 20 % de l'effectif planifié. Moins de présents, c'est plus de surcharge : la **boucle de renforcement** (C1) s'installe.

Le STANDARD de Ferlac, lui, ne se dégrade pas. Les commandes STANDARD reçues l'après-midi sont toutes reportées au lendemain (la règle « EXPRESS d'abord » joue), mais leur promesse à J+2 absorbe le report : elles restent à l'heure. Les clients le perçoivent (« le standard arrive plus tard qu'avant ») sans que l'indicateur le voie.

**9-13 février.** Une tempête coupe le Littoral quelques jours. Creux net, rattrapé la semaine suivante.

**2 mars.** Pour tenir son objectif de −8 % sur le coût par colis, la responsable achats bascule sur Brume la part des Hautes-Terres encore confiée à Celer (environ 60 %). Les deux contrats ont la même clause : délai **moyen** de 2,0 jours, calculé par trimestre, jusqu'à la **première présentation**. Brume tient cette moyenne ; mais en montagne, son délai médian est d'environ deux jours contre un pour Celer, son 90e centile autour de cinq jours contre moins de trois, et ses échecs de livraison sont plusieurs fois plus fréquents. Le contrat est respecté, le service ne l'est pas (C3). Les pénalités des grands comptes de la région montent ; elles sont comptabilisées en réduction du chiffre d'affaires et n'apparaissent pas dans l'indicateur des achats. Saint-Aubrac et Morvel, qui expédient beaucoup vers les Hautes-Terres, voient leur ponctualité baisser sans rien avoir changé.

**9 mars.** Arrivée d'un nouveau responsable à Saint-Aubrac. Hors Hautes-Terres, la ponctualité du site est stable avant et après son arrivée : la baisse de son OTD global vient de ses destinations et de son mix, pas de son management.

**16-18 mars.** Montée de version du WMS à Morvel : deux jours dégradés, rattrapés.

**7 avril.** La DSI migre le connecteur de suivi de Courlis Express. Le changement « fonctionne » selon ses critères, mais le connecteur réémet une partie des événements `DELIVERED` ({{truth.anomalies.tracking_duplicates.count}} réémissions sur la période, environ 15 % des colis Courlis), un à quatre jours après le premier, avec le même `source_event_id`. La vue officielle retient le **dernier** événement de livraison : des colis livrés à temps comptent en retard (C4). Le service client entend des destinataires perdus et conclut que « Courlis s'est dégradé ». C'est faux : Courlis livre comme avant.

**Mai.** L'indicateur officiel est à la fois trop pessimiste (doublons) et légèrement optimiste (les commandes en souffrance sont absentes du dénominateur). Au total, il est de {{truth.kpi.official_minus_true_pts.2026-05|abs}} points sous la ponctualité réelle.

## 3. Le schéma des données utilisé par les requêtes

Colonnes utilisées (dictionnaire complet : `GET /api/sql/schema`) :

- `erp.orders` : `order_id`, `customer_id`, `warehouse_id`, `service_level`, `created_at` (heure locale), `promised_date`, `status` (`CANCELLED` pour les annulées)
- `erp.customers` : `customer_id`, `segment` ; `erp.products` : `product_id`, `category` ; `erp.order_lines` : `order_id`, `product_id` ; `erp.returns` : `order_id`
- `tms.shipments` : `shipment_id`, `order_id`, `carrier_id`, `region_id`, `handed_over_at` (**UTC**)
- `tms.tracking_events` : `shipment_id`, `event_type`, `event_ts` (**UTC**), `source_event_id`, `ingested_at`
- `hr.staff_roster` : `date`, `warehouse_id`, `shift` (`MATIN` ou `SOIR`), `planned_headcount`, `present_headcount`, `overtime_hours` ; `hr.absences` : `date`, `warehouse_id`, `shift`
- `ref.calendar` : `date`, `utc_offset_min` (décalage entre l'heure locale et l'UTC)
- `bi.kpi_otd_monthly` : `month` (texte `AAAA-MM`), `otd_pct`

Le mélange d'UTC et d'heure locale est une anomalie réelle des données. La vue officielle compare la date UTC de livraison à la date promise ; les requêtes de ponctualité ci-dessous font de même pour rester comparables. Seule R8, qui compare une heure de remise à une heure de commande, convertit en heure locale.

## 4. Les requêtes de référence (DuckDB)

### R1. Lire le tableau de bord officiel

```sql
SELECT month, otd_pct
FROM bi.kpi_otd_monthly
ORDER BY month;
```

### R2. Reproduire le chiffre officiel à partir des sources

On refait exactement ce que fait la vue : dernier `DELIVERED` sur toutes les expéditions de la commande, mois de livraison, annulations exclues, commandes sans livraison absentes.

```sql
WITH delivered AS (
    SELECT s.order_id, MAX(e.event_ts) AS delivered_ts
    FROM tms.tracking_events e
    JOIN tms.shipments s USING (shipment_id)
    WHERE e.event_type = 'DELIVERED'
    GROUP BY s.order_id
)
SELECT strftime(CAST(d.delivered_ts AS DATE), '%Y-%m')                     AS month,
       COUNT(*)                                                           AS orders_delivered,
       ROUND(100.0 * AVG(CASE WHEN CAST(d.delivered_ts AS DATE) <= o.promised_date
                              THEN 1 ELSE 0 END), 3)                      AS otd_official_recomputed
FROM erp.orders o
JOIN delivered d USING (order_id)
WHERE o.status <> 'CANCELLED'
GROUP BY 1
ORDER BY 1;
```

Comparez à R1 mois par mois : les valeurs doivent être identiques.

### R3. Combien de livraisons par colis ?

```sql
WITH deliv AS (
    SELECT e.shipment_id, s.carrier_id,
           strftime(MIN(e.event_ts), '%Y-%m') AS month,
           COUNT(*)                           AS n_delivered_events
    FROM tms.tracking_events e
    JOIN tms.shipments s USING (shipment_id)
    WHERE e.event_type = 'DELIVERED'
    GROUP BY e.shipment_id, s.carrier_id
)
SELECT carrier_id, month,
       COUNT(*)                                                     AS shipments,
       ROUND(100.0 * AVG(CASE WHEN n_delivered_events > 1 THEN 1 ELSE 0 END), 1) AS pct_multi_delivered
FROM deliv
GROUP BY carrier_id, month
ORDER BY carrier_id, month;
```

La colonne `pct_multi_delivered` est nulle partout, sauf pour CAR-COURLIS à partir d'avril 2026 (environ 15 %).

### R4. Examiner les doublons

```sql
SELECT e.shipment_id, e.source_event_id, e.event_ts, e.ingested_at,
       e.event_ts - MIN(e.event_ts) OVER (PARTITION BY e.shipment_id) AS ecart_au_premier
FROM tms.tracking_events e
JOIN tms.shipments s USING (shipment_id)
WHERE e.event_type = 'DELIVERED'
  AND s.carrier_id = 'CAR-COURLIS'
  AND e.shipment_id IN (
        SELECT shipment_id FROM tms.tracking_events
        WHERE event_type = 'DELIVERED'
        GROUP BY shipment_id HAVING COUNT(*) > 1)
ORDER BY e.shipment_id, e.event_ts
LIMIT 50;
```

Même `source_event_id`, `ingested_at` différents, second horodatage postérieur d'un à quatre jours : ce sont des réémissions, pas de nouvelles livraisons. Le premier `DELIVERED` est le bon.

### R5. Trois définitions côte à côte

```sql
WITH ship_deliv AS (
    SELECT shipment_id,
           MIN(event_ts) AS first_ts,
           MAX(event_ts) AS last_ts
    FROM tms.tracking_events
    WHERE event_type = 'DELIVERED'
    GROUP BY shipment_id
),
order_deliv AS (
    SELECT s.order_id,
           MAX(d.first_ts)                              AS first_ts,
           MAX(d.last_ts)                               AS last_ts,
           COUNT(*) FILTER (WHERE d.first_ts IS NULL)   AS n_open
    FROM tms.shipments s
    LEFT JOIN ship_deliv d USING (shipment_id)
    GROUP BY s.order_id
),
base AS (
    SELECT o.order_id, o.promised_date,
           CASE WHEN COALESCE(d.n_open, 1) = 0 THEN d.first_ts END AS first_ts,
           CASE WHEN COALESCE(d.n_open, 1) = 0 THEN d.last_ts  END AS last_ts
    FROM erp.orders o
    LEFT JOIN order_deliv d USING (order_id)
    WHERE o.status <> 'CANCELLED'
),
official AS (          -- dernier DELIVERED, mois de livraison, non livrées exclues
    SELECT strftime(last_ts, '%Y-%m') AS month,
           100.0 * AVG(CASE WHEN CAST(last_ts AS DATE) <= promised_date THEN 1 ELSE 0 END) AS otd
    FROM base WHERE last_ts IS NOT NULL GROUP BY 1
),
first_by_delivery AS ( -- premier DELIVERED, mois de livraison, non livrées exclues
    SELECT strftime(first_ts, '%Y-%m') AS month,
           100.0 * AVG(CASE WHEN CAST(first_ts AS DATE) <= promised_date THEN 1 ELSE 0 END) AS otd
    FROM base WHERE first_ts IS NOT NULL GROUP BY 1
),
first_by_promise AS (  -- premier DELIVERED, mois de la date promise, non livrées = en retard
    SELECT strftime(promised_date, '%Y-%m') AS month,
           100.0 * AVG(CASE WHEN first_ts IS NOT NULL
                             AND CAST(first_ts AS DATE) <= promised_date THEN 1 ELSE 0 END) AS otd
    FROM base
    WHERE promised_date <= DATE '2026-05-31'
    GROUP BY 1
)
SELECT p.month,
       ROUND(o.otd, 2) AS otd_official,
       ROUND(f.otd, 2) AS otd_first_by_delivery_month,
       ROUND(p.otd, 2) AS otd_first_by_promise_month_incl_open
FROM first_by_promise p
LEFT JOIN official o          USING (month)
LEFT JOIN first_by_delivery f USING (month)
ORDER BY p.month;
```

Valeurs de référence pour mai 2026 :

| Définition | Mai 2026 |
|---|---|
| Officielle | {{truth.kpi.definitions.official.monthly.2026-05}} % |
| Premier DELIVERED, mois de livraison | {{truth.kpi.definitions.first_delivered_by_delivery_month.monthly.2026-05}} % |
| Premier DELIVERED, mois de la promesse, non livrées comptées (recommandée) | {{truth.kpi.definitions.first_delivered_by_promise_month_incl_open.monthly.2026-05}} % |

(Cette requête exige que toutes les expéditions d'une commande soient livrées ; pour les rares commandes scindées, elle peut s'écarter de quelques centièmes de R2.)

Pourquoi la troisième est recommandée : elle répond à la question du client (« ma commande promise en mai est-elle arrivée à temps ? »), elle ne dépend pas de la date à laquelle un transporteur réémet un événement, et une commande en souffrance ne disparaît pas du calcul. Son inconvénient : le mois ne peut être clôturé qu'une fois les dates promises passées. C'est un arbitrage explicite, pas un détail.

### R6. Où la baisse se concentre : entrepôt × niveau de service

Toutes les requêtes suivantes utilisent la définition recommandée.

```sql
WITH ship_first AS (
    SELECT shipment_id, MIN(event_ts) AS first_ts
    FROM tms.tracking_events WHERE event_type = 'DELIVERED'
    GROUP BY shipment_id
),
order_deliv AS (
    SELECT s.order_id, MAX(f.first_ts) AS first_ts,
           COUNT(*) FILTER (WHERE f.first_ts IS NULL) AS n_open
    FROM tms.shipments s LEFT JOIN ship_first f USING (shipment_id)
    GROUP BY s.order_id
),
base AS (
    SELECT o.order_id, o.warehouse_id, o.service_level, o.created_at, o.promised_date,
           c.segment,
           CASE WHEN COALESCE(d.n_open, 1) = 0
                 AND CAST(d.first_ts AS DATE) <= o.promised_date THEN 1 ELSE 0 END AS on_time
    FROM erp.orders o
    JOIN erp.customers c USING (customer_id)
    LEFT JOIN order_deliv d USING (order_id)
    WHERE o.status <> 'CANCELLED' AND o.promised_date <= DATE '2026-05-31'
)
SELECT strftime(promised_date, '%Y-%m') AS month, warehouse_id, service_level,
       COUNT(*) AS orders, ROUND(100.0 * AVG(on_time), 1) AS otd
FROM base
WHERE promised_date >= DATE '2025-10-01'
GROUP BY ALL
ORDER BY warehouse_id, service_level, month;
```

Ce qu'on doit voir :
- l'**EXPRESS de Ferlac** s'effondre de mars à mai (vers 60 %) ;
- l'EXPRESS des autres sites est bas (65–78 %) mais ne s'effondre pas : c'est la difficulté propre d'une promesse J+1 ;
- le **STANDARD de Ferlac** ne baisse pas, il progresse même légèrement ;
- le STANDARD de Saint-Aubrac baisse légèrement à partir de mars : à vérifier par destination (R12) ;
- le STANDARD de Port-Ilien plonge en février (la tempête) puis revient.

### R7. À quelle heure arrive le travail ?

```sql
WITH ship_first AS (
    SELECT shipment_id, MIN(event_ts) AS first_ts
    FROM tms.tracking_events WHERE event_type = 'DELIVERED' GROUP BY shipment_id
),
order_deliv AS (
    SELECT s.order_id, MAX(f.first_ts) AS first_ts,
           COUNT(*) FILTER (WHERE f.first_ts IS NULL) AS n_open
    FROM tms.shipments s LEFT JOIN ship_first f USING (shipment_id) GROUP BY s.order_id
),
base AS (
    SELECT o.warehouse_id, o.service_level, o.promised_date,
           CASE WHEN o.promised_date < DATE '2026-02-02' THEN '1-avant' ELSE '2-après' END AS periode,
           CASE WHEN hour(o.created_at) < 14 THEN 'avant 14 h'
                WHEN hour(o.created_at) < 17 THEN '14 h-17 h'
                ELSE 'après 17 h' END AS tranche,
           CASE WHEN COALESCE(d.n_open, 1) = 0
                 AND CAST(d.first_ts AS DATE) <= o.promised_date THEN 1 ELSE 0 END AS on_time
    FROM erp.orders o LEFT JOIN order_deliv d USING (order_id)
    WHERE o.status <> 'CANCELLED'
      AND o.promised_date BETWEEN DATE '2025-09-01' AND DATE '2026-05-31'
)
SELECT warehouse_id, periode, tranche,
       COUNT(*)                                                             AS orders,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY warehouse_id, periode), 1) AS pct_orders,
       ROUND(100.0 * AVG(on_time), 1)                                        AS otd
FROM base
GROUP BY warehouse_id, periode, tranche
ORDER BY warehouse_id, periode, tranche;
```

À Ferlac, la tranche 14 h-17 h passe d'environ 8 % à plus de 20 % des commandes, et sa ponctualité tombe autour de 65 %. Les autres tranches et les autres sites bougent peu.

### R8. Les commandes de l'après-midi partent-elles le jour même ?

La remise transporteur est en UTC, la commande en heure locale : on convertit avec `ref.calendar.utc_offset_min`.

```sql
WITH o AS (
    SELECT order_id, warehouse_id, service_level, created_at,
           CAST(created_at AS DATE) AS jour
    FROM erp.orders
    WHERE status <> 'CANCELLED'
      AND hour(created_at) BETWEEN 14 AND 16          -- reçues entre 14 h et 17 h (heure locale)
      AND created_at >= TIMESTAMP '2025-10-01'
),
s AS (
    SELECT sh.order_id,
           MIN(sh.handed_over_at + to_minutes(c.utc_offset_min)) AS remise_locale
    FROM tms.shipments sh
    JOIN ref.calendar c ON c.date = CAST(sh.handed_over_at AS DATE)
    GROUP BY sh.order_id
)
SELECT o.warehouse_id, o.service_level, strftime(o.created_at, '%Y-%m') AS month,
       COUNT(*)                                                             AS orders_14h_17h,
       ROUND(100.0 * AVG(CASE WHEN CAST(s.remise_locale AS DATE) = o.jour
                              THEN 1 ELSE 0 END), 1)                        AS pct_parties_le_jour_meme
FROM o
JOIN s USING (order_id)
GROUP BY ALL
ORDER BY o.warehouse_id, o.service_level, month;
```

À Ferlac, la part des EXPRESS de l'après-midi parties le jour même passe de presque 100 % en février à environ 50 % en mai ; elle reste autour de 94 % ailleurs. Les STANDARD de l'après-midi de Ferlac, elles, ne partent plus du tout le jour même depuis mars : elles sont systématiquement reportées, sans conséquence sur leur ponctualité (J+2).

### R9. Effectifs, absences et heures supplémentaires par équipe

```sql
WITH roster AS (
    SELECT warehouse_id, shift, strftime(date, '%Y-%m') AS month,
           SUM(planned_headcount) AS planned, SUM(present_headcount) AS present,
           ROUND(SUM(overtime_hours), 0) AS overtime_hours
    FROM hr.staff_roster GROUP BY ALL
),
abs AS (
    SELECT warehouse_id, shift, strftime(date, '%Y-%m') AS month, COUNT(*) AS absence_days
    FROM hr.absences GROUP BY ALL
)
SELECT r.warehouse_id, r.shift, r.month, r.planned, r.present,
       ROUND(100.0 * (1 - r.present / r.planned), 1)   AS pct_absent_vs_planned,
       COALESCE(a.absence_days, 0)                      AS absence_days,
       r.overtime_hours
FROM roster r
LEFT JOIN abs a USING (warehouse_id, shift, month)
WHERE r.month >= '2025-10'
ORDER BY r.warehouse_id, r.shift, r.month;
```

Par site, la hausse de Ferlac paraît modérée (c'est ce que montre la note RH). Par équipe, elle est nette le soir et quasi nulle le matin. Chronologie : les heures supplémentaires du soir montent dès février, les absences à partir de mars. C'est la signature de la boucle de renforcement. (Les mois de pic de fin d'année ont aussi des absences élevées : comparez à janvier-février, pas à décembre.)

### R10. Effet de composition (mix EXPRESS)

On sépare la variation de l'indicateur entre janvier et mai 2026 en un **effet de composition** (les parts changent, chaque niveau garde une ponctualité de référence) et un **effet de performance**. L'EXPRESS n'existant pas en janvier, sa ponctualité de référence est celle mesurée **hors Ferlac** en mai : la difficulté propre d'une promesse J+1, indépendamment du goulot du soir.

```sql
WITH ship_first AS (
    SELECT shipment_id, MIN(event_ts) AS first_ts
    FROM tms.tracking_events WHERE event_type = 'DELIVERED' GROUP BY shipment_id
),
order_deliv AS (
    SELECT s.order_id, MAX(f.first_ts) AS first_ts,
           COUNT(*) FILTER (WHERE f.first_ts IS NULL) AS n_open
    FROM tms.shipments s LEFT JOIN ship_first f USING (shipment_id) GROUP BY s.order_id
),
base AS (
    SELECT o.warehouse_id, o.service_level, strftime(o.promised_date, '%Y-%m') AS month,
           CASE WHEN COALESCE(d.n_open, 1) = 0
                 AND CAST(d.first_ts AS DATE) <= o.promised_date THEN 1 ELSE 0 END AS on_time
    FROM erp.orders o LEFT JOIN order_deliv d USING (order_id)
    WHERE o.status <> 'CANCELLED'
),
ref_rate AS (   -- ponctualité de référence par niveau de service, hors Ferlac
    SELECT service_level, AVG(on_time) AS rate_ref
    FROM base
    WHERE warehouse_id <> 'WH-NOR'
      AND ((service_level = 'STANDARD' AND month = '2026-01')
        OR (service_level = 'EXPRESS'  AND month = '2026-05'))
    GROUP BY service_level
),
mix AS (
    SELECT month, service_level, COUNT(*) * 1.0 / SUM(COUNT(*)) OVER (PARTITION BY month) AS share
    FROM base WHERE month IN ('2026-01', '2026-05')
    GROUP BY month, service_level
)
SELECT ROUND(100 * SUM(CASE WHEN m.month = '2026-05' THEN m.share * r.rate_ref END), 2) AS otd_mai_a_performance_de_reference,
       ROUND(100 * SUM(CASE WHEN m.month = '2026-01' THEN m.share * r.rate_ref END), 2) AS otd_janvier_a_performance_de_reference,
       ROUND(100 * (SUM(CASE WHEN m.month = '2026-05' THEN m.share * r.rate_ref END)
                  - SUM(CASE WHEN m.month = '2026-01' THEN m.share * r.rate_ref END)), 2) AS effet_composition_pts
FROM mix m JOIN ref_rate r USING (service_level);
```

Sur le profil de démonstration, l'effet de composition ainsi calculé vaut environ 4,9 points : entre la valeur séquentielle ({{truth.causes.express_mix.contribution_pts_sequential.2026-05|abs}}) et la valeur de Shapley ({{truth.causes.express_mix.contribution_pts.2026-05|abs}}) de C2. C'est normal : la méthode par écart de segments ne pose pas exactement la même question que le contrefactuel (voir § 5).

### R11. Transporteurs : la moyenne et la queue

```sql
WITH ship_first AS (
    SELECT shipment_id, MIN(event_ts) AS first_ts
    FROM tms.tracking_events WHERE event_type = 'DELIVERED' GROUP BY shipment_id
),
fails AS (
    SELECT shipment_id, COUNT(*) AS n_failed
    FROM tms.tracking_events WHERE event_type = 'DELIVERY_FAILED' GROUP BY shipment_id
)
SELECT s.carrier_id, s.region_id,
       CASE WHEN s.handed_over_at < TIMESTAMP '2026-03-02' THEN '1-avant 2 mars' ELSE '2-depuis 2 mars' END AS periode,
       COUNT(*)                                                                  AS shipments,
       ROUND(quantile_cont(date_diff('hour', s.handed_over_at, f.first_ts) / 24.0, 0.5), 2) AS transit_p50_j,
       ROUND(quantile_cont(date_diff('hour', s.handed_over_at, f.first_ts) / 24.0, 0.9), 2) AS transit_p90_j,
       ROUND(AVG(date_diff('hour', s.handed_over_at, f.first_ts) / 24.0), 2)    AS transit_moyen_j,
       ROUND(100.0 * AVG(CASE WHEN COALESCE(x.n_failed, 0) > 0 THEN 1 ELSE 0 END), 1) AS pct_echec
FROM tms.shipments s
JOIN ship_first f USING (shipment_id)
LEFT JOIN fails x USING (shipment_id)
WHERE s.handed_over_at >= TIMESTAMP '2025-10-01'
GROUP BY ALL
HAVING COUNT(*) >= 30
ORDER BY s.region_id, s.carrier_id, periode;
```

Sur REG-HTR : avant mars, Celer (environ 60 % des colis) et Brume ; depuis mars, Brume seul. Celer livrait en environ un jour (p90 ≈ 3 j), Brume en environ deux jours (p90 ≈ 5 j) avec un taux d'échec bien plus élevé. Le délai **moyen** de Brume reste proche de l'engagement contractuel, d'autant que le contrat s'arrête à la **première présentation**. Brume ailleurs n'a rien d'anormal : c'est la combinaison transporteur × région qui pose problème, et c'est la bascule de la part Celer qui a changé la moyenne de la région.

### R12. Écarter les fausses pistes

**Saint-Aubrac avant et après le 9 mars**, en séparant les envois vers les Hautes-Terres :

```sql
WITH ship_first AS (
    SELECT shipment_id, MIN(event_ts) AS first_ts
    FROM tms.tracking_events WHERE event_type = 'DELIVERED' GROUP BY shipment_id
),
ship AS (
    SELECT s.order_id, MAX(f.first_ts) AS first_ts,
           COUNT(*) FILTER (WHERE f.first_ts IS NULL) AS n_open,
           MAX(s.region_id) AS region_id
    FROM tms.shipments s LEFT JOIN ship_first f USING (shipment_id) GROUP BY s.order_id
)
SELECT date_trunc('week', o.promised_date)                                   AS semaine,
       (sh.region_id = 'REG-HTR')                                             AS vers_htr,
       COUNT(*)                                                               AS orders,
       ROUND(100.0 * AVG(CASE WHEN COALESCE(sh.n_open, 1) = 0
                               AND CAST(sh.first_ts AS DATE) <= o.promised_date
                              THEN 1 ELSE 0 END), 1)                          AS otd
FROM erp.orders o
JOIN ship sh USING (order_id)
WHERE o.warehouse_id = 'WH-SUD' AND o.status <> 'CANCELLED'
  AND o.promised_date BETWEEN DATE '2026-01-05' AND DATE '2026-05-31'
  AND o.service_level = 'STANDARD'
GROUP BY ALL
ORDER BY vers_htr, semaine;
```

Hors Hautes-Terres, la ponctualité STANDARD de Saint-Aubrac reste autour de 90–95 % avant et après le 9 mars. Vers les Hautes-Terres, elle passe d'environ 80 % à environ 70 % à partir de mars : c'est la bascule de transporteur, pas le responsable.

**Tempête et montée de version** : la même requête à la maille hebdomadaire, filtrée sur `region_id = 'REG-LIT'` (semaines du 9 février) puis sur `warehouse_id = 'WH-EST'` (semaine du 16 mars), montre un creux d'une à deux semaines suivi d'un retour au niveau antérieur.

**Retours** : le taux de retour du petit électroménager monte en mars-avril, mais la ponctualité des commandes de cette catégorie évolue comme celle des autres :

```sql
WITH ship_first AS (
    SELECT shipment_id, MIN(event_ts) AS first_ts
    FROM tms.tracking_events WHERE event_type = 'DELIVERED' GROUP BY shipment_id
),
order_deliv AS (
    SELECT s.order_id, MAX(f.first_ts) AS first_ts,
           COUNT(*) FILTER (WHERE f.first_ts IS NULL) AS n_open
    FROM tms.shipments s LEFT JOIN ship_first f USING (shipment_id) GROUP BY s.order_id
),
order_cat AS (
    SELECT l.order_id, MAX(CASE WHEN p.category = 'Petit électroménager' THEN 1 ELSE 0 END) AS has_small_appliance
    FROM erp.order_lines l JOIN erp.products p USING (product_id)
    GROUP BY l.order_id
)
SELECT strftime(o.promised_date, '%Y-%m')                                    AS month,
       oc.has_small_appliance,
       COUNT(*)                                                              AS orders,
       ROUND(100.0 * AVG(CASE WHEN r.order_id IS NOT NULL THEN 1 ELSE 0 END), 1) AS pct_retour,
       ROUND(100.0 * AVG(CASE WHEN COALESCE(d.n_open, 1) = 0
                               AND CAST(d.first_ts AS DATE) <= o.promised_date
                              THEN 1 ELSE 0 END), 1)                         AS otd
FROM erp.orders o
JOIN order_cat oc USING (order_id)
LEFT JOIN order_deliv d USING (order_id)
LEFT JOIN (SELECT DISTINCT order_id FROM erp.returns) r USING (order_id)
WHERE o.status <> 'CANCELLED' AND o.promised_date BETWEEN DATE '2025-10-01' AND DATE '2026-05-31'
GROUP BY ALL
ORDER BY has_small_appliance, month;
```

## 5. Décomposer : pourquoi la méthode change la réponse

La question « combien pèse chaque cause ? » paraît simple. Dans ce monde, elle ne l'est pas, parce que **C1 n'existe presque qu'en présence de C2**. Le simulateur a rejoué mai 2026 avec chaque sous-ensemble de causes neutralisé (mêmes tirages aléatoires) :

- sans aucune cause : ≈ {{truth.attribution.coalitions_otd_true.2026-05.aucune}} % ;
- avec la seule saturation du soir (C1), mais sans offre EXPRESS : ≈ {{truth.attribution.coalitions_otd_true.2026-05.cutoff_capacity}} % — presque rien ne change, il n'y a pas de flux tardif à absorber ;
- avec la seule offre EXPRESS (C2), servie par une capacité suffisante : ≈ {{truth.attribution.coalitions_otd_true.2026-05.express_mix}} % ;
- avec les deux : ≈ {{truth.attribution.coalitions_otd_true.2026-05.cutoff_capacity+express_mix}} % — bien plus que la somme des deux effets séparés.

L'écart entre « les deux ensemble » et « la somme des deux seuls » est l'**interaction**. À qui l'attribuer ? Il n'y a pas de réponse vraie, seulement des conventions :

1. **Retrait séquentiel** (dans l'ordre Hautes-Terres, puis mix, puis capacité) : on retire d'abord C2 en présence de C1, on attribue donc à C1 tout ce que l'interaction ajoute. Résultat : C1 ≈ {{truth.causes.cutoff_capacity.contribution_pts_sequential.2026-05|abs}}, C2 ≈ {{truth.causes.express_mix.contribution_pts_sequential.2026-05|abs}}.
2. **Valeur de Shapley** : moyenne des effets marginaux sur les six ordres de retrait possibles. L'interaction est partagée à parts égales. Résultat : C1 ≈ {{truth.causes.cutoff_capacity.contribution_pts.2026-05|abs}}, C2 ≈ {{truth.causes.express_mix.contribution_pts.2026-05|abs}}. La somme des contributions égale exactement la baisse totale.
3. **Écart de segments** (R10) : un calcul de composition à performance de référence donne une valeur intermédiaire.

La grille accepte toute valeur comprise dans l'enveloppe de ces conventions, et aussi une présentation **fusionnée** (« l'offre J+1 telle que Ferlac la sert ») chiffrée autour de la somme des deux. Ce qui n'est pas acceptable : ne pas dire sa méthode, ou compter deux fois la même baisse (attribuer à C1 toute la baisse de l'EXPRESS de Ferlac **et** à C2 toute la baisse due à l'EXPRESS, puis additionner).

La mesure (C4) se traite à part, avant tout le reste : elle ne change que l'indicateur officiel. Sa contribution est l'écart entre l'indicateur officiel et le même calcul avec le premier `DELIVERED`.

Pourquoi c'est important pour la direction : selon la convention, on dira « le problème est surtout opérationnel à Ferlac » ou « le problème est surtout la promesse ». Les deux phrases sont défendables ; la phrase juste est **« c'est la promesse telle que Ferlac peut la servir »**. C'est aussi ce qui oriente vers la bonne décision : agir sur l'heure limite, qui touche les deux causes à la fois.

## 6. Les boucles et les incitations

La vue système de niveau 2, désormais débloquée, montre quatre structures :

- **R1, boucle de renforcement (surcharge → heures supplémentaires → fatigue → absences → moins de capacité → surcharge)**, avec un délai de plusieurs semaines. Elle explique pourquoi avril et mai sont pires que mars.
- **B1, boucle d'équilibrage (heures supplémentaires)**. Elle a masqué le problème en février-mars : les expéditions tenaient, la productivité battait des records.
- **L1, optimisation locale**. L'objectif des achats (coût par colis) s'améliore, le résultat global se dégrade, et le coût caché (pénalités) est comptabilisé ailleurs. Personne n'a menti : chaque fonction a atteint son indicateur.
- **M1, boucle de mesure**. Un chiffre faux rend crédibles des explications fausses (« Courlis s'est effondré ») et augmente l'urgence perçue, ce qui pousse vers des solutions de volume (intérim partout).

Trois incitations expliquent pourquoi personne n'a vu l'ensemble : la direction commerciale est primée sur le chiffre d'affaires signé, pas sur le service tenu ; les responsables de site sur la productivité par site, pas par équipe ; les achats sur le coût par colis hors pénalités, avec des contrats qui ne mesurent que des moyennes. La DSI considère un changement réussi s'il ne provoque pas d'incident bloquant.

## 7. Les décisions, rejouées

Le simulateur a rejoué juin-août 2026 avec vos décisions, sur vingt tirages, et les a comparées à « ne rien faire ». Effets isolés (OTD réel, médiane, profil de démonstration) :

| Décision | Gain | Coût budgétaire (€/mois) | Commentaire |
|---|---|---|---|
| D2 heure limite EXPRESS à 15 h | {{truth.decisions.singles.D2.delta.otd_true.median}} | ≈ 9 600 | agit sur C1 **et** C2 : moins de commandes tardives, promesse tenable |
| D4 retour à Celer (Hautes-Terres) | {{truth.decisions.singles.D4.delta.otd_true.median}} | ≈ 20 400 | supprime C3 à la source, réduit les pénalités |
| D3 enlèvement à 21 h | {{truth.decisions.singles.D3.delta.otd_true.median}} | ≈ 11 400 | donne deux heures de plus aux commandes de l'après-midi |
| D1 six préparateurs le soir | {{truth.decisions.singles.D1.delta.otd_true.median}} | ≈ 14 200 | effet après deux semaines ; réduit surtout les heures supplémentaires |
| D7 renégociation Brume | {{truth.decisions.singles.D7.delta.otd_true.median}} | 4 000 | effet après deux mois : trop tard pour l'été |
| D5 règle « date promise la plus proche » | {{truth.decisions.singles.D5.delta.otd_true.median}} | 0 | aucun effet (voir plus bas) |
| D6 correction de la mesure | {{truth.decisions.singles.D6.delta.otd_true.median}} (officiel : +{{truth.decisions.singles.D6.delta.otd_official.median}}) | ≈ 330 | répare le thermomètre |
| D8 intérim partout | {{truth.decisions.singles.D8.delta.otd_true.median}} | ≈ 66 500 | hors enveloppe à elle seule |
| D9 suspension de l'offre | {{truth.decisions.singles.D9.delta.otd_true.median}} | ≈ 44 200 | toute l'enveloppe en marge perdue, plus un risque commercial |
| D10 transfert vers Morvel | {{truth.decisions.singles.D10.delta.otd_true.median}} | ≈ 19 500 | catastrophique et très incertain |

Combinaisons de référence (mesurées sur le profil de démonstration) :

| Combinaison | Décisions | Gain (pts) | Coût (€/mois) | Idée |
|---|---|---|---|---|
| A | D2 + D4 + D6 | ≈ +8,1 | ≈ 31 200 | la promesse, la source des Hautes-Terres, la mesure : le meilleur rapport gain/coût |
| B | D2 + D3 + D4 + D6 | ≈ +8,5 | ≈ 42 400 (p90 ≈ 50 800) | un peu plus de gain, au bord de l'enveloppe |
| C | D3 + D4 + D6 | ≈ +5,0 | ≈ 32 100 | sans toucher à l'offre : honorable, mais un tiers de gain en moins pour le même prix que A |
| D | D2 + D3 + D6 | ≈ +5,2 | ≈ 21 400 | Ferlac seulement : les Hautes-Terres restent dégradées |

Ce que le contrefactuel enseigne :

- **Agir sur la promesse rapporte plus qu'agir sur les moyens.** D2 coûte moins qu'un renfort et rapporte cinq fois plus, parce qu'elle réduit à la fois le flux tardif (C1) et la part de promesses difficiles (C2). C'est un point de levier au sens de la pensée systémique : la cause commune des deux effets.
- **D5 ne change rien, et c'est instructif.** Toute commande EXPRESS est promise le lendemain, toute commande STANDARD du même jour le surlendemain : « date promise la plus proche » produit exactement le même ordre que « EXPRESS d'abord ». Et même un autre ordre ne créerait ni capacité ni temps avant 19 h. Un levier gratuit n'est un vrai levier que s'il agit sur ce qui limite. Vérifier qu'une règle est bien la contrainte avant de la changer est un réflexe à prendre.
- **D8 ajoute des ressources là où n'est pas le goulot** : le matin et les trois autres sites n'étaient pas limitants. Gain inférieur à un point pour plus que l'enveloppe entière.
- **D10 déplace le problème et l'aggrave** : l'équipe du soir de Morvel est trois fois plus petite que celle de Ferlac. Sa file d'attente explose, et la ponctualité globale perd plus de dix points en médiane. La bande p10–p90 est immense : selon les tirages, l'effet va de légèrement négatif à désastreux. Une décision dont l'issue dépend autant du hasard est un risque en soi.
- **D9 est la solution « technique »** : plus gros gain isolé, mais elle consomme l'enveloppe en marge perdue et fait courir un risque commercial que le simulateur ne chiffre pas (deux contrats signés grâce à l'offre). D2 obtient la moitié de l'effet pour un cinquième du coût et garde l'offre.
- **D6 seule** fait remonter l'indicateur officiel de près de trois points sans rien changer pour les clients. Nécessaire, jamais suffisante.

## 8. Ce qu'un bon consultant aurait fait

1. **Reproduire le chiffre** avant de le commenter (R1-R2), puis **le questionner** (R3-R5). Dès la première heure, il sait qu'une partie de la baisse est un artefact.
2. **Segmenter systématiquement** (R6), en cherchant autant les segments stables que les segments dégradés. Le STANDARD de Ferlac stable est la preuve qui écarte « Ferlac est débordé partout » et oriente vers l'EXPRESS de l'après-midi.
3. **Dater et relier aux changements** : offre (2 février), bascule transporteur (2 mars), connecteur (7 avril). Chaque date est une hypothèse, vérifiée sur le périmètre exact.
4. **Descendre d'un niveau quand une moyenne rassure** : l'absentéisme par équipe et non par site, le 90e centile et non la moyenne, l'heure de création et non le volume journalier, la destination d'un site et non son total.
5. **Dire sa méthode de décomposition** et assumer l'interaction entre causes, au lieu de présenter des pourcentages qui ne s'additionnent pas.
6. **Écrire les fausses pistes écartées**, avec leur preuve. C'est ce qui protège les personnes injustement soupçonnées (le responsable de Saint-Aubrac) et évite des décisions coûteuses (surveillance de Courlis).
7. **Poser les questions précises** : la cheffe d'équipe du soir ne dit rien d'utile à « comment ça va ? », et décrit exactement le mécanisme à « arrivez-vous à tout préparer avant 19 h ? ».
8. **Chiffrer les décisions avec leur délai d'effet** : un recrutement prend deux semaines, une renégociation deux mois, une heure limite quelques jours.

## 9. Communiquer à la direction

Le comité lit avec une question : « suis-je mis en cause ? ». Un bon mémo :

- commence par le **chiffre corrigé** et l'explication de l'écart (une phrase) ;
- présente **des mécanismes, pas des coupables** : « l'offre a déplacé du travail vers une équipe et un départ qui n'ont pas suivi » plutôt que « le commercial a promis sans consulter » ;
- hiérarchise et **chiffre**, en disant que deux causes sont liées et comment on les a séparées ; dit ce qu'on a écarté ;
- propose des décisions **chiffrées, datées et reliées aux causes**, sous l'enveloppe ;
- dit **ce qu'on ne sait pas** (l'effet commercial d'une heure limite à 15 h, la vitesse de récupération de l'équipe du soir) et comment on le saura ;
- donne à chaque direction **une action** : un test de capacité avant toute nouvelle promesse pour le commercial, la ponctualité par équipe et par créneau pour les sites, un centile de délai dans les contrats pour les achats, un contrôle de qualité des flux pour la DSI et la BI.

## 10. Ce que cela apprend sur les entreprises réelles

- **Une décision commerciale est une décision opérationnelle.** Une heure limite déplace du travail dans la journée ; le volume moyen ne dit rien de l'heure de pointe.
- **Deux causes peuvent n'en faire qu'une.** Quand un effet n'existe qu'en présence d'un autre, la question « qui pèse combien ? » dépend de la convention. Ce qui compte, c'est de trouver la cause commune et d'agir dessus.
- **Un contrat mesure ce qu'il mesure.** « Conforme au SLA » peut coexister avec un service dégradé quand le SLA porte sur une moyenne et que le client souffre de la dispersion.
- **Un indicateur est un logiciel.** Il a des choix de conception (dernier ou premier événement, rattachement, censure) qui peuvent le faire bouger sans que la réalité bouge.
- **Les moyennes de site diluent les signaux d'équipe et de destination.**
- **Une règle n'est un levier que si elle est la contrainte.** Beaucoup de réorganisations gratuites ne changent rien pour cette raison.
- **Chacun avait un peu raison** : le commercial sur les transporteurs (C3 existe), les opérations sur le commercial (C1 existe), les achats sur la conformité contractuelle, le service client sur Courlis (il y a bien un problème, mais de données).

## 11. Pour aller plus loin

1. **Réécrire la vue officielle** `bi.v_otd_orders` avec la définition recommandée, puis écrire un test qui échoue si une expédition a plus d'un `DELIVERED` de même `source_event_id`.
2. **Calculer la ponctualité par client** pour les grands comptes et identifier ceux qui passent sous leur seuil contractuel : combien de pénalités la bascule des Hautes-Terres a-t-elle créées par rapport à l'économie annoncée ?
3. **Tracer la part d'EXPRESS partis le jour même à Ferlac en fonction des présents du soir**, jour par jour : où est le coude de la courbe ?
4. **Au laboratoire** : rejouer D2 avec une heure limite à 16 h, puis 15 h ; comparer D1 et D3 à coût égal ; tester D10 et observer la file d'attente de Morvel sur plusieurs tirages.
5. **Calculer vous-même une valeur de Shapley** à partir des huit coalitions de la section 5, et vérifier que la somme des contributions égale la baisse totale.
6. **Rédiger la clause** qui aurait dû figurer dans le contrat Brume (centile, mesure mensuelle par zone, jusqu'à la livraison effective).
