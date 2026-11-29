# Certification — TITAN AI LAB 0.9.0

- Généré : 2026-11-29T15:27:02+00:00 — commit `305b624`
- **Verdict : NON CERTIFIÉE — tests critiques bloqués : OR-3, PK-2, GH-1**
- Version stable 1.0 autorisée : non

## Tests

| Total | Exécutés | Réussis | Échoués | Ignorés | Taux (exécutés) |
|---|---|---|---|---|---|
| 387 | 386 | 386 | 0 | 1 | 100.00% |

Pytest : 368 — Rust : 19. Les tests ignorés ne comptent pas comme réussis.

## Fonctionnalités

| ID | Fonctionnalité | Critique | Statut | Réussis | Échoués | Ignorés | Bloqués | Limites |
|---|---|---|---|---|---|---|---|---|
| CORE-1 | Rust Core : processus, annulation, IPC, bus, métriques, hachage | oui | **PASS** | 19 | 0 | 0 | 0 |  |
| CORE-2 | Pont Python ↔ Rust et repli Python | oui | **PASS** | 20 | 0 | 0 | 0 | Le repli Python a un contrôle de commandes plus réduit. |
| DB-1 | SQLite : migrations, index, transactions, FTS5, sauvegardes, réparation | oui | **PASS** | 16 | 0 | 0 | 0 |  |
| AG-1 | Trois agents autonomes | oui | **PASS** | 6 | 0 | 0 | 0 |  |
| AG-2 | Agent Factory (15 agents) |  | **PASS** | 3 | 0 | 0 | 0 |  |
| BR-1 | Cerveaux indépendants et persistants (4 compartiments) | oui | **PASS** | 5 | 0 | 0 | 0 |  |
| BR-2 | Vérification et provenance des connaissances | oui | **PASS** | 4 | 0 | 0 | 0 |  |
| RT-1 | Local Intelligence Router (10 étapes, 3 modes) | oui | **PASS** | 37 | 0 | 0 | 0 | Correspondance lexicale, sans modèle local : des reformulations éloignées passent par OpenRouter. |
| RT-2 | Exécution locale hors ligne | oui | **PASS** | 1 | 0 | 0 | 0 |  |
| OR-1 | OpenRouter : catalogue, gratuits d'abord, secours, retry, cache, quotas, journal (serveur simulé) | oui | **PASS** | 12 | 0 | 0 | 0 | Testé avec un simulateur : ne remplace pas OR-3. |
| OR-2 | OpenRouter : catalogue réel |  | **PASS** | 1 | 0 | 0 | 0 |  |
| OR-3 | OpenRouter : conversation et apprentissage réels | oui | **BLOCKED** | 0 | 0 | 1 | 0 | Nécessite une clé API. |
| EV-1 | Brain Evolution : mesures et graphiques |  | **PASS** | 4 | 0 | 0 | 0 |  |
| AR-1 | Competition Arena |  | **PASS** | 4 | 0 | 0 | 0 | Agents évalués l'un après l'autre. Évaluation croisée réelle non testée sans clé. |
| MI-1 | Mission Engine : cycle, permissions, budget, reprise | oui | **PASS** | 11 | 0 | 0 | 0 |  |
| DE-1 | Autonomous Development Engine (modèle simulé) | oui | **PASS** | 13 | 0 | 0 | 0 | Projets Python en bibliothèque standard. Pas d'installation de dépendances ni de génération Rust/JS testée. Qualité réelle liée au modèle : voir OR-3. |
| SK-1 | Skill Factory : création, tests, validation, partage, amélioration, import | oui | **PASS** | 17 | 0 | 0 | 0 | 11 compétences fournies, 8 catégories. |
| LE-1 | Learning Center |  | **PASS** | 2 | 0 | 0 | 0 | Transcriptions audio/vidéo non importées automatiquement. |
| PC-1 | PC Control : permissions, confinement, corbeille | oui | **PASS** | 6 | 0 | 0 | 0 | Ouverture réelle d'applications non exécutée pendant les tests automatiques. |
| ST-1 | Arrêt d'urgence | oui | **PASS** | 4 | 0 | 0 | 0 |  |
| FI-1 | File Intelligence (14 formats) |  | **PASS** | 2 | 0 | 0 | 0 | PDF scannés : pas de reconnaissance de caractères. |
| BW-1 | Automatisation de navigateur (navigateur réel) |  | **PASS** | 4 | 0 | 0 | 0 | Testé sur Chromium et un site local. |
| DO-1 | Document Analyzer |  | **PASS** | 2 | 0 | 0 | 0 | Contradictions : heuristique à confirmer. |
| RE-1 | Recherche web sécurisée |  | **PASS** | 5 | 0 | 0 | 0 | Recherche par Wikipédia ou adresses fournies ; pas de moteur généraliste. |
| BI-1 | Business Intelligence |  | **PASS** | 2 | 0 | 0 | 0 |  |
| CL-1 | Cloud : synchronisation, conflits, reprise, file de missions |  | **PASS** | 8 | 0 | 0 | 0 | Collections synchronisées : mémoire, finances, rapports. Les cerveaux restent locaux. |
| CL-2 | Cloud sur PostgreSQL réel |  | **PASS** | 4 | 0 | 0 | 0 |  |
| CL-3 | Déploiement sur un VPS réel |  | **BLOCKED** | 0 | 0 | 0 | 1 | Nécessite un serveur. Image Docker non construite ici. |
| AU-1 | Automatisations |  | **PASS** | 3 | 0 | 0 | 0 |  |
| RP-1 | Rapports |  | **PASS** | 1 | 0 | 0 | 0 |  |
| VO-1 | Transcription vocale (modèle réel) |  | **EXPERIMENTAL** | 1 | 0 | 0 | 0 | Testée sur une voix de synthèse, pas sur un microphone. |
| VO-2 | Microphone et voix de synthèse |  | **BLOCKED** | 1 | 0 | 0 | 1 | Écoute réelle à valider par l'utilisateur. |
| ME-1 | Mémoire et personnalité |  | **PASS** | 2 | 0 | 0 | 0 |  |
| DR-1 | Dream Mode |  | **PASS** | 1 | 0 | 0 | 0 |  |
| UI-1 | Interface : 19 pages reliées | oui | **PASS** | 25 | 0 | 0 | 0 |  |
| UI-2 | Responsive, accessibilité de base, contraste |  | **PASS** | 6 | 0 | 0 | 0 | Pas de test avec un lecteur d'écran. |
| SE-1 | Permissions, confirmations, autorité utilisateur | oui | **PASS** | 7 | 0 | 0 | 0 |  |
| SE-2 | Bac à sable et inspection des scripts | oui | **PASS** | 93 | 0 | 0 | 0 | Défense en profondeur : pas une frontière contre un exploit natif. |
| SE-3 | Secrets chiffrés, masqués des journaux et des requêtes | oui | **PASS** | 4 | 0 | 0 | 0 | Windows : DPAPI. Ailleurs : fichier de clé 0600. |
| SE-4 | Contenus non fiables : injection, fichiers malveillants, SSRF | oui | **PASS** | 9 | 0 | 0 | 0 |  |
| MO-1 | Surveillance des ressources et de l'API |  | **PASS** | 1 | 0 | 0 | 0 |  |
| FN-1 | Finance Center |  | **PASS** | 1 | 0 | 0 | 0 |  |
| QA-1 | Diagnostic intégré | oui | **PASS** | 2 | 0 | 0 | 0 |  |
| AP-1 | API locale |  | **PASS** | 3 | 0 | 0 | 0 |  |
| PK-1 | Application empaquetée autonome (macOS, cette machine) |  | **PASS** | 1 | 0 | 0 | 0 | Non signée. |
| PK-2 | Installateur Windows construit et testé | oui | **BLOCKED** | 0 | 0 | 0 | 1 | Nécessite un environnement Windows (GitHub Actions prévu). |
| PK-3 | Version Linux construite et testée |  | **BLOCKED** | 0 | 0 | 0 | 1 | Nécessite un environnement Linux (GitHub Actions prévu). |
| GH-1 | Dépôt GitHub publié et vérifié | oui | **BLOCKED** | 0 | 0 | 0 | 1 | Nécessite l'autorisation du compte. |

## Échecs

Aucun.

## Tests ignorés

- `test_external::test_real_openrouter_chat_and_learning` — TITAN_TEST_OPENROUTER_KEY not provided

## Statuts

PASS : tous les tests associés exécutés et réussis. BLOCKED : environnement ou service absent. EXPERIMENTAL : testé partiellement. IMPLEMENTED : écrit, non testé.
