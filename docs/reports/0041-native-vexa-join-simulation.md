# Simulation locale de connexion Vexa — 15 décembre 2026

## Résultat

Trois scénarios réussis, 20 vérifications positives. Chromium et le module de connexion Vexa sont réels ; la page de réunion et les décisions de l’hôte sont simulées. Aucun accès à Google Meet, aucune capture audio et aucune transcription dans ce test. Docker n’est pas utilisé.

| Scénario | Résultat | Durée du parcours |
| --- | --- | --- |
| Écran invité retardé de 12,5 secondes, puis admission | Nom saisi, demande d’entrée et admission détectée | 48,5 s |
| Ancien écran avec saisie du nom, puis refus de l’hôte | Refus détecté ; aucune admission annoncée | 45,5 s |
| Page Google « You can't join this video call » avec bouton « Return to home screen » | Erreur d’accès terminale ; aucun événement de salle d’attente | Contrôle immédiat |

Chaque scénario vérifie le nom exact, le clic de demande d’entrée, le maintien de l’état non admis dans la salle d’attente, le passage par l’écran invité lorsqu’il existe, le verdict final, l’état de la page et les événements de connexion. Une fausse tuile de participant dans la salle d’attente ne doit pas être interprétée comme une admission.

Les deux premiers scénarios comportent chacun sept vérifications. Le troisième en comporte six : détection du refus, classement comme erreur d’accès plutôt que refus explicite de l’hôte, absence de salle d’attente malgré le bouton de retour, absence d’admission, absence d’événement d’attente et exception terminale attendue.

## Correctifs de l’installation Vexa native

- Prendre en charge « Continue as guest » avant la saisie du nom, en attendant soit cet écran, soit le formulaire déjà disponible.
- Vérifier la valeur réellement saisie dans le champ du nom et la corriger si la saisie clavier diffère du nom configuré.
- Reconnaître la page d’accès refusé Google avant de tester les indicateurs de salle d’attente. Le bouton générique de retour ne doit pas masquer ce refus.
- Compilation TypeScript réussie et validation des trois parcours dans Chromium après correction.

Les correctifs sont appliqués à l’installation locale `/opt/baraza-native/vexa/core/meetings/modules/join`. Ils ne constituent pas une mise à jour publiée de Vexa. Le script de reproduction local est `backend/.pytest_cache/patch_guest_lobby.py`.

## Preuves locales

- Rapport détaillé : `backend/.pytest_cache/native-join-simulation.json`.
- Admission : `backend/.pytest_cache/simulation-delayed_guest_admitted.png`.
- Refus : `backend/.pytest_cache/simulation-legacy_lobby_host_denies.png`.
- Erreur d’accès : `backend/.pytest_cache/simulation-google-access-error.png`.
- Scénario exécutable : `backend/.pytest_cache/simulate_native_join.mjs`.

Le cache contient les artefacts locaux de cette session et n’est pas destiné à être versionné.

## Limites et suite

Cette simulation valide le parcours navigateur de connexion et de détection d’admission. Elle ne valide pas les services de capture de bout en bout, l’accès à Google Meet réel, ses restrictions d’accès, le réseau externe, l’audio ou Whisper. La génération DeepSeek à partir d’une transcription fictive a été validée séparément.

La tentative réelle précédente a reçu une demande d’arrêt avant la simulation. Les contextes navigateur de la simulation sont fermés à la fin du test. Un test réel avec des participants informés et consentants reste nécessaire après ces correctifs.

## Diagnostic de la tentative réelle nº 9

Le journal annonçait une salle d’attente, mais sa capture horodatée du 15 décembre à 13:28:30 UTC montre la page « You can't join this video call ». L’état `awaiting_admission` était donc un faux positif. La tentative a reçu une demande d’arrêt HTTP 200 ; aucun nouvel envoi n’a été effectué pendant la correction. La capture réelle est conservée dans `backend/.pytest_cache/meet-9-waiting-room.png` ; le nom du fichier reflète l’ancien classement erroné.

La cause exacte du refus Google n’est pas déduite de ce seul écran. Vérifier les contrôles d’accès de l’organisateur avant toute nouvelle tentative : [Google indique](https://support.google.com/a/users/answer/11989526?hl=en) que désactiver les demandes de participation peut refuser automatiquement les utilisateurs anonymes et bots sans intervention de l’hôte. Cette option n’a pas été consultée ni modifiée automatiquement.

## Nouvel essai après modification de l’accès par l’organisateur

L’utilisateur a indiqué avoir activé l’option autorisant la participation. Après contrôle Vexa HTTP 200 et absence de bot actif, une seule nouvelle tentative nº 10 a été lancée sur le même Meet. Google a encore affiché « You can't join this video call », confirmé par la capture du 15 décembre à 13:49:09 UTC (`backend/.pytest_cache/meet-10-access-result.png`). Le nouveau contrôle a cette fois reconnu immédiatement `error_page` et terminé la tentative avant tout événement d’attente. Le réglage de l’organisateur n’a pas été inspecté directement ; le refus ne permet toujours pas d’en déduire une cause unique.
