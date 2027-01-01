---
title: "Dictionnaire des indicateurs de direction (v1.3)"
author: "Julien Baret, cellule BI"
date: "2025-09-15"
kind: "référentiel"
---

# Dictionnaire des indicateurs de direction

*Version 1.3 — validée en comité de direction le 15 septembre 2025. Diffusion : comité de direction, responsables de site.*

Ce document décrit les indicateurs présentés chaque mois au comité de direction et au conseil. Il a vocation à être court : le détail des calculs se trouve dans les vues du schéma `bi`.

## 1. Taux de livraison à temps (OTD)

| | |
|---|---|
| **Définition** | Taux de commandes livrées à la date promise. |
| **Formule** | Commandes livrées à temps / commandes livrées. |
| **Source** | ERP (commandes, date promise) et TMS (événements de livraison). |
| **Périodicité** | Mensuelle, publiée le 3e jour ouvré du mois suivant. |
| **Objectif 2026** | ≥ 95 %. |
| **Seuil d'alerte** | < 90 %. |
| **Propriétaire** | Direction des opérations (calcul : cellule BI). |

**Règles de gestion**
- Une commande est « à temps » si sa date de livraison est inférieure ou égale à sa date promise.
- La date de livraison est la date de l'événement de livraison transmis par le transporteur.
- Les commandes annulées sont exclues.
- Le mois de l'indicateur est le mois de livraison.

**Commentaire** : l'indicateur est calculé à la commande et non au colis. Les rares commandes expédiées en plusieurs colis sont considérées à temps si tous les colis sont livrés à temps.

## 2. Productivité de préparation

Lignes de commande préparées par heure travaillée (permanents + intérimaires + heures supplémentaires), par site et par mois. Objectif 2026 : +3 % par rapport à 2025.

## 3. Coût de préparation par commande

Coûts de personnel de l'entrepôt (y compris intérim et heures supplémentaires) divisés par le nombre de commandes expédiées. Objectif 2026 : stable à périmètre constant.

## 4. Coût moyen de transport par colis

Factures transporteurs du mois divisées par le nombre de colis remis. **Hors pénalités clients** (comptabilisées par la finance en réduction du chiffre d'affaires). Objectif 2026 : −8 %.

## 5. Taux d'absentéisme

Heures d'absence (maladie, accident, absences injustifiées) / heures planifiées, par site et par mois. Les congés planifiés sont exclus.

## 6. Pénalités contractuelles

Montant des pénalités facturées par les grands comptes au titre des niveaux de service, par mois de facturation. Les pénalités sont calculées par client selon son contrat (en général : déclenchement si le taux de ponctualité mensuel du client passe sous un seuil compris entre 92 % et 95 %).

## 7. Taux de retour

Commandes ayant fait l'objet d'au moins un retour / commandes livrées, par mois de livraison.

---

*Historique* : v1.0 (2024-09) création ; v1.1 (2025-01) ajout des pénalités ; v1.2 (2025-04) exclusion des commandes de test ; v1.3 (2025-09) précision sur les commandes multi-colis.
