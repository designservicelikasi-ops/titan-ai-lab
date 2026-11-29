# Registre des problèmes

Format : reproduction → cause → correction → preuve de retest.

## ISSUE-001 — Une annulation pouvait doubler la tâche visée (Rust Core) — CORRIGÉ
- **Reproduction** : envoyer `run` puis `cancel` sans pause à un `titan-core` qui vient de démarrer ; test `cancel_stops_a_running_task_while_others_are_served` en échec intermittent.
- **Cause** : chaque requête était traitée dans sa propre tâche Tokio ; l'ordre d'arrivée n'était pas garanti, donc `cancel` pouvait s'exécuter avant l'enregistrement de `run`.
- **Correction** : admission synchrone des tâches et traitement ordonné des messages de contrôle dans la boucle de lecture (`core-rust/src/ipc.rs`, `process.rs`). Les pauses ont été retirées des tests.
- **Retest** : 5 exécutions complètes consécutives, 19/19 tests réussis à chaque fois.

## ISSUE-002 — Le nom « achat » classait un simple calcul en risque élevé — CORRIGÉ
- **Reproduction** : « Calcule la marge commerciale pour un coût d'achat de 60… » était routé HYBRID au lieu d'INTERNAL.
- **Cause** : la détection de risque comparait des racines de mots ; « achat » et « achète » se confondaient.
- **Correction** : détection des formes verbales d'action (`intelligence_router/router.py`) ; le contenu cité ou collé n'est plus pris pour une instruction.
- **Retest** : 9 cas `test_risk_detects_actions_not_nouns` + suite du routeur.
