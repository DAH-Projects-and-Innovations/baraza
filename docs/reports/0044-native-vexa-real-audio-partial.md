# Capture réelle du 15 décembre 2026 : audio partiel, transcription automatique en échec

La capture Vexa 12 a rejoint le Google Meet de test en mode authentifié. Les participants étaient informés et consentants, selon la confirmation de l’organisateur. Celui-ci a confirmé que plusieurs personnes parlaient.

## Preuves techniques

- Admission constatée dans le journal du bot à 21:18:10 UTC.
- État final de Vexa : `completed` (lecture HTTP 200).
- Transcription Vexa finale : **0 segment, 0 caractère** (lecture HTTP 200).
- Enregistrement technique conservé : 845 trames, 3 461 120 échantillons Float32, 18 578 670 octets de JSONL.
- Les 845 trames ont un RMS non nul ; RMS moyen 0,0741, maximum 0,3547.
- Deux canaux audio : 589 et 256 trames ; 666 trames portent une indication de locuteur.
- 180 intervalles supérieurs à une seconde entre trames d’un même canal. La capture est discontinue : environ 216 secondes d’échantillons réparties sur 548 secondes, sans preuve que toute la réunion ait été capturée.
- Le client demande l’API HTTP de transcription. Les journaux du moteur montrent notamment des requêtes de seulement 0,256 à 1,536 seconde. Ces observations ne suffisent pas à attribuer la panne à une cause unique.
- L’API Baraza `/captures/12` renvoie HTTP 502 après la fin, au lieu de fournir une transcription finale exploitable. `GET /meetings/12` n’est pas une route du backend et son HTTP 404 ne prouve pas l’absence de la réunion.

## Conséquence

Le test de bout en bout n’est pas validé. Aucun compte rendu complet ne doit être annoncé à partir de cette capture. Une récupération locale de l’audio réel est tentée séparément, avec horodatages préservés et filtrage des segments de faible confiance. Elle doit être explicitement présentée comme partielle si elle aboutit.

## Clôture du test

Une tentative séparée de transcription locale du fichier réel, avec le modèle Tiny installé et quatre threads CPU, n’a produit aucun segment après plus de dix minutes. Le seul processus de récupération a été arrêté après vérification de son identité ; le fichier audio original est conservé. Aucun transcript de récupération n’a été importé et aucun appel de génération de compte rendu n’a été lancé.

La réunion Baraza est explicitement passée en échec de transcription, avec un message indiquant que l’audio partiel est conservé et qu’aucun compte rendu n’a été généré. Le précédent enregistrement est sauvegardé dans le cache local privé avant modification, avec contrôle de concurrence.

Les fichiers audio, paroles, noms des participants, cookies et secrets ne sont pas inclus dans ce rapport. Les diagnostics et la récupération utilisent les services natifs, sans Docker.
