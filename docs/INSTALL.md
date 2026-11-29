# Installation

## Windows
1. Télécharger `TITAN-AI-LAB-Setup.exe` et comparer son empreinte : `Get-FileHash TITAN-AI-LAB-Setup.exe`.
2. Lancer l'installateur (aucun droit administrateur requis). L'exécutable n'étant pas signé, SmartScreen peut demander « Informations complémentaires → Exécuter quand même ».
3. Mise à jour ou réparation : relancer l'installateur. Désinstallation : Paramètres Windows → Applications. Vos données sont conservées dans `%LOCALAPPDATA%\TITAN AI LAB`.

## Linux
`tar xzf TITAN-AI-LAB-Linux-x86_64.tar.gz && ./TITAN-AI-LAB/TITAN-AI-LAB`

## Depuis les sources
Voir README.

## Vérifier une installation
`TITAN-AI-LAB --smoke rapport.json` ouvre les 19 pages, exécute un agent local, lance le diagnostic et écrit le résultat.

## Serveur cloud (facultatif)
Dans `cloud/`, créer `.env` avec `TITAN_CLOUD_TOKEN` (24 caractères minimum) et `POSTGRES_PASSWORD`, lancer `docker compose up -d`, placer un proxy HTTPS devant le port 8080, puis renseigner l'adresse et le jeton dans Cloud Center.

## Construire les exécutables
`pyinstaller installer/titan.spec --noconfirm`, puis sous Windows `iscc installer\titan.iss`. Le workflow « Build installers » fait tout cela sur des machines vierges et teste l'installation.
