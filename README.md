# TITAN AI LAB

Espace de travail personnel d'intelligence artificielle multi-agents, **local d'abord** : chaque agent consulte son propre cerveau avant tout appel externe. Rust + Python + PySide6.

> **Version 0.9.0 — pré-version, non certifiée stable.** Le statut réel de chaque fonctionnalité, issu de tests exécutés, est dans [docs/reports/CERTIFICATION.md](docs/reports/CERTIFICATION.md).

## Objectifs

Confier des missions à des agents, observer leur raisonnement, réduire les appels API en réutilisant des compétences testées, et garder le contrôle sur chaque action sensible.

## Fonctionnalités

- **Agents** : TITAN ONE (stratégie), TITAN TWO (développement), TITAN THREE (analyse), et jusqu'à 15 au total.
- **Cerveaux** : un fichier par agent, quatre compartiments (connaissances, expériences, compétences, stratégies).
- **Routeur local** : 10 étapes tracées, modes INTERNAL, HYBRID, EXTERNAL.
- **OpenRouter** : modèles gratuits d'abord, modèles de secours, quotas, cache, justification de chaque appel.
- **Skill Factory** : une compétence n'est utilisable qu'après avoir réussi ses tests sur votre machine.
- **Missions** persistantes, arène, automatisations, développement testé (BUILD → TEST → FIX), Dream Mode.
- **Documents** (PDF, DOCX, XLSX, PPTX, texte, code, ZIP), recherche, navigateur, études sourcées, finances, rapports, voix (expérimental).
- **Cloud facultatif** : synchronisation et worker sur votre serveur.

## Architecture

`core-rust/` (processus, bus, métriques) ↔ JSON sur stdin/stdout ↔ `intelligence-python/titan/` (agents, cerveaux, routeur, missions) ↔ `desktop/` (PySide6) ; `cloud/` facultatif. Détails : [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Prérequis

Utilisation : Windows 10/11, Linux ou macOS, 8 Go de RAM. Développement : Python 3.12, Rust stable.

## Installation

Voir [docs/INSTALL.md](docs/INSTALL.md). Depuis les sources :

```bash
cargo build --release --manifest-path core-rust/Cargo.toml
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[desktop,browser,voice,dev]"
python -m titan_desktop
```

## Configuration OpenRouter

Créez une clé sur openrouter.ai, puis **Settings → OpenRouter → Enregistrer la clé → Vérifier la connexion**. La clé est chiffrée localement. Sans clé, les tâches connues fonctionnent ; les autres attendent (`WAITING_API`).

## Utilisation

[Guide utilisateur](docs/USER_GUIDE.md). Exemple sans API, dans Command Center : `Calcule la moyenne de la liste [4, 8, 15]`.

## Sécurité

Sept permissions, confirmations à usage unique, bac à sable, contenu externe jamais obéi, arrêt d'urgence (Ctrl+Maj+X). Aucune application n'est parfaitement sûre : [docs/SECURITY.md](docs/SECURITY.md) décrit les contrôles et les risques résiduels.

## Tests

```bash
pytest --junitxml=test-output/junit.xml
cargo test --manifest-path core-rust/Cargo.toml
python scripts/certify.py
```

Tests externes conditionnels : `TITAN_TEST_NETWORK=1`, `TITAN_TEST_OPENROUTER_KEY`, `TITAN_TEST_DATABASE_URL`.

## Dépannage

| Symptôme | Solution |
|---|---|
| « déjà ouvert » | Fermer l'autre fenêtre TITAN. |
| Mission `WAITING_API` | Configurer la clé, ou attendre le retour du service : la reprise est automatique. |
| Compétence `DISABLED` | Skill Factory → Tester : le motif est affiché. |
| Base endommagée | Elle est mise de côté et la dernière sauvegarde saine est restaurée au démarrage. |
| Navigateur indisponible | Installer Edge ou Chrome, ou `playwright install chromium-headless-shell`. |

## Limitations

- Le routeur compare des mots, sans modèle local : une formulation très différente passe par OpenRouter.
- Le bac à sable est une défense en profondeur, pas une frontière contre un exploit natif.
- Les modèles gratuits ont des quotas et une qualité variables.
- La recherche web utilise Wikipédia ou vos adresses, pas un moteur généraliste.
- Le moteur de développement produit du Python en bibliothèque standard.
- Pas de reconnaissance de caractères sur les PDF scannés.

## Roadmap

Validation de l'installateur sur Windows, test OpenRouter réel, signature de l'exécutable, reconnaissance de caractères, autres langages pour le moteur de développement.

## Licence

MIT, voir [LICENSE](LICENSE).
