# Registre des problèmes

Format : reproduction → cause → correction → preuve de retest.

## ISSUE-001 — Une annulation pouvait doubler la tâche visée (Rust Core) — CORRIGÉ
- **Reproduction** : envoyer `run` puis `cancel` sans pause à un `titan-core` qui vient de démarrer ; test `cancel_stops_a_running_task_while_others_are_served` en échec intermittent.
- **Cause** : chaque requête était traitée dans sa propre tâche Tokio ; l'ordre d'arrivée n'était pas garanti, donc `cancel` pouvait s'exécuter avant l'enregistrement de `run`.
- **Correction** : admission synchrone des tâches et traitement ordonné des messages de contrôle dans la boucle de lecture (`core-rust/src/ipc.rs`, `process.rs`). Les pauses ont été retirées des tests.
- **Retest** : 5 exécutions complètes consécutives, 19/19 tests réussis à chaque fois.
