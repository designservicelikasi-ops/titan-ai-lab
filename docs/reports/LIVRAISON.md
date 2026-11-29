# Rapport de livraison — TITAN AI LAB 0.9.0

Date : 2026-11-29. Commit testé : `2302b51`.

## A. Résumé exécutif

- **Verdict : CONDITIONAL PASS.** Ce n'est pas une version 1.0 stable. Restent : serveur VPS (CL-3) et écoute réelle (VO-2) bloqués, dictée (VO-1) expérimentale.
- Mac M1, réseau et OpenRouter réels : 388 tests exécutés (369 Python, 19 Rust), 388 réussis, 0 ignoré.
- GitHub Actions ([CI](https://github.com/designservicelikasi-ops/titan-ai-lab/actions/runs/46296778979)) : 360 réussis, 0 échec, 9 ignorés (services externes) sur Windows Server 2025, Ubuntu et macOS ; PostgreSQL 4/4.
- Premier passage sur GitHub (commit `9646560`) : 5 échecs Windows, 2 échecs Ubuntu. Corrigés : ISSUE-014 à 017.
- [Installateur Windows](https://github.com/designservicelikasi-ops/titan-ai-lab/actions/runs/46299190569) : 9 étapes sur 9.

- Release : [v0.9.0](https://github.com/designservicelikasi-ops/titan-ai-lab/releases/tag/v0.9.0), pré-version, construite au commit `f77ebd2` (même code que `2302b51`).

## B. Développement

Architecture et décisions : [ARCHITECTURE.md](../ARCHITECTURE.md). Rust 1000 lignes, moteur Python 6390, interface 2671, cloud 317, tests 2951. Problèmes trouvés et corrigés : [ISSUES.md](../ISSUES.md) (17 entrées).

Non implémenté : reconnaissance de caractères, moteur de recherche web généraliste, génération de projets autres que Python, import automatique de transcriptions vidéo, synchronisation des cerveaux, signature de code.

## C. Tests

| Test | Résultat | Preuve | Commentaire |
|---|---|---|---|
| Rust build et tests | PASS | data/rust.log | 19 tests, clippy sans avertissement |
| Python tests | PASS | data/pytest.log | 369 tests, Mac M1 |
| Brain persistence | PASS | test_brain_3, kill -9 | redémarrage et arrêt brutal réels |
| OpenRouter simulé | PASS | pytest | ne remplace pas le test réel |
| OpenRouter catalogue réel | PASS | test_real_openrouter_catalog | |
| OpenRouter conversation réelle | PASS | test_real_openrouter_chat_and_learning | essai court : 2 appels, modèle gratuit, 0 $, sur le Mac. Pas exécuté sur GitHub (aucune clé) |
| Offline execution | PASS | test_brain_4 | réseau coupé dans un vrai processus |
| PostgreSQL réel | PASS | test_pg_* | |
| Interface | PASS | test_ui.py | chaque bouton cliqué sur 19 pages |
| Application autonome macOS | PASS | empaquetée puis exécutée | démarrage 13392 ms (premier) / 1677 ms, RAM 213.7 Mo, 19 pages, 0 erreur, copiée hors du dépôt, sans Python |
| Windows installer | PASS | data/windows-installer.json | machine neuve, Windows Server 2025, affichage réel : premier démarrage 8492 ms, 229,5 Mo. Pas testé sur un PC Windows 10/11 ; redémarrage du PC simulé |
| Linux | PASS | data/linux-smoke.json | Ubuntu 22.04 sans écran, 19 pages, 0 erreur |
| Workflows GitHub Actions | PASS | [CI](https://github.com/designservicelikasi-ops/titan-ai-lab/actions/runs/46296778979), [installateurs](https://github.com/designservicelikasi-ops/titan-ai-lab/actions/runs/46299190569) | le job « openrouter-real » n'a testé que le catalogue |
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

Mesuré au commit `305b624` sur un Mac M1, pas sur le PC i5 8e génération visé : à remesurer dessus.

## G. Sécurité

Contrôles, tests et risques résiduels : [SECURITY.md](../SECURITY.md). Vulnérabilités trouvées par auto-audit et corrigées : ISSUE-001, ISSUE-012. Aucune application n'est parfaitement sûre.
