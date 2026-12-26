# Transcription CPU native et récupération d’une capture Vexa

Une optimisation supplémentaire adapte désormais `chunk_length` à la durée de
l’extrait, arrondie à la seconde supérieure et limitée à 30 secondes. Cela évite
d’encoder systématiquement 30 secondes pour une courte prise de parole.

Après déploiement local, une simulation du 16 décembre a envoyé 24 répétitions
d’un extrait français synthétique de 5,57 secondes selon un calendrier fixe,
soit 133,68 secondes d’audio. Les horodatages par mot étaient demandés. Les
24 phrases attendues ont été reconnues et leurs segments relus via l’API Baraza.
Le traitement moyen, ingestion comprise, était de 2,31 secondes. Le maximum
était de 6,53 secondes. L’attente cumulée maximale était de 0,97 seconde et
revenait à moins de 0,001 seconde au dernier envoi. Ces mesures démontrent
une capacité suffisante sur ce signal synthétique répété. Une conversation
variée, plusieurs voix simultanées et le navigateur Google Meet ajoutent des
contraintes qui restent à mesurer en capture réelle.

Le 16 décembre 2026, le service local a été réglé sur le modèle Tiny multilingue
déjà installé, avec deux threads CPU et OpenMP. Base reste disponible pour les
récupérations hors direct. Sur deux répétitions du même extrait synthétique français
de 5,6 secondes, les délais transcription puis ingestion ont été de 7,44 et
6,14 secondes, contre 49,1 et 28,2 secondes lors du test précédent. L’ingestion
seule prend 0,12 à 0,13 seconde. Les deux segments sont relus avec succès via
l’API. La phrase attendue est reconnue dans les deux cas.

Ce réglage améliore la latence mais reste légèrement plus lent que la durée de
l’audio sur cette machine. Un flux de parole continu peut encore accumuler du
retard. La précision de Tiny sur une réunion réelle et l’affichage navigateur
pendant cette capture restent à vérifier.

`backend/scripts/whisper_local.py` fournit les deux endpoints nécessaires au bot local :
`GET /health` et `POST /v1/audio/transcriptions`. Il utilise l’environnement Python
contenant `faster-whisper`, séparé de celui de l’API Baraza. Docker n’est pas nécessaire.

## Exécution du moteur

Dans l’environnement Linux local disposant déjà des poids du modèle :

```bash
export WHISPER__MODEL=/opt/baraza-native/asr-models/base
export WHISPER__CPU_THREADS=1
export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export DEFAULT_LANGUAGE=fr

# BARAZA_ROOT désigne le chemin Linux du dépôt, par exemple sous /mnt/c/.
/opt/baraza-native/venvs/whisper/bin/python -m uvicorn \
  --factory --app-dir "$BARAZA_ROOT/backend/scripts" \
  whisper_local:create_app --host 127.0.0.1 --port 28000
```

Le modèle est chargé depuis le disque et exécuté sur une seconde de silence avant
de rendre le service disponible. Le service n’effectue aucun téléchargement implicite.
`whisper-1` est un alias du modèle installé ; un nom de modèle différent est refusé.

Une seule inférence s’exécute à la fois, y compris la consommation du générateur de
segments. Elle tourne dans un thread dédié : le contrôle de santé reste réactif.
Une deuxième requête peut attendre jusqu’à cinq secondes. Au-delà, le service renvoie
HTTP 429 et `Retry-After: 2`, plutôt que de laisser s’accumuler des travaux CPU après
l’expiration du client. Le décodage utilise `beam_size=1` et désactive le conditionnement
par le texte précédent. Les uploads sont limités à 10 Mio et les fichiers à 30 secondes.

Le contrat multipart du client Vexa est conservé, notamment `verbose_json`, les scores
de confiance et les deux graphies de `timestamp_granularities` avec ou sans `[]`.
Les paroles et les prompts ne sont pas journalisés par ce service.

Le client Vexa doit disposer d’un délai compatible avec le CPU utilisé. Sur
l’installation native de test, la fabrique `createTranscribe` a été recompilée
avec `requestTimeoutMs: 90000` et `maxRetries: 1` : un passage réel a demandé
50 secondes. Le délai amont de 30 secondes provoquait des reprises de calculs
déjà lancés. Ce réglage appartient à l’installation Vexa ; une mise à jour de
celle-ci doit le vérifier à nouveau. La protection de capacité reste nécessaire,
même lorsque le délai client est augmenté.

## Relecture d’un enregistrement conservé

Depuis le dépôt, dans l’environnement Baraza contenant `httpx` :

```powershell
backend/.venv/Scripts/python.exe backend/scripts/recover_vexa_audio.py `
  <capture.captured-signal.jsonl> `
  --output <transcript-prive.json> --language fr --window-seconds 20
```

Le script accepte le format de capture PCM Float32 16 kHz de Vexa. Il sépare les
canaux, traite les fenêtres successivement et ne crée aucune capture Meet. Il
contrôle la taille et la validité des échantillons avant d’appeler le moteur.

Les horodatages d’arrivée des callbacks peuvent se chevaucher. Une trame tardive est
alors ajoutée après la précédente, sans écraser ses échantillons. Les intervalles
positifs restent représentés par du silence. Ces réparations rendent les horaires
approximatifs ; leur nombre figure dans le fichier `.progress.json` associé.
Les noms de locuteurs ne sont conservés que si toutes les trames concernées portent
le même nom. Une rotation ambiguë est étiquetée « Locuteur non identifié ».

Les segments de faible confiance, les boucles répétitives, les fragments isolés très
courts et les horodatages hors de l’audio soumis sont rejetés. Un résultat rejeté ne
bloque pas le traitement des fenêtres suivantes. Chaque réponse valide provoque une
sauvegarde atomique du transcript et de la progression. Aucun texte n’est imprimé
sur la sortie standard.

Le résultat porte `source_adapter=vexa-native-offline-partial`. Le script ne l’importe
pas et ne déclenche pas de génération LLM. Avant toute utilisation dans Baraza, vérifier
la progression complète, relire le contenu et conserver un titre explicitement partiel.
Les fichiers de capture et de transcription restent privés et ne doivent pas être
ajoutés au dépôt. L’original doit rester disponible pour comparaison.

Une relecture de fichier réussie ne valide pas à elle seule la capture d’un prochain
Meet en direct : le flux de callbacks et la charge du bot doivent encore être vérifiés.

## Vérifications ciblées

```powershell
cd backend
.venv/Scripts/python.exe -m pytest tests/test_whisper_local.py tests/test_recover_vexa_audio.py -q
```

Les tests couvrent notamment la saturation, la santé pendant une inférence bloquée,
la libération de capacité après une erreur, le contrat Vexa, les limites de durée,
la séparation des canaux, la conservation des échantillons malgré les chevauchements,
les horaires reconstruits et le rejet de résultats hallucinés.
