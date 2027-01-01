---
title: "Note technique — construction du tableau de bord de direction"
author: "Julien Baret, cellule BI"
date: "2024-11-04"
kind: "note technique"
---

# Construction du tableau de bord de direction

*Note interne de la cellule BI, mise à jour en septembre 2025. Destinée aux personnes qui reprendraient le calcul.*

## Architecture

Chaque nuit, une tâche planifiée copie les tables utiles de l'ERP et du TMS. La vue `bi.v_otd_orders` calcule, commande par commande, la date de livraison et l'indicateur « à temps ». La table `bi.kpi_otd_monthly` agrège cette vue par mois ; c'est elle qu'interroge l'outil de restitution.

## Choix de calcul

1. **Date de livraison** : date de l'événement `DELIVERED` dans `tms.tracking_events`. Quand plusieurs événements `DELIVERED` existent pour une même expédition (corrections transmises par un transporteur, livraison après une première présentation contestée), on retient **le plus récent**, qui reflète l'état final connu du transporteur.
2. **Mois de rattachement** : mois de la date de livraison, ce qui permet de publier un mois complet dès le 3e jour ouvré.
3. **Commandes sans livraison** : non prises en compte tant qu'aucun événement de livraison n'est reçu. Elles entrent dans l'indicateur le mois où elles sont livrées.
4. **Annulations** : exclues.
5. **Date promise** : lue dans l'ERP au moment du calcul.

## Contrôles

- Comparaison du nombre de commandes livrées avec la facturation du mois (écart toléré : 2 %).
- Vérification visuelle de la courbe.

## Limites connues

- Les événements arrivent parfois en retard : un mois peut être légèrement révisé le mois suivant. Nous ne republions pas les mois passés.
- Pas de contrôle automatique de la qualité des flux de suivi des transporteurs (pas de temps disponible pour le mettre en place).
