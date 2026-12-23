# Sprint 05 — Bilan backend et capture de Thierry

État du code dans la copie de travail au 8 décembre 2026. Ce bilan couvre les
onze tickets backend et capture du sprint.

## État par ticket

| Ticket | État | Fonctionnement vérifié |
| --- | --- | --- |
| #128 — Bot visible | Implémenté. Validation Meet restante. | `BARAZA_VEXA_BOT_NAME` contrôle le nom envoyé à Vexa et renvoyé par `GET /captures/bot`. Par défaut, le nom est « Baraza – note taker (transcribing) ». L’envoi de la notice à l’admission est testé avec une API Vexa simulée. |
| #63 — Utilisateurs et rôles | Vérifié | Rôles `admin`, `editor`, `reader`, fournisseur d’authentification, horodatages, mot de passe nullable et e-mail unique sans distinction de casse. La migration préserve les sessions existantes. |
| #67 — Accès aux réunions | Vérifié | Les administrateurs voient toutes les réunions. Les organisateurs, participants identifiés par e-mail et bénéficiaires d’un partage peuvent consulter les réunions auxquelles ils ont accès. Un éditeur peut modifier une réunion qu’il organise ou pour laquelle il reçoit un partage en écriture. Les lecteurs consultent uniquement. Les réunions invisibles sont absentes de l’historique et renvoient `404` sur les accès directs. |
| #59 — File et suivi des jobs | Vérifié | L’API utilise un pool ARQ partagé. La capture Vexa peut être finalisée par le worker et déclencher la génération sans consultation de son état par un client. L’identifiant du job est stable pour chaque tentative de génération d’un nouveau brouillon. L’état, les tentatives, les horodatages et la dernière erreur figurent sur `GET /meetings/{meeting_id}/job`. Un job de test a été exécuté via Redis. |
| #60 — Reprise après interruption | Vérifié | Les erreurs transitoires de génération sont réessayées avec un délai croissant. Le worker recherche les traitements interrompus au démarrage puis chaque minute. Après épuisement des tentatives, la réunion affiche une erreur compréhensible. Une régénération échouée conserve le brouillon précédent. Le test tue le processus du worker pendant la génération et confirme la création d’un seul brouillon après reprise. |
| #55 — Journaux structurés | Vérifié | Sortie JSON en production et console en développement. L’identifiant de requête est lié au contexte des logs et renvoyé dans `X-Request-ID`. Un test de génération vérifie que le texte de transcription est masqué. |
| #56 — Erreurs API | Vérifié | Les erreurs de validation, d’accès, de ressource absente, de conflit et les erreurs internes utilisent les réponses RFC 9457 en `application/problem+json`. Le test en production vérifie l’absence de détails internes dans la réponse. |
| #57 — Disponibilité | Vérifié | Compose utilise `GET /ready`. Le contrôle vérifie Postgres et Redis, avec une vérification facultative de la passerelle LLM. Le test confirme un `503` quand Postgres est inaccessible. |
| #58 — Configuration de production | Vérifié | L’API et le worker refusent de démarrer avec les secrets requis absents, trop courts ou connus comme valeurs par défaut. Les journaux de démarrage indiquent des noms de réglages sans exposer leurs valeurs. |
| #72 — Réinitialisation par e-mail | API vérifiée. Page frontend à raccorder. | `POST /auth/password-reset` répond de la même façon pour les adresses connues et inconnues. Le jeton est stocké sous forme de hash, expire après 30 minutes et s’utilise une fois sur `POST /auth/password-reset/confirm`. Le changement de mot de passe révoque toutes les sessions du compte. |
| #61 — Traitements parallèles | Vérifié | `BARAZA_WORKER_CONCURRENCY` limite les jobs par worker et `BARAZA_LLM_CONCURRENCY` plafonne les appels au modèle entre workers partageant Redis. Le test d’intégration vérifie que trois réunions aboutissent. |

Pour les anciennes réunions sans organisateur identifiable, aucune attribution
rétroactive n’est prévue. Elles restent accessibles aux administrateurs, avec
possibilité de donner un accès explicite.

## Validation effectuée

Le 8 décembre 2026, la suite backend a obtenu **354 tests réussis** sous Python
3.12 dans Docker, avec Postgres 17 et Redis 7. Les contrôles Ruff, mypy et
`docker compose config` ont aussi réussi. SQLite signale que son introspection
ne sait pas comparer l’index d’expression sur `lower(email)`. Un test vérifie
directement que les doublons de casse sont refusés.

## Validations restantes

- **#128** · Admettre le bot dans une réunion Google Meet de test et vérifier le
  nom configuré dans la liste des participants. La version Vexa Lite épinglée ne
  prend pas en charge l’envoi dans le chat. L’option
  `BARAZA_VEXA_CHAT_NOTICE_ENABLED` reste désactivée par défaut. Sur une version
  Vexa compatible, confirmer également que la notice apparaît effectivement.
  [Checklist Meet](e2e-real-meet-checklist.md) · [Configuration Vexa](vexa-backend.md)
- **#72** · Raccorder la page frontend `/reset-password` au lien de l’e-mail et
  à l’API de confirmation pour tester le parcours utilisateur complet.
  [Contrat d’authentification](authentication.md#password-reset-by-email)

## Repères de déploiement

- Les migrations du sprint sont `0005_user_roles`, `0006_meeting_access` et
  `0007_password_resets`. Dans Compose, le service `migrate` applique les
  migrations avant le démarrage de l’API et du worker.
- Les comptes existants deviennent `reader`. Affecter les rôles nécessaires
  avec `python -m baraza.cli set-role --email personne@example.org --role editor`
  ou le rôle `admin` pour les comptes qui doivent administrer les réunions.
- [Guide d’exploitation du backend](../backend/README.md) pour les contrôles
  de disponibilité, la reprise des jobs et le dimensionnement des workers.
