# Connexion authentifiée Vexa : préparation — 15 décembre 2026

La préparation décrite ci-dessous a ensuite été menée à terme pour la session et l’admission réelle : voir [le résultat vérifié](0043-native-vexa-google-session-validated.md). Les étapes restantes de cette note décrivent l’état avant cette validation.

## Diagnostic et limites

L’utilisateur a réussi à demander l’entrée du même Meet depuis une fenêtre privée et à accepter cet invité ordinaire. L’accès invité de la réunion fonctionne donc dans ce navigateur. Cela ne prouve pas la cause précise du refus rencontré par Chromium/Vexa ; la page générique Google ne permet pas de distinguer à elle seule une différence de session, de navigateur ou de traitement d’accès côté Google.

Le mode Google connecté constitue le prochain essai pris en charge par Vexa, pas une correction dont la réussite serait déjà démontrée.

## État vérifié de l’installation locale

- `BOT_AUTHENTICATED` désactivé.
- Stockage des sessions non configuré : le groupe `BOT_USERDATA_S3_PATH`, `BOT_S3_ENDPOINT`, `BOT_S3_BUCKET` est incomplet.
- Affichage interactif WSLg disponible (`/tmp/.X11-unix/X0`).
- La version installée possède `provisionLogin`, `validateLoggedIn`, les profils Chromium persistants et le mode authentifié du service de lancement.
- Dans cette version, le service de lancement exige le stockage de session avant d’accepter le mode authentifié. Activer uniquement le drapeau ne suffit pas.

## Préparation effectuée

Un lanceur local dédié est préparé dans `backend/.pytest_cache/native_google_login.mjs`. Il utilise les fonctions installées de Vexa, un nouveau profil `/opt/baraza-native/auth/google-bot-profile` à permissions restreintes, et un état de connexion ne contenant aucune clé ni cookie. Il n’ouvre aucun Meet, ne réutilise aucun profil personnel existant et n’affiche pas les informations de connexion. Il ne publie pas de port de débogage navigateur.

Le lanceur attend une connexion Google humaine dans une fenêtre WSLg, puis utilise la validation de session fournie par Vexa. Il n’a pas encore été exécuté avec un compte Google : seule sa syntaxe a été vérifiée. Aucun mot de passe ni session Google n’a été collecté par cette préparation.

## Étapes restantes

1. Disposer d’un compte Google dédié choisi par l’utilisateur.
2. Faire effectuer la connexion et les validations Google à l’utilisateur dans ce navigateur dédié.
3. Configurer le stockage local compatible avec le mécanisme de restauration de Vexa et vérifier la persistance de la session. Ne pas activer le mode authentifié avant cette vérification.
4. Activer le mode connecté et vérifier que le bot refuse proprement une session absente ou expirée.
5. Relancer une seule capture, avec participants informés et consentants, puis vérifier admission, segments réels et génération du compte rendu.

Ni Docker ni un déploiement public de Baraza ne sont nécessaires pour ces essais. Le mode connecté ne dispense pas du respect des règles d’accès et des validations demandées par Google.
