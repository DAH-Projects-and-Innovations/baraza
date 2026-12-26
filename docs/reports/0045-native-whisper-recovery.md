# Correction de la transcription native — 15 décembre 2026

Ce rapport complète le constat d’échec de la capture 12 dans le rapport 0044.
Les participants étaient informés et consentants. L’organisateur confirme une réunion
en français et un extrait audible mais haché ou déformé.

## Causes constatées

Le journal dédié `.stt.jsonl` contient **185 appels, tous en échec `timeout`**. La
latence médiane est de 138 677 ms, maximum 154 700 ms. La durée audio médiane n’est
que de 0,768 seconde et 96 requêtes portent sur moins d’une seconde. Aucun texte
n’est revenu au pipeline. Le processus serveur avait 49 threads.

Les 845 trames audio sont uniques et leur PCM est valide, fini et conforme à la
fréquence de 16 kHz déclarée. Les horodatages de 417 transitions de trames d’un même
canal se chevauchent, pour 72,723 secondes cumulées d’intersection. Ce cumul ne mesure
pas la quantité de son définitivement perdue : les trames restent présentes dans le
fichier. En revanche, la première tentative de reconstruction pouvait écraser des
échantillons en plaçant chaque trame directement à son horodatage d’arrivée.

## Correction appliquée et vérifications

- Nouveau service natif `whisper_local.py` : inférence CPU unique, attente bornée,
  santé réactive, refus explicite de surcharge et consommation du générateur dans
  un thread dédié. Le service est installé sur le port local 28000.
- Passage au modèle Base multilingue local, révision
  `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66`, poids de 145 217 532 octets vérifiés
  contre leur SHA-256 publié par le dépôt du modèle. CPU et OpenMP limités à un thread,
  français par défaut. Les anciens réglages sont sauvegardés dans le répertoire privé.
- Nouveau script `recover_vexa_audio.py` : fenêtres par canal de 20 secondes, appels
  successifs, conservation de chaque échantillon, sauvegardes intermédiaires,
  filtrage des hallucinations et attribution prudente des locuteurs.
- Sur l’extrait réel de 13 secondes : réponse HTTP 200 en 12,39 secondes. Son texte
  de faible confiance a été rejeté ; un HTTP 200 seul ne prouve pas la qualité du texte.
- Le client natif Vexa est compilé avec un délai de 90 secondes et un seul retry,
  car un passage réel a demandé 50 secondes de décodage. Sa fabrique `createTranscribe`
  a ensuite transcrit une fenêtre réelle : **3 segments, 166 caractères, français,
  22,518 secondes**, via le client et le filtre de confiance réels de Vexa.
- **16 tests ciblés passent** et Ruff ne relève aucune erreur sur les fichiers ajoutés.

La réparation de la capture 12 concerne 473 placements de trames dans les fenêtres
de récupération. Ce nombre comprend les décalages propagés après un chevauchement ;
il ne doit pas être confondu avec les 417 transitions initialement en intersection.

## Résultat de la relecture complète

Les **42 fenêtres ont répondu HTTP 200**, sans expiration. **23 segments distincts,
874 caractères**, ont été retenus ; 79 segments de faible qualité, répétitifs ou
hors limites ont été rejetés. Le contrôle final n’a retrouvé ni phrase figurant
dans les filtres d’hallucination de Vexa, ni segment situé uniquement dans un vide
de capture. Ce contrôle ne remplace pas une relecture humaine de l’audio déformé.

Les 23 segments sont enregistrés dans PostgreSQL local pour la réunion 12 et dans
son magasin de segments, sous le titre **[Capture partielle] Réunion Google Meet —
15 décembre 2026**. Aucune transcription simulée n’a été utilisée.

La génération du compte rendu a été refusée par le contrôle automatique d’autorisation :
elle aurait envoyé ce transcript réel au fournisseur LLM externe DeepSeek sans
autorisation explicite pour cette transmission. L’import local, explicitement permis,
a été réalisé séparément, sans passer par l’endpoint qui enfile automatiquement une
génération. Aucune tâche de génération n’a été enfilée et aucun appel externe n’a été
effectué par l’import. La réunion reste en état d’action requise avec un message clair ;
le transcript peut être consulté dans l’interface en attendant cette autorisation.

Les paroles, noms, clés et données de session Google ne sont pas inclus ici.

## Limites

L’audio initial est partiel et l’organisateur confirme une déformation à l’écoute
de l’extrait de diagnostic. Les horaires réparés sont approximatifs. Un brouillon
produit à partir de cette récupération ne peut pas être présenté comme le compte
rendu complet de la réunion. Le test d’un nouveau Google Meet reste à effectuer ;
aucun bot n’est relancé dans le cadre de cette relecture.
