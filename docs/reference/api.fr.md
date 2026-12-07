# Référence de l'API

Généré depuis le code. Spécification OpenAPI complète et interactive : `/docs` sur ton serveur.

Authentification : `Authorization: Bearer <jeton admin>`, clé API `gsk.…` (invocation), jeton d'agent (routes `/v1/agent/…`, réservées au runtime), ou session du tableau de bord.

| Méthode | Chemin | Accès | Rôle |
|---|---|---|---|
| POST | `/v1/apply` | admin | Applique des manifestes YAML (`?dryRun=true` : validation seule). |
| POST | `/v1/agents/{name}/runs` | admin | Lance un run manuel. |
| POST | `/v1/agents/pause-all` | admin | Arrêt d'urgence : tous les agents en pause. Le réconciliateur supprime aussitôt leurs conteneurs et clôt les runs en cours ; les runs en attente sont annulés. |
| POST | `/v1/agents/resume-all` | admin | Relance tous les agents en pause. |
| POST | `/v1/agents/{name}/pause` | admin | Met un agent en pause (conteneur arrêté aussitôt). |
| POST | `/v1/agents/{name}/resume` | admin | Relance un agent ; `?from=N&run=R` reprend un run depuis un checkpoint. |
| GET | `/v1/tool-calls` | admin | Appels d'outils vus par la passerelle MCP. |
| GET | `/v1/runs` | admin | Liste des runs (`?agent=`). |
| GET | `/v1/runs/{run_id}` | admin | Détail d'un run. |
| GET | `/v1/runs/{run_id}/events` | admin | Fil des actions d'un run (`?after=` pour la suite). |
| POST | `/v1/runs/{run_id}/cancel` | admin | Annule un run en file. |
| POST | `/v1/agent/runs/next` | agent | Attente longue (`wait` secondes) : un run créé pendant l'attente (message de chat, run manuel) est pris aussitôt, sans attendre le prochain tour d'interrogation. |
| POST | `/v1/agent/runs/{run_id}/checkpoint` | agent | Le worker enregistre un checkpoint. |
| GET | `/v1/runs/{run_id}/checkpoints` | admin | Checkpoints d'un run. |
| POST | `/v1/agent/runs/{run_id}/events` | agent | Le worker envoie des événements. |
| POST | `/v1/agent/runs/{run_id}/finish` | agent | Le worker clôt le run (résultat, consommation). |
| GET | `/v1/audit/verify` | admin | Vérifie la chaîne d'empreintes de l'audit. |
| GET | `/v1/audit` | admin | Journal d'audit (`?agent=&kind=&since=&run=&format=csv\|json`). |
| POST | `/v1/secrets/{name}/value` | admin | Crée ou renouvelle la valeur chiffrée d'un secret. |
| POST | `/v1/agent/mcp-token` | agent | Jeton MCP court de l'agent (ancienne route, voir /v1/agent/tokens). |
| POST | `/v1/agent/tokens` | agent | Jetons courts de l'agent : passerelle MCP et passerelle modèles. |
| GET | `/v1/tools/{name}/catalog` | admin | Actions exposées par un serveur MCP, et qui y a accès. |
| GET | `/v1/agent/approval-tools` | agent | Définitions des actions soumises à approbation : agentgateway les masque à l'agent (il ne peut pas les appeler), le runtime doit pourtant les proposer au modèle. |
| POST | `/v1/agent/runs/{run_id}/approvals` | agent | Le runtime demande une approbation (arguments exacts). |
| GET | `/v1/agent/approvals/{approval_id}` | agent | Le runtime suit une demande d'approbation. |
| GET | `/v1/approvals` | admin | Demandes d'approbation (`?status=pending\|all`). |
| POST | `/v1/approvals/{approval_id}/approve` | admin | Approuve : Garnison exécute l'appel validé. |
| POST | `/v1/approvals/{approval_id}/deny` | admin | Refuse (le motif est transmis à l'agent). |
| POST | `/v1/agents/{name}/invoke` | admin ou clé API | Invoque un agent (`mode: sync\|async`, `webhook`). |
| GET | `/v1/invocations/{run_id}` | admin ou clé API | Suit une invocation (un client ne voit que les siennes). |
| POST | `/v1/chat/completions` | admin ou clé API | Compatible OpenAI : `model: "agent/<nom>"`. Non streamé ; la réponse est la sortie du run de l'agent. |
| POST | `/v1/api-clients` | admin | Crée ou renouvelle la clé d'un client API (affichée une fois). |
| GET | `/v1/api-clients` | admin | Clients API, limites et usage du jour. |
| DELETE | `/v1/api-clients/{name}` | admin | Révoque un client API. |
| POST | `/v1/session` | public | Ouvre une session du tableau de bord (jeton admin → cookie). |
| GET | `/v1/session` | public | Session ouverte ? |
| DELETE | `/v1/session` | public | Ferme la session. |
| GET | `/v1/access-map` | admin | Qui peut appeler quoi : agents × outils, avec les actions accordées, refusées et soumises à approbation. |
| GET | `/v1/events` | admin | Server-Sent Events : chaque nouvel événement d'audit, en direct (flux du tableau de bord). `after` reprend après un id ; par défaut, seulement les nouveaux. |
| GET | `/v1/overview` | admin | Indicateurs de la vue d'ensemble du tableau de bord. |
| GET | `/v1/agents/{name}/revisions` | admin | Historique des révisions d'un agent (la plus récente d'abord), champs modifiés. |
| GET | `/v1/agents/{name}/revisions/{revision}` | admin | Manifeste complet d'une révision. |
| POST | `/v1/agents/{name}/rollback` | admin | Revient au contenu d'une révision : crée une NOUVELLE révision identique à celle-ci. |
| POST | `/v1/agents/{name}/sessions` | admin | Ouvre une conversation avec un agent. |
| GET | `/v1/agents/{name}/sessions` | admin | Conversations d'un agent, la plus récente d'abord. |
| GET | `/v1/sessions/{sid}` | admin | Une conversation : ses tours (message, statut, coût) et leurs événements. |
| POST | `/v1/sessions/{sid}/messages` | admin | Envoie un message : un run de chat de l'agent, sous ses règles habituelles. |
| GET | `/v1/sessions/{sid}/stream` | admin | SSE : les événements de la conversation, en direct (après l'événement `after`). |
| DELETE | `/v1/sessions/{sid}` | admin | Supprime une conversation (les runs et l'audit restent). |
| GET | `/v1/sessions/{sid}/replay` | admin | Chronologie d'une conversation, étape par étape (checkpoint de chaque étape). |
| GET | `/v1/runs/{run_id}/replay` | admin | Chronologie d'un run, étape par étape. |
| POST | `/v1/replays` | admin | Crée un lien de partage (lecture seule, expurgé) ; le jeton n'est affiché qu'ici. |
| GET | `/v1/replays` | admin | Liens de partage : cible, expiration, vues (jamais le jeton). |
| DELETE | `/v1/replays/{link_id}` | admin | Révoque un lien de partage : il cesse aussitôt de fonctionner. |
| GET | `/v1/public/replays/{token}` | admin | Replay partagé, SANS authentification : lecture seule et expurgé. |
| PUT | `/v1/agents/{name}/model` | admin | Remplace le modèle d'un agent sans le redéployer (`model: null` revient au manifeste). |
| PUT | `/v1/sessions/{sid}/model` | admin | Modèle d'une conversation, effectif au tour suivant (`model: null` : celui de l'agent). |
| POST | `/v1/agents/{name}/bench` | admin | Lance la même tâche sur plusieurs modèles (un run chacun, dans l'ordre donné). |
| GET | `/v1/benches` | admin | Bancs d'essai, le plus récent d'abord (avec leurs résultats). |
| GET | `/v1/benches/{bench_id}` | admin | Résultats d'un banc d'essai : par modèle, réussite, coût, latence, tokens, outils ; verdict. |
| GET | `/v1/schedule/preview` | admin | Traduit une expression cron et donne ses 5 prochaines échéances (sans rien modifier). |
| GET | `/v1/agents/{name}/schedule` | admin | Planification d'un agent : expression, traduction, prochaines échéances, historique. |
| PUT | `/v1/agents/{name}/schedule` | admin | Planifie un agent (`schedule` : expression cron) ou retire la planification (null). |
| GET | `/v1/public/status` | admin | Statut public, SANS authentification : agents publiés, état, disponibilité 30 j. |
| PUT | `/v1/agents/{name}/public-status` | admin | Publie (ou retire) un agent sur la page de statut : `enabled`, `name`, `description`. |
| GET | `/v1/templates` | admin | Catalogue des templates : fiche, README, ressources, état (installé, secrets manquants). |
| GET | `/v1/templates/{name}` | admin | Un template : fiche, README, manifestes (réglages par défaut), état. |
| POST | `/v1/templates/{name}/install` | admin | Installe un template : réglages (`params`), apply habituel (`dryRun`) ; `force` remplace des ressources existantes créées hors de ce template (refusé sinon, 409). |
| GET | `/v1/{plural}` | admin | Liste des ressources (`agents`, `tools`, `secrets`, `policies`). |
| GET | `/v1/{plural}/{name}` | admin | Détail d'une ressource (droits effectifs pour un agent). |
| DELETE | `/v1/{plural}/{name}` | admin | Supprime une ressource. |
