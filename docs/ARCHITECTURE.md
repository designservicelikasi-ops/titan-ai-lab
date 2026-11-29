# Architecture réellement construite

```
desktop/titan_desktop  PySide6, 19 pages créées à la première visite
        │ appels directs (même processus : économie de RAM)
intelligence-python/titan/kernel.py   composition
  agents · brains · intelligence_router · openrouter · skill_factory · mission_engine · competition
  development · automation · research · browser · documents · files · business · memory · learning
  evolution · reports · monitor · voice · qa · sync · security · database
        │ JSON par lignes sur stdin/stdout
core-rust/titan-core   processus, annulation, arrêt d'urgence, bus, métriques, SHA-256
        │
Sandbox : interpréteur Python séparé (-I, environnement vide, crochet d'audit)

cloud/titan_cloud (facultatif)  FastAPI + PostgreSQL + worker persistant
```

## Décisions

| Décision | Raison |
|---|---|
| Interface et moteur dans le même processus | 8 Go de RAM. FastAPI sert l'API locale facultative et le cloud. |
| IPC sur stdin/stdout | Aucun port ouvert, mort du cœur détectée, aucun orphelin. |
| Messages de contrôle traités dans l'ordre | Une annulation ne peut pas doubler la tâche visée (ISSUE-001). |
| Une base SQLite par cerveau | Indépendance, sauvegarde et réparation séparées. |
| Autorité utilisateur = objet remis une fois à l'interface | Ni un agent ni un document ne peut accorder une permission. |
| Agents de l'arène évalués l'un après l'autre | Mémoire prévisible. |
| Correspondance de compétences lexicale et modèles d'exemples | Pas de modèle local lourd ; en cas de doute, refus plutôt que devinette. |
| Le dossier `database/` du cahier des charges est `intelligence-python/titan/database` | Un seul paquet importable. |

## Données

Windows : `%LOCALAPPDATA%\TITAN AI LAB`. macOS : `~/Library/Application Support/TITAN AI LAB`. Linux : `~/.local/share/TITAN AI LAB`. Remplaçable par `TITAN_HOME`.
