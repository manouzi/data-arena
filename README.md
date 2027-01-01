# Data Arena

Un simulateur d'entreprises dont on connaît la vérité, pour s'entraîner aux métiers de la data sur des missions réalistes.

**À lire en ligne : https://manouzi.dev/data-arena/**

> **Attention, solutions.** Le dossier `sealed/` contient le corrigé de la mission, et `arena/sim/` permet de le deviner. Jouez avant de les ouvrir.

## Démarrer

Il faut Linux ou macOS et [uv](https://docs.astral.sh/uv/).

```bash
bin/arena setup
bin/arena start
```

Puis ouvrir http://127.0.0.1:8790/. Le premier démarrage génère l'entreprise, ce qui prend une à deux minutes. `bin/arena check` lance tous les contrôles.

## Où sont les choses

- `arena/` : moteur de simulation, évaluation, enquêtes éclair et API
- `web/` : l'interface
- `content/` : la mission et ses documents
- `docs/portal/` : le portail documentaire

## Comment c'est fait

J'ai écrit le cahier des charges et dirigé le travail. Une équipe d'agents Claude a conçu, codé, testé et rédigé l'essentiel, en une nuit de janvier 2027.

Ce dépôt contient le code sans son historique ni ses documents de travail. Quelques commentaires citent encore des documents internes (`CONTRACTS.md`, `CONTRATS.md`, mandat) qui n'y figurent pas.

Les données, entreprises et personnes sont fictives.

© Hamza Manouzi. Aucune licence de réutilisation n'est accordée pour l'instant. Les polices et bibliothèques tierces gardent leur propre licence.
