# API et moteur du produit (Agent 3)

## Lancer

```bash
export PATH=$HOME/.local/bin:$PATH
uv run python -m arena.api --port 8790            # profil : ARENA_PROFILE ou demo
uv run python -m arena.api --port 8791 --profile demo   # port réservé aux tests backend
```

Écoute **toujours** sur `127.0.0.1` (imposé dans le code, aucune option pour l'ouvrir). Premier plan, Ctrl+C pour arrêter.
Les en-têtes `Host` autres que `127.0.0.1`/`localhost` sont refusés (protection contre le *DNS rebinding*).
Documentation interactive : `http://127.0.0.1:8790/api/_docs`.

Variables d'environnement : `ARENA_PROFILE` (demo), `ARENA_DATA_DIR` (data), `ARENA_VAR_DIR` (var), `ARENA_PORT` (8790),
`ARENA_CONTENT_DIR`, `ARENA_SEALED_DIR`, `ARENA_WEB_DIR`, `ARENA_DOCS_SITE_DIR`, `ARENA_ROOT`,
`ARENA_SQL_TIMEOUT_S` (20), `ARENA_SQL_MAX_ROWS` (10000), `ARENA_SQL_MEMORY` (2GB), `ARENA_SQL_THREADS` (4).

Statique : `/` → `web/app/` (SPA), `/shared/` → `web/shared/`, `/docs/` → `docs/portal/site/` (montés s'ils existent).

Tests : `uv run pytest tests/engine tests/api -q`.

## Composants

| Module | Rôle |
|---|---|
| `arena/engine/sqlbox.py` | bac à sable SQL DuckDB (lecture seule, verrouillé, délai, limites, erreurs traduites) |
| `arena/engine/store.py` | SQLite `var/arena.sqlite` (WAL, `synchronous=FULL`), migrations, sauvegardes (10 dernières dans `var/backups/`) |
| `arena/engine/content.py` | chargement et validation de `content/` ; accès contrôlé à `sealed/` |
| `arena/engine/missions.py` | tentatives, déclencheurs, questions, indices, jalons, niveaux de vue système |
| `arena/engine/evaluation.py` | évaluation, format de grille simple (valeurs par défaut) |
| `arena/engine/evaluation_grid.py` | évaluation et jalons, format de grille structuré (Agent 2 : `blocks`, `causes.list`…) — choisi automatiquement |
| `arena/engine/progress.py` | preuves → statut par compétence, recommandations |
| `arena/engine/lab.py` | modèles, validation des leviers, exécution/comparaison à même seed, cache LRU (32) |
| `arena/engine/simbridge.py` | **seul** point de contact avec `arena.sim` (import paresseux, repli 503) |
| `arena/engine/report.py` | rapport portfolio HTML autonome |
| `arena/engine/truth.py` | lecture de `truth.json`, substitution `{{truth.x.y|filtre}}` |

## Routes et formats (précisions au contrat §8)

Erreurs : `{"detail": "message en français"}` avec 404 (inconnu), 409 (pas encore disponible / mission non soumise /
tous les indices utilisés), 422 (corps invalide), 403 (modèle du labo verrouillé), 503 (données non générées ou simulation absente).

| Route | Réponse |
|---|---|
| `GET /api/health` | `{status: "ok"\|"degrade", profile, data_ready, simulation_available, schema_version, content_errors[], missions[]}` |
| `GET /api/worlds` | `[{id, name, tagline, sector, summary}]` |
| `GET /api/worlds/{id}` | `world.json` tel quel |
| `GET /api/worlds/{id}/documents` | `[{id, title, author, date, kind}]` (id = nom du fichier sans `.md`) |
| `GET /api/worlds/{id}/documents/{doc}?run_id=` | `{id, title, author, date, kind, meta, body_md}` ; avec `run_id`, marque le document lu (déclencheur `after_document`) |
| `GET /api/worlds/{id}/system-view?level=N&run_id=` | `{world, level, unlocked_level, max_level: 2, nodes, edges, unlock}` ; `unlock` = `{next_level: 1, run_id, rule: {queries, hypotheses}, progress: {queries, hypotheses}}` tant que le niveau 1 n'est pas atteint (seuils réels de `mission.unlock.system_view_level_1`, requêtes **réussies**), sinon `null` ; `level` est plafonné au niveau débloqué (celui de `run_id`, sinon le meilleur des tentatives de cet univers). Le niveau d'un nœud/lien est lu dans `level` (ou `reveal`) |
| `GET /api/missions` | `[{…résumé, runs, submitted, current_run_id}]` |
| `GET /api/missions/{id}?run_id=` | `mission.json` **sans** les paramètres `milestones[].check` (remplacés par `check_kind` : `grid\|value\|choice\|activity\|self`, et `input`/`options`) + `transfer_question` (si la grille en a une) + `runs[]` + `self_assessment_criteria: [{id, label, max, section: memo\|decision_free\|transfer}]` (**les identifiants à utiliser dans `self_assessment`** ; notes de 0 à `max` ; **seulement si `run_id` désigne une tentative soumise**, Agent 4 : les libellés viennent du corrigé). Si `unlock.decision_options` existe : `decision_options: []`, `decision_options_locked: true`, `decision_options_count`, tant que la tentative `run_id` ne l'a pas débloqué (sans `run_id` : toujours masqué) |
| `POST /api/missions/{id}/runs` | corps facultatif `{"new": true}`. Sans `new` : s'il existe une tentative ouverte (`en_cours`), **HTTP 200** avec `resumed: true` (aucune création) ; sinon **201**, `resumed: false`. Avec `new: true` : 201, **sauf 409** `{detail: "Terminez d'abord votre tentative évaluée : …"}` tant que la tentative `evaluated` de la mission n'est pas soumise. Réponse = tentative publique (ci-dessous) + `resumed` |
| `GET /api/missions/{id}/runs` | `[tentative publique]`, plus récente d'abord |
| `GET /api/runs` | `[tentative publique]` — tentative publique : `{run_id, id, mission_id, world_id, profile, status, mode: evaluated\|training, created_at, updated_at, submitted_at, submitted, score: {auto, self,…}\|null (dernière soumission), score_auto, evaluation_mode, evaluated_score}` ; `mode` et `evaluation_mode` restent `evaluated` pour la tentative évaluée quoi qu'il arrive ensuite (étiquette à afficher dans l'historique et le portfolio) ; `evaluated_score` = score de la soumission évaluée |
| `GET /api/runs/{rid}/draft` | `{deliverable, self_assessment, version, updated_at, checked}` (`version: 0`, `updated_at: null` si jamais enregistré) ; `checked` : voir « Signal modifié depuis la vérification » |
| `PUT /api/runs/{rid}/draft` | corps `{deliverable: {…§7}, self_assessment: {critère: note}, base_version?: N}` (remplace tout) → `{deliverable, self_assessment, version (+1), updated_at, checked}` ; 422 si la forme est invalide. **Conflit** : si `base_version` (ou l'en-tête `If-Match: N`, guillemets acceptés) ≠ version serveur, rien n'est écrit → **409** `{detail, current_version, current_draft: {deliverable, self_assessment, version, updated_at}}` ; l'interface recharge ou fusionne puis renvoie avec `base_version = current_version`. Sans version : écriture inconditionnelle (compatibilité) |
| `GET /api/runs/{rid}` | voir « État d'une tentative » |
| `POST /api/runs/{rid}/questions/{qid}` | `{id, to, text, answer_md, precision, asked_at}` (409 si pas encore disponible ; reposer une question déjà posée renvoie la réponse) |
| `POST /api/runs/{rid}/messages/{mid}/read` | `{id, read: true, newly_unlocked: [ids]}` — **ajout** |
| `POST /api/runs/{rid}/documents/{doc}/read` | `{doc_id, read: true}` — **ajout** (alternative à `?run_id=`) |
| `GET/POST /api/runs/{rid}/hypotheses` · `GET/PATCH/DELETE …/{hid}` | hypothèse `{id, run_id, text_md, status, evidence_md, created_at, updated_at}` ; `status` ∈ `ouverte\|confirmée\|écartée` (formes sans accent acceptées) |
| `GET/PUT /api/runs/{rid}/notes` | `{text_md, updated_at}` (historique des versions conservé en base) |
| `POST /api/runs/{rid}/hints` | `{id, tier, text_md, remaining}` ; ordre : `recommended_order` de hints.json, sinon palier ; un indice dont les `requires` ne sont pas révélés passe après ; 409 quand il n'en reste plus |
| `GET /api/runs/{rid}/milestones` | `[{id, label, section, check_kind, done, attempts, attempts_this_run, max_attempts, quota_scope: mission\|run, last: {ok, checked_at, draft_version}}]` — **ajout** |
| `POST /api/runs/{rid}/milestones/{mid}/check` | corps `{answer}` ou `{}` (sans `answer` : **le brouillon serveur est vérifié**) → `{milestone_id, ok: true\|false\|null, partial, message_md, checked_at, attempts, max_attempts, quota_scope, draft_version}` (`draft_version` : version du brouillon si la section vérifiée est identique au brouillon, sinon `null`). Quota des jalons `grid` : **par mission et par jalon, toutes tentatives confondues** (défaut 5) ; value/choice : 3 par tentative ; 409 au-delà. Jalons des causes : 409 sans consommer de vérification si moins de causes déclarées que le seuil du jalon ; retour **agrégé** (comptes), `partial` toujours `false`. Pour `grid`, `answer` est un **livrable partiel** au format §7 (ex. `{"kpi": {"official_value_check": 91.2}}`, `{"causes": [...]}`, `{"decisions": {...}}`, `{"memo_md": "…"}`) — **ajout** |
| `GET /api/sql/schema` | `{schemas: [{name, comment, tables: [{name, kind: "table"\|"view", comment, estimated_rows?, sql? (vues), columns: [{name, type, comment, nullable}]}]}], profile, max_rows, timeout_s}` |
| `POST /api/sql/query` | corps `{sql, run_id?, save_as?}` → 200 `{columns, types, rows, row_count, truncated, elapsed_ms, query_id}` ; **erreur du joueur : 400** `{error: {kind, message, hint, raw}, query_id, elapsed_ms: null}` (l'erreur est journalisée si `run_id`). Sans `run_id`, rien n'est journalisé (`query_id: null`) |
| `GET /api/runs/{rid}/queries?saved_only=` | journal `[{id, sql, created_at, elapsed_ms, row_count, truncated, columns, error_kind, error_message, saved, name, ok, tables, evidence}]`, plus récent d'abord ; `evidence` : la requête peut-elle appuyer une affirmation (voir « Preuves ») |
| `PATCH /api/runs/{rid}/queries/{qid}` | corps `{saved?, name?}` — **ajout** |
| `POST /api/runs/{rid}/submit` | voir « Soumission » ci-dessous |
| `GET /api/runs/{rid}/evaluation` | 409 avant soumission ; ensuite `{latest, mode, history: [{attempt, mode, submitted_at, score, score_auto, score_self}], debrief_md (substitué), hints_all, system_view_level: 2}` |
| `PUT /api/runs/{rid}/self-assessment` | (Agent 4) corps `{self_assessment: {critère: note}}` ; 409 avant soumission ; recalcule la seule section `memo` de la dernière évaluation et `score.self`, remplace les preuves « self » de la compétence du mémo (tentative évaluée) → `{run_id, section, score}` |
| `GET /api/progress` | `{skills: [{skill, label, status, level_auto, level_self, trend_auto, evidence_count, evidence[]}], recommendations: [{skill, label, reason, action, doc, lab_model, lab_url, mission}], history: [{run_id, mission_id, status, mode, created_at, submitted_at}], rules_md}` ; `doc` est une page **servie** sous `/docs` (première page existante d'une liste de préférence, sinon l'accueil du portail, sinon `null`) ; `lab_url` = `/#/labo` |
| `GET /api/lab/models` | `{simulation_available, models: [{id, label, description, requires_mission, available, locked_reason, levers?}], default_seed, default_window}` |
| `POST /api/lab/run` | `{model, overrides?, seed?, start?, end?}` → `{model, seed, start, end, overrides, series, summary, cached}` |
| `POST /api/lab/compare` | `{model, scenarios: [{label, overrides}] (≤ 4), seed?, start?, end?, include_baseline=true}` → `{model, seed, same_seed: true, results: [{label, …run, delta_vs_first}]}` |
| `GET /api/runs/{rid}/report.html` | HTML autonome ; avant soumission : démarche seulement |

`kind` des erreurs SQL : `vide, trop_longue, caractere_interdit, multi_instructions, instruction_interdite, acces_refuse,
lecture_seule, configuration_verrouillee, table_inconnue, schema_inconnu, colonne_inconnue, colonne_ambigue,
fonction_inconnue, group_by, syntaxe, conversion, memoire, division_par_zero, delai_depasse, occupe, erreur_sql,
fonction_systeme_interdite`.

Chemins du disque : les fonctions système qui exposent des chemins ou exécutent une requête passée en texte
(`duckdb_databases`, `pragma_database_list`, `duckdb_settings`, `current_setting`, `duckdb_temporary_files`, `duckdb_extensions`,
`duckdb_secrets`, `query`, `query_table`, …) sont refusées avant exécution (analyse de l'arbre par `json_serialize_sql`, y compris
sous `EXPLAIN` et dans les sous-requêtes). Les messages d'erreur renvoyés sont nettoyés de tout chemin (base, dossier du compte).

### Soumission (`POST /api/runs/{rid}/submit`)

Corps : `{"confirm_reveal": true, "deliverable": {…§7}?, "self_assessment": {critère: note}?}`.
- Sans `deliverable` : **le brouillon serveur** (`PUT …/draft`) est soumis. Forme historique encore acceptée : le livrable
  directement dans le corps (clés `kpi`, `causes`, …) avec `confirm_reveal` à côté.
- `self_assessment` : corps, sinon `deliverable.self_assessment`, sinon celle du brouillon. Formes acceptées : `{critère: note}`,
  `{section: {critère: note}}`, `[{id, value}]`. Identifiants : `self_assessment_criteria` de `GET /api/missions/{id}`.
- **422** si le livrable est incomplet ou si `confirm_reveal` n'est pas `true` ; rien n'est enregistré ni révélé :
  `{"detail": "Livrable incomplet : rien n'a été soumis ni révélé.", "missing": [{"field", "message"}]}`, `field` ∈
  `kpi.official_value_check`, `kpi.corrected_value`, `kpi.definition_md`, `causes`, `decisions.selected`,
  `decisions.justification_md`, `memo_md`, `confirm_reveal` (dans cet ordre). Règles : valeurs officielle et corrigée
  numériques, définition (`definition_md` ou `definition_id`), au moins 2 causes avec catégorie, périmètre non vide et
  `impact_pts` numérique, au moins 1 décision, justification ≥ 40 mots, mémo ≥ 80 mots (réglables par
  `mission.submission_requirements` : `min_causes`, `min_decisions`, `justification_min_words`, `memo_min_words`).
  La validation de forme (types) reste un 422 `{detail}`.
- 200 : évaluation (ci-dessous) + `debrief_available`.

**Mode autoritaire** : le serveur décide. Une seule tentative `evaluated` par mission : la première créée, tant qu'aucune
soumission n'existe pour la mission ; toute tentative créée ensuite (ou en parallèle, `new: true`) est `training`, quoi que
dise le client. Une soumission n'est `evaluated` que si c'est la première de la mission **et** que la tentative est
`evaluated` ; dès qu'une soumission existe, toutes les autres tentatives de la mission passent `training`. Les soumissions
`training` sont évaluées et affichées (`mode_note`), sans aucune preuve de compétence.

### État d'une tentative (`GET /api/runs/{rid}`)

```
{run_id, mission_id, world_id, mission_title, profile, engine_version, status: "en_cours"|"soumise", created_at, updated_at, submitted_at,
 attempts, activity: {queries (réussies), queries_total, hypotheses, questions, documents_read, hints},
 system_view_level, inbox: [{id, from, role, subject, body_md, unlocked_at, read}],
 questions: {available: [{id, to, text}], asked: [{id, to, text, answer_md, asked_at}]},
 hypotheses: [...], notes: {text_md, updated_at}, hints_used: [{id, tier, text_md, used_at}], hints_remaining,
 milestones: [...], decision_options: [...] | [], decision_options_locked,
 resume: {last_activity_at, saved_queries (5), open_hypotheses, last_milestone: {id, ok, checked_at} | null, next_milestone},
 documents_read: [ids], queries: [200 dernières]}
```

`engine_version` est lu dans `data/<profil>/manifest.json` (`{"engine_version": "…"}`) à la création de la tentative.

### Évaluation

```
{run_id, mission_id, profile, engine_version, attempt, mode: evaluated|training, mode_note?, submission_id, submitted_at,
 evaluation_id, milestones, grid_format?: "structured",
 deliverable_source: body|draft, draft_version: N|null, self_assessment: {critère: note},
 checked_state: {milestones: [{milestone_id, checked_at, ok, draft_version, changed_since_check}],
                 last_checked_draft_version: N|null, differs_from_last_checked: true|false|null},
 sections: [{id: kpi|causes|rejected|decisions|memo|decision_free|transfer, label, nature: auto|self, available, score: 0..1|null, weight,
             found: [texte], missed: [texte], notes: [texte], explanation_md, details}],
 score: {auto: 0..100|null, self: 0..100|null, auto_weight, self_weight},   # jamais additionnés
 skills: [{skill, source: auto|self, score, evidence_md}], hints_used: [{id, tier}], warnings: [texte]}
```

Grille d'auto-évaluation du mémo (Agent 4) : `GET /api/missions/{id}?run_id=<tentative soumise>` ajoute
`self_assessment_criteria: [{id, label, max}]` (identifiants attendus par l'évaluation). Elle n'est jamais exposée avant
soumission : ses libellés viennent du corrigé et orienteraient l'enquête. L'interface la propose sur la page d'évaluation.

L'évaluation expose les **résultats**, jamais les paramètres internes de notation : `details` est limité à
`kpi {player_definition, month}`, `causes {declared_impact_pts, observed_gap_pts, impact_cap_applied}`, `rejected {credited}`,
`decisions {selected, window, metrics, bands, budget_eur_month, over_budget, side_effects, diagnosis_factor, method}`,
sections auto-évaluées `{answered}` ; `explanation_md` est un texte pédagogique fixe (pas le `matching_md`/`rule_md`/`method_md` de la grille).
`evaluate(d, public=False)` garde le détail complet (tests, outils d'auteur).

### Prochaine action (`GET /api/runs/{rid}` → `next_action`, aussi `resume.next_action`)

Calculée à chaque lecture sur l'état réel : `{code, text, tab?, href?, milestone_id?}`, dans cet ordre :
`lire_evaluation` (soumise ; `href: "#/evaluation/<rid>"`), `lire_messages` (messages débloqués non lus ; `tab: "messages"`),
`explorer` (aucune requête réussie ; `tab: "donnees"`), `formuler` (aucune hypothèse ; `tab: "hypotheses"`), `jalon`
(premier jalon non validé ; `tab: "livrable"`, `milestone_id`), `soumettre` (tous les jalons validés ; `tab: "livrable"`).
L'interface doit l'afficher telle quelle plutôt que la déduire d'un état local.

### Signal « modifié depuis la vérification »

Chaque jalon regarde une partie précise du livrable (empreinte canonique, valeurs vides ignorées) : périmètres des causes
(jalon de localisation), catégorie/périmètre/date/impact des causes (appariement), le champ du KPI vérifié, `selected` +
`justification_md` des décisions, le texte du mémo. `checked` (GET/PUT draft) et `checked_state.sections` (évaluation) :
`{section: {changed_since_check, last_checked_at, milestones: {mid: changed}}}`, **seulement pour les sections déjà
vérifiées** (une section jamais vérifiée est absente : ne rien afficher). `checked_state.milestones[]` garde le détail par jalon.

### Règles de notation ajoutées (livraison 2)

- **Preuves des causes** (cycles 2 et 3, décision du Team Lead) : une cause reconnue garde 100 % de son crédit avec au
  moins une requête probante (requête du journal de la tentative, réussie, table métier, plus d'une ligne ou agrégat) ;
  **au plus 50 %** si les requêtes citées appartiennent à la tentative mais sont faibles (`SELECT 1`, table hors métier,
  `DESCRIBE`) — `causes.unsupported_evidence_factor` ; **au plus 20 %** sans aucune preuve (rien de cité, identifiant
  inexistant ou d'une autre tentative) — `causes.no_evidence_factor`. Avoir vu juste sans pouvoir le montrer vaut peu.
- **Contradiction** (cycle 3) : une cause affirmée **et** écartée (même catégorie, alias compris, périmètres compatibles :
  aucun champ commun en désaccord, un périmètre vide écarte toute la catégorie) voit son crédit annulé
  (`causes.contradiction_factor`, défaut 0), avec un retour dans `missed` et `notes` de la section des causes et
  `details.contradictions` (nombre). Mesure sur la grille réelle d'Orvane : un diagnostic complet et étayé, puis les mêmes
  causes écartées, ne garde que **≈ 15 % du score auto** (14,5 % avec la simulation ; 11,8 % sans la section décisions),
  contre 94 % avant (les décisions sont aussi modulées par le diagnostic).
- **Requêtes d'une autre tentative** (cycle 3) : `POST submit` (réponse) et `GET /api/runs/{rid}/draft` renvoient
  `foreign_query_ids: [ids]` (identifiants cités dans `causes[].query_ids` et `rejected[].query_ids` absents du journal de
  cette tentative, dans l'ordre d'apparition) et `foreign_query_message` (texte à afficher, `null` si la liste est vide).
- **Écarter une vraie cause** (cycle 2) : pénalité `rejected.rejecting_true_cause_penalty` (0,15 de section, de l'ordre du
  crédit d'une piste bien écartée). Vise une vraie cause : appariement complet, ou catégorie d'une vraie cause **sans
  périmètre** (toute la catégorie est écartée), ou catégorie et périmètre compatibles sauf correspondance exacte avec une
  fausse piste. La part que la section « pistes écartées » ne peut absorber (score déjà nul) est reportée sur la section
  des causes, à poids égal dans le total : « tout écarter » coûte des points.
- **Mémo** (cycle 2) : la détection des rubriques du jalon M5 compare par racine, sans accents (« décid » reconnaît
  « Décisions »), et ajoute un vocabulaire générique de rédaction (`MEMO_SYNONYMS` : confiance, limite, risque, budget,
  recommandation, action…). Elle reste **indicative** : c'est un contrôle de présence pour le jalon, jamais une note du fond
  (le mémo est auto-évalué).
- **Corrigé** (cycle 2) : les marqueurs `{{truth.decisions.singles.<D>.…}}` sont résolus à la demande par
  `simbridge.evaluate_decisions([D])` sur la période `truth.decisions.period` et les graines de la grille (cache disque
  d'`arena.sim` ; mémoire du processus ensuite). Premier affichage lent si le cache est froid (≈ 45 s pour onze décisions
  sur demo), ensuite immédiat.

- **Preuves** : une requête citée (`query_ids`) n'appuie une affirmation que si elle a réussi, lit au moins une table des
  schémas métier `erp`, `wms`, `tms`, `hr`, `bi` (hors `DESCRIBE`/`SUMMARIZE`/`EXPLAIN`), et renvoie plus d'une ligne **ou**
  agrège (fonction d'agrégat ou `GROUP BY`). `SELECT 1` ne vaut rien. Tables lues et agrégation : analyse de l'arbre de DuckDB,
  enregistrée avec la requête (complétée à la soumission pour les requêtes plus anciennes).
- **Impacts gonflés** : si la somme des impacts déclarés dépasse l'écart observé + tolérance, le crédit des causes est
  multiplié par `(écart + tolérance) / somme déclarée`, plancher `causes.impact_cap.min_kept` (0,1) : impacts ×10 ⇒ environ
  un dixième du crédit conservé.
- **Décisions sans diagnostic** : le score des décisions est multiplié par `max(0,3 ; score des causes)`
  (`decisions.diagnosis_floor`). Une bonne décision sans diagnostic est un pari : le résultat simulé peut être bon par chance
  ou par essais, il ne démontre pas la compréhension du problème ; le plancher garde une part du mérite de la décision.
- **Jalon de localisation** (`causes.list[*].scopes`) : un périmètre « joker » (vide) de la grille ne compte pas ; au moins
  un champ exigé doit être juste.
- **Gabarits** : les messages de jalon et de retour reçoivent `{n}`, `{count}`, `{n_declared}`, `{n_scopes_ok}`,
  `{n_matched}`, `{n_impact_ok}`, `{share_explained}` (somme des impacts déclarés / écart observé, en %), `{cost}`,
  `{budget}`, `{n_words}`, `{n_required}`, `{max_words}`, `{missing}` (rubriques absentes), `{found}`, `{gap}`, `{credit}`,
  `{matched_definition}` ; une clé inconnue s'affiche « — », jamais une accolade (test `tests/engine/test_contenu_reel.py`
  sur la grille réelle).

## Déclencheurs (`inbox.json`)

Contrat : `{"at":"start"}`, `{"after_queries":N}` (requêtes **réussies**), `{"after_hypotheses":N}` (créées, suppression
comprise), `{"after_message":"id"}` (message lu, ou toute action du joueur postérieure à son arrivée), `{"day":N}`
(N jours calendaires depuis le début de la tentative). **Ajouts** : `{"after_question":"qid"}`, `{"after_document":"doc_id"}`.
Tout déclencheur inconnu est une erreur de contenu explicite.

## `mission.json` : champs lus par le moteur (en plus du contrat)

- `unlock.system_view_level_1 = {"queries": N, "hypotheses": M}` ou `{"after_queries": N}` (clé absente = 0 ; sans règle : 10 et 2 ;
  `"start"` : dès le début).
- `submission_requirements` (facultatif) : seuils de complétude de la soumission (voir « Soumission »).
- `milestones: [{id, label, description_md?, check, feedback_ok_md?, feedback_ko_md?, feedback_self_md?}]` avec
  `check.kind` ∈ `value` (`unit: "pct"` pour comparer fractions et %, `tolerance` en points, `input` pour l'interface),
  `choice` (`options`), `activity` (`after_queries`, `after_hypotheses`), `self`. `max_attempts` (défaut 3) pour value/choice.
  L'attendu n'est **jamais** dans `mission.json` : il vient de la grille (`answer-key.milestones.<id>.expected` ou `.truth_path`).
  La réponse dit seulement juste/pas encore, avec le message prévu.
- `scenario` (facultatif) : identifiant de scénario pour `evaluate_decisions` (défaut : `answer-key.scenario`, puis l'id de mission).

## Grille structurée (format de l'Agent 2) — `evaluation_grid.py`

Reconnue par la présence de `blocks` ou `causes.list`. Interprétation des clés :
`blocks` (poids ; `memo_self` → section `memo`), `hints_penalty.tier_3_on_cause` (crédit de la cause visée × (1 − p), la
cause d'un indice est son champ `cause` = `id` ou `truth_id` de l'entrée), `kpi.definitions[].truth_path/accepted_as_corrected`,
`kpi.optional_definitions_if_present_in_truth[]`, `kpi.items[]` (item à `truth_path` : contrôle de valeur ; item à `dimensions` :
mots-clés, `min_dimensions` ; autre : valeur corrigée vs définition acceptée la plus proche, nulle si égale à l'officielle),
`causes.list[]` (`categories[{id,credit}]`, `scopes[{scope,credit}]`, `scope_extra_allowed`, `start_month{expected,accepted,partial}`,
`impact{truth_path,tolerance_abs_pts,tolerance_rel}` ; `contribution_pts_by_definition.<def>` prioritaire si la définition
du joueur est reconnue ; `bonus_insights[{credit, keywords_all}]` cherchés dans `evidence_md`), `causes.declared_as_cause_penalty`,
`causes.unsupported_cause_penalty` (**défaut = declared_as_cause_penalty**), `causes.max_penalty`, `causes.match_threshold` (0,3),
`causes.impact_cap` ; `rejected.red_herrings[{categories, scopes, credit_if_rejected}]`, `rejected.rejecting_true_cause_penalty`,
`rejected.min_reason_words` (sinon « au moins N mots » lu dans `rule_md`, défaut 15), `rejected.require_query` (**défaut vrai**) ;
`decisions.budget{envelope_eur_month, fallback_static_costs_eur_month, over_budget_tolerance (0,02), over_budget_cap (0,3)}`,
`decisions.scoring.components[]` (`otd_gain`, `efficiency`, `causal_coverage` via `decision_to_cause`, toute autre composante =
« au moins une de ces décisions est retenue » avec `decisions`/`requires`, sinon identifiants `D…` lus dans `rule`),
`decisions.reference_combinations[]` (rejouées ; meilleure sous budget = référence), `decisions.traps[]` (`id` = décision),
`decisions.seeds` (transmis au moteur), `decisions.free_text.criteria` ; `memo.criteria[]` et `memo.scale` (max = plus grande clé) ;
`milestones.list[]` : `uses` ∈ `kpi.items[id=…]` · `causes.list[*].scopes` · `causes…` · `decisions…` · `memo…` ; seuils lus
dans `ok_if` (« au moins N », « ≥ N mots », « ≤ N mots », rubriques « nom (mot|mot) ») ou dans des champs explicites
`min_count`, `min_credit`, `min_justification_words`, `max_words`, `rubrics`, `min_rubrics`, `max_attempts` ; messages
`message_ok_md`/`message_ko_md`/`message_partial_md` (clés de gabarit : voir « Règles de notation ajoutées »).
Sans moteur de simulation, la section décisions n'est **pas notée** (le coût statique est indiqué).

## Format de grille simple `sealed/missions/<id>/answer-key.json` (toutes les clés sont facultatives)

```jsonc
{
  "scenario": "orvane-otd",
  "weights": {"kpi": 20, "causes": 35, "rejected": 10, "decisions": 20, "memo": 10, "transfer": 5},
  "kpi": {"month": "2026-05", "official_definition": "<id dans truth.kpi.definitions>",
          "accepted_definitions": [{"id": "<def>", "label": "…", "keywords": ["…"], "credit": 1.0}],
          "tolerance_pts": 0.3, "corrected_tolerance_pts": 0.5},
  "causes": [{"truth_id": "C1", "weight": 1.0, "label": "…", "categories": ["<catégories acceptées>"],
              "scope_keys": ["warehouse"], "scope_alternatives": [{"warehouse": "…"}],
              "start_tolerance_months": 1, "impact_tolerance_abs_pts": 1.0, "impact_tolerance_rel": 0.35, "month": "2026-05"}],
  "red_herrings": [{"truth_id": "R1", "label": "…", "categories": ["…"], "scope_keys": [], "weight": 1.0}],
  "false_cause_penalty": 0.08,               // par cause affirmée sans correspondance (× 1 / 0,75 / 0,4 selon la confiance)
  "rejected_true_cause_penalty": 0.15,       // écarter une vraie cause
  "impact_cap": {"observed_gap_pts": null, "truth_path": null, "tolerance_pts": 2.0, "rate": 0.5, "max_penalty": 0.25},
  "decisions": {"window": {"start": "2026-06-01", "end": "2026-08-31"}, "budget_eur_month": null,
                "reference_gain_pts": null, "reference_selection": ["D…"], "default_reference_gain_pts": 3.0,
                "notes": {"D1": "explication montrée après soumission"}, "static_scores": {"D1": 0.5}},
  "memo_rubric": [{"id": "memo_clarte", "label": "…", "max": 3, "skill": "communication"}],
  "memo_max_words": 300,
  "transfer": {"id": "transfert", "question_md": "Où avez-vous déjà vu ce mécanisme dans une vraie entreprise ?",
               "criteria": [{"id": "transfert_mecanisme", "label": "…", "max": 3}], "skill": "systems"},
  "milestones": {"<milestone_id>": {"expected": ["…"]} | {"truth_path": "kpi.definitions.<def>.monthly.2026-05"}},
  "hint_penalty": {"1": 0, "2": 0.02, "3": 0.05},
  "skills": {"kpi": ["kpi", "data_quality"], "causes": ["root_cause", "investigation"], "…": []}
}
```

Règles :
- **Cause** : reconnue si la catégorie est acceptée (identifiant ou libellé de `mission.cause_categories`) et le périmètre
  juste à ≥ 50 % ; crédit = 0,5 × périmètre + 0,25 × date (exacte ±tolérance → 1, un mois de plus → 0,5) + 0,25 × impact
  (|écart| ≤ max(abs, rel × vérité) → 1, ≤ 2× → 0,5). Appariement glouton un-pour-un.
- **Plafond d'impact** : si la somme des |impacts| déclarés dépasse l'écart observé (défaut : somme des contributions de la
  vérité pour le mois) + tolérance, pénalité proportionnelle, plafonnée.
- **Piste écartée** créditée seulement si catégorie (+ périmètre non contradictoire) correspond à une fausse piste **et** au
  moins un `query_id` cité est une requête réussie de la tentative.
- **KPI** : 40 % valeur officielle recalculée, 60 % valeur corrigée selon la définition déclarée (reconnue par id/mots-clés ;
  sinon 75 % du crédit si la valeur correspond à une définition acceptée). Fractions et pourcentages sont équivalents.
- **Décisions** : gain d'OTD (contrefactuel) / gain de référence, × facteur budget (1 si surcoût ≤ enveloppe, décroît
  linéairement jusqu'à 0 à 2× l'enveloppe). Sans moteur : `static_scores` si fournis, sinon section non notée.
- `memo` et `transfer` : `self`, notés seulement si `self_assessment` renseigne les critères ; jamais comptés dans le score auto.

## Intégration avec `arena.sim` (Agent 1)

Voir la docstring de `arena/engine/simbridge.py`. Fonctions appelées : `logistics.load_config(profile=, scenario=)`,
`logistics.levers(cfg)`, `logistics.simulate(cfg, seed=, start=, end=, overrides=, outputs="series")`,
`arena.sim.evaluate_decisions(profile=, scenario=, decisions=[…], start=, end=)` (ou `logistics.evaluate_decisions`) →
`{"baseline": {otd, cost_eur_month|cost_total, penalties, overtime_hours}, "scenario": {…}}` (ou directement
`otd_gain_pts`, `extra_cost_eur_month`), facultatif `logistics.lab_models()`. Sans `lab_models()`, registre par défaut :
`ecole` (scénario `ecole`) et `orvane` (scénario `orvane-otd`, ouvert après soumission de `orvane-otd`).
