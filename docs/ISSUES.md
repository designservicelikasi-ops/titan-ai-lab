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

## ISSUE-003 — Une étape pouvait être confiée à un agent ignorant une compétence détenue par un autre — CORRIGÉ
- **Reproduction** : mission « Calcule la moyenne de la liste [1, 2, 3] » attribuée à TITAN THREE et mise en attente d'API alors que TITAN TWO sait l'exécuter localement.
- **Cause** : attribution par domaine uniquement.
- **Correction** : `AgentRuntime.best_agent` consulte les cerveaux avant d'attribuer.
- **Retest** : `test_subtask_goes_to_the_agent_that_knows`, `test_mission_full_cycle_local`, `test_parallel_missions`.

## ISSUE-004 — Une compétence vaguement similaire captait la demande en mode HYBRID — CORRIGÉ
- **Reproduction** : « Analyse le fichier evil.txt » → réponse « il me manque : code ».
- **Correction** : complétion de paramètres réservée aux compétences au-dessus du seuil de correspondance.
- **Retest** : `test_vaguely_similar_skill_does_not_capture_request`.

## ISSUE-005 — Les listes numérotées produisaient une étape « 1 » — CORRIGÉ
- **Correction** : le point d'une numérotation n'est plus un séparateur. **Retest** : `test_decomposition`.

## ISSUE-006 — L'autodiagnostic gonflait les statistiques de l'agent — CORRIGÉ
- **Correction** : exécution sans enregistrement. **Retest** : `test_diagnostics_do_not_pollute_statistics_and_detect_failures`.

## ISSUE-007 — Une mission interrompue pendant sa dernière tentative plantait à la reprise — CORRIGÉ
- **Correction** : une tentative interrompue n'est plus comptée ; une étape en échec arrête les suivantes (SKIPPED). **Retest** : `test_recovery_after_kill_9`, `test_mission_failure_is_reported_and_stops`.

## ISSUE-008 — Barres des graphiques non remplies — CORRIGÉ
- **Reproduction** : seul le sommet arrondi des barres apparaissait (règle de remplissage pair-impair). Détecté par inspection visuelle.
- **Correction** : remplissage `WindingFill`. **Retest** : `test_charts_really_paint_their_marks` compte les pixels réellement peints.

## ISSUE-009 — Arrêt d'urgence rogné et pages débordantes sous 900 px — CORRIGÉ
- **Correction** : lignes qui se replient (`Flow`), barre d'état adaptative. **Retest** : `test_responsive_no_clipped_button` à 1320, 1024 et 780 px sur les 19 pages.

## ISSUE-010 — Un événement d'arrière-plan effaçait les réglages en cours de saisie — CORRIGÉ
- **Retest** : `test_scenario_settings_persist_and_background_events_keep_edits`.

## ISSUE-011 — Heures affichées en UTC, « & » absent du menu, nombres au format anglais — CORRIGÉ

## ISSUE-012 — Évasions du bac à sable (auto-audit) — CORRIGÉ
- **Reproduction** : lecture de fichiers via `sqlite3`, écriture via `dbm`, processus via `_posixsubprocess.fork_exec`, `mkfifo` ; désactivation du crochet par la frame de l'exception ; remplacement de `posixpath` ; chemins relatifs à un descripteur de dossier.
- **Cause** : certains modules C n'émettent pas d'événement d'audit ; le crochet exposait un état modifiable et dépendait de modules modifiables.
- **Correction** : crochet dans un espace de noms privé, types exacts, arrêt du processus en cas de violation, modules natifs retirés, descripteurs de dossiers et liens interdits, inspection statique étendue.
- **Retest** : `test_sandbox_resists_escape` (16 attaques × 2 moteurs), `test_sandbox_allows_ordinary_work`.
- **Risque résiduel** : métadonnées (taille, existence) lisibles ; un exploit natif reste possible.

## ISSUE-013 — Le diagnostic réseau dépendait d'un message d'erreur — CORRIGÉ
- **Reproduction** : après ISSUE-012, trois tests en échec alors que le réseau était bien bloqué.
- **Correction** : un serveur local réel doit ne recevoir aucune connexion. **Retest** : `test_diagnostic_notices_an_open_network` vérifie aussi que le contrôle échoue si le réseau est ouvert.

## ISSUE-014 — Copie de fichiers impossible dans le bac à sable sous Linux — CORRIGÉ
- **Reproduction** : GitHub Actions, Ubuntu, `test_sandbox_allows_ordinary_work` : `module 'os' has no attribute 'sendfile'`.
- **Cause** : `os.sendfile` est retiré (aucun événement d'audit), mais `shutil` l'utilise sous Linux.
- **Correction** : `shutil` copie par lecture/écriture surveillées ; `sendfile` reste interdit. **Retest** : même test, Ubuntu.

## ISSUE-015 — `import zoneinfo` refusé dans le bac à sable sous Windows — CORRIGÉ
- **Reproduction** : GitHub Actions, Windows, même test : `import of _imp halted`.
- **Cause** : le premier appel à `sysconfig` charge `_imp` sous Windows. **Correction** : appel fait avant la fermeture ; `_imp` reste interdit.

## ISSUE-016 — Tests de mise en page sans police sous Windows — CORRIGÉ
- **Reproduction** : GitHub Actions, Windows, `test_responsive_no_clipped_button` (3 échecs), chaque caractère mesurant 13 px.
- **Cause** : le mode sans écran de Qt ne trouve aucune police sous Windows. **Correction** : dossier de polices de Windows ; contrôle de mise en page inchangé.
- **Retest** : `test_layout_is_measured_with_real_fonts` échoue si les polices manquent.

## ISSUE-017 — L'essai d'installation ne prouvait pas l'affichage Windows — CORRIGÉ
- **Cause** : il forçait le mode sans écran. **Correction** : affichage `windows` réel exigé, capture d'écran conservée.
