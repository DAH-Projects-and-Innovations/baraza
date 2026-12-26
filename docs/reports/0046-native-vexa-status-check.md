# Vérification de la pile Vexa native — 26 décembre 2026

## Vérifié

- Redis natif et les services Vexa démarrent dans la distribution WSL `BarazaLocal`, sans Docker.
- La passerelle Vexa (port 20556) et le service Whisper local (port 28000) répondent HTTP 200.
  Whisper met plusieurs dizaines de secondes à répondre après le démarrage.
- La session Google dédiée au bot se sauvegarde et se restaure dans un navigateur neuf :
  la connexion est confirmée.

## Non vérifié

- Aucune réunion n'a été rejointe aujourd'hui. La dernière admission réelle constatée reste celle
  du 15 décembre (rapport 0043).
- La capture audio en direct reste à valider (rapports 0044 et 0045).

## À savoir

Les correctifs Vexa décrits dans les rapports 0041 à 0045 (parcours invité, mode connecté,
sauvegarde de session) ne sont appliqués qu'à l'installation native d'un poste. Ils ne sont pas
dans ce dépôt : `docker compose` ne les contient pas.
