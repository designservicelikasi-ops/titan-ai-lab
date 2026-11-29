# Rapport de livraison — TITAN AI LAB 0.9.0

Date : 2026-11-29. Commit testé : `305b624`.

## A. Résumé exécutif

- **Verdict : NON CERTIFIÉE — tests critiques bloqués : OR-3, PK-2, GH-1.** Ce n'est pas une version 1.0 stable.
- Tests : 386 exécutés, 386 réussis, 0 échec, 1 ignoré (100% des tests exécutés).
- Deuxième passage complet sur le même code : 363 réussis, 0 échec (4 tests réseau volontairement désactivés, plus le test OpenRouter).
- Bloqués faute d'accès : OpenRouter réel (clé), installateur Windows (aucun Windows ici), publication GitHub (compte non connecté).

## B. Développement

Architecture et décisions : [ARCHITECTURE.md](../ARCHITECTURE.md). Rust 1000 lignes, moteur Python 6390, interface 2671, cloud 317, tests 2951. Problèmes trouvés et corrigés : [ISSUES.md](../ISSUES.md) (13 entrées).

Non implémenté : reconnaissance de caractères, moteur de recherche web généraliste, génération de projets autres que Python, import automatique de transcriptions vidéo, synchronisation des cerveaux, signature de code.

## C. Tests

| Test | Résultat | Preuve | Commentaire |
|---|---|---|---|
| Rust build et tests | PASS | data/rust.log | 19 tests, clippy sans avertissement |
| Python tests | PASS | data/pytest.log | 368 tests |
| Brain persistence | PASS | test_brain_3, kill -9 | redémarrage et arrêt brutal réels |
| OpenRouter simulé | PASS | pytest | ne remplace pas le test réel |
| OpenRouter catalogue réel | PASS | test_real_openrouter_catalog | |
| OpenRouter conversation réelle | BLOCKED | — | clé absente |
| Offline execution | PASS | test_brain_4 | réseau coupé dans un vrai processus |
| PostgreSQL réel | PASS | test_pg_* | |
| Interface | PASS | test_ui.py | chaque bouton cliqué sur 19 pages |
| Application autonome macOS | PASS | empaquetée puis exécutée | démarrage 12891 ms (premier) / 1679 ms, RAM 213.7 Mo, 19 pages, 0 erreur, copié hors du dépôt, sans Python ni variables d'environnement |
| Windows installer | BLOCKED | — | scripts prêts, jamais exécutés |
| Linux | BLOCKED | — | scripts prêts, jamais exécutés |
| Workflows GitHub Actions | NON EXÉCUTÉ | — | écrits, jamais lancés |
| Security | PASS | test_foundation.py | auto-audit, pas d'audit externe |

## D. Fonctionnalités

Tableau complet, limites comprises : [CERTIFICATION.md](CERTIFICATION.md).

## E. Cerveaux (installation neuve, après premier démarrage)

| Agent | État | Connaissances | Compétences | Validées | Réutilisées | Tâches sans API | Réussite |
|---|---|---|---|---|---|---|---|
| TITAN ONE | intègre | 0 | 2 | 2 | 0 | 0 | non mesuré |
| TITAN TWO | intègre | 0 | 5 | 5 | 0 | 0 | non mesuré |
| TITAN THREE | intègre | 0 | 4 | 4 | 0 | 0 | non mesuré |

Réduction d'appels mesurée (test 9, **API simulée**, 5 tâches similaires) : 5 appels avant apprentissage, 0 après ; résultats vérifiés 0/5 puis 5/5 ; durée moyenne 1 ms puis 39 ms. La durée « avant » est celle du simulateur : elle ne représente pas un vrai réseau.

## F. Performances mesurées (Darwin arm64 8 cœurs 8 Go)

| Mesure | Valeur | Objectif |
|---|---|---|
| kernel_start_ms | 27 | ≤ 3000 (atteint) |
| local_answer_ms_p95 | 44.7 | ≤ 400 (atteint) |
| memory_search_ms_p95 | 1.4 | ≤ 50 (atteint) |
| brain_search_5000_ms_p95 | 4.2 | ≤ 100 (atteint) |
| rss_mb_idle | 74.8 | ≤ 300 (atteint) |
| route_ms_p95 | 0.9 | ≤ 50 (atteint) |
| Interface : démarrage / RAM, toutes pages ouvertes | 1632 ms / 229.1 Mo | — |
| Page la plus lente | 67.8 ms | — |
| 8 tâches locales en parallèle | 110 ms | — |
| Indexation de 300 fichiers | 117 ms | — |
| Processeur au repos (moteur) | 0.0 % | — |

Mesuré sur un Mac M1, pas sur le PC i5 8e génération visé : à remesurer dessus.

## G. Sécurité

Contrôles, tests et risques résiduels : [SECURITY.md](../SECURITY.md). Vulnérabilités trouvées par auto-audit et corrigées : ISSUE-001, ISSUE-012. Aucune application n'est parfaitement sûre.
