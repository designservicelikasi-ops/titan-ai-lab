# Sécurité

## Contrôles implémentés

| Risque | Contrôle | Test |
|---|---|---|
| Agent qui s'accorde des droits | Autorité utilisateur requise, outils sans accès aux permissions | `test_only_the_user_authority_can_grant_or_decide` |
| Action sensible | Confirmation liée à l'action exacte, à usage unique | `test_financial_action_needs_single_use_approval` |
| Injection dans un document ou une page | Contenu encapsulé, conversation marquée, exécution soumise à confirmation | `test_document_injection_cannot_change_permissions_or_execute` |
| Code généré ou téléchargé | Inspection statique, puis processus isolé sans environnement hérité, crochet d'audit, limites | `test_sandbox_blocks` (13 tentatives) et `test_sandbox_resists_escape` (17 attaques), × 2 moteurs |
| Compétence modifiée sur le disque | Empreinte SHA-256 avant chaque exécution | `test_modified_files_disable_the_skill` |
| Accès hors dossiers choisis | Résolution réelle des chemins, liens compris, fichiers sensibles exclus | `test_pc_confinement` |
| Suppression | Corbeille réversible ; définitif = confirmation | `test_pc_permanent_delete_always_asks` |
| Archives et fichiers piégés | Bombes refusées, rien n'est extrait ni exécuté | `test_malicious_files_are_contained` |
| Accès au réseau interne (SSRF) | Adresses non publiques refusées, redirections revérifiées | `test_web_ssrf_protection` |
| Fuite de clé | Coffre chiffré, journaux et requêtes masqués | `test_secrets_never_reach_the_logs` |
| API locale | 127.0.0.1, jeton, contrôle de l'hôte, aucune route de confirmation | `test_local_api` |
| Emballement | Budgets, boucles détectées, arrêt d'urgence | `test_emergency_stop_and_reset` |

## Risques résiduels

- Le crochet d'audit Python n'arrête pas un exploit de l'interpréteur ou d'une bibliothèque native.
- Un script isolé peut lire la taille ou l'existence d'un fichier (pas son contenu).
- Hors Windows, la clé du coffre est un fichier lisible par votre compte : un logiciel malveillant exécuté sous votre compte peut la lire.
- Entre la résolution DNS vérifiée et la connexion, un changement d'adresse reste théoriquement possible (DNS rebinding).
- La détection d'injection repose sur des motifs : elle alerte, la vraie protection est l'absence de droits.
- Les demandes envoyées à OpenRouter quittent votre ordinateur (secrets connus masqués, le reste non).
- L'exécutable n'est pas signé : Windows SmartScreen peut avertir.
- Le premier lancement d'un modèle vocal télécharge un fichier en HTTPS sans empreinte publiée à vérifier.

## Signaler un problème

Ouvrir une issue privée (Security advisory) sur le dépôt, sans données personnelles ni clé.
