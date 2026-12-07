# Référence de la CLI

Généré depuis le code. `gsn` est l'alias court de `garnison`.

## gsn apikey

Clés API des clients qui invoquent des agents (n8n, scripts…).

## gsn apikey create

Crée la clé d'un client API (affichée une seule fois).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du client, ex. n8n. |  |
| `--agents` | Agents autorisés, séparés par des virgules (défaut : tous). |  |
| `--webhook-allow` | Préfixe d'URL de webhook autorisé (répétable). |  |
| `--rate` | Débit maximal, ex. 10/m. | `10/m` |
| `--quota` | Invocations par jour, ex. 200/d. | `200/d` |
| `--save` | Écrire la clé dans ce fichier (600) au lieu de l'afficher. |  |

## gsn apikey list

Clients API : agents autorisés, limites, usage du jour (jamais la clé).

## gsn apikey revoke

Révoque la clé d'un client : ses appels sont refusés immédiatement.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du client. |  |

## gsn apikey rotate

Remplace la clé (et le secret de webhook) d'un client ; l'ancienne cesse aussitôt.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du client. |  |
| `--agents` | Agents autorisés, séparés par des virgules (défaut : tous). |  |
| `--webhook-allow` | Préfixe d'URL de webhook autorisé (répétable). |  |
| `--rate` | Débit maximal, ex. 10/m. | `10/m` |
| `--quota` | Invocations par jour, ex. 200/d. | `200/d` |
| `--save` | Écrire la clé dans ce fichier (600) au lieu de l'afficher. |  |

## gsn apply

Envoie l'état voulu au plan de contrôle (création ou mise à jour).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `--filename`, `-f` (requis) | Fichier ou dossier YAML (répétable). `-` : entrée standard. |  |
| `--dry-run` | Valide côté serveur sans rien enregistrer. |  |
| `--output`, `-o` | json ou yaml. |  |

## gsn approvals

Actions qui attendent une décision humaine (approval.required_for).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `--all` | Toutes, pas seulement en attente. |  |
| `--agent`, `-a` |  |  |
| `--output`, `-o` | table ou json. | `table` |

## gsn approve

Approuve une demande : l'action part aussitôt, avec exactement les arguments affichés.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `APPROVAL_ID` (requis) | Numéro de la demande (gsn approvals). |  |
| `--comment`, `-m` |  |  |

## gsn audit

Journal d'audit : qui a fait quoi, quand, pour combien (en ajout seul, chaîné).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `TARGET` | Nom d'un agent, ou `verify` pour vérifier la chaîne. |  |
| `--since`, `-s` | Période : 24h, 7d, ou date ISO. | `24h` |
| `--kind`, `-k` | Type d'événement : model, tool, run, resource… |  |
| `--run` | Seulement ce run. |  |
| `--output`, `-o` | table, json ou csv. | `table` |
| `--limit`, `-n` |  | `1000` |

## gsn bench

Fait faire la même tâche à plusieurs modèles et désigne le moins cher qui réussit.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` (requis) | Nom de l'agent qui fait la tâche. |  |
| `--models` (requis) | Modèles séparés par des virgules, ex. ollama/qwen2.5:3b,anthropic/claude-haiku-5-5. |  |
| `--task` (requis) | Fichier YAML : input, et expect (contains, notContains, regex, maxToolCalls). |  |
| `--json` | Écrit les résultats en JSON dans ce fichier. |  |
| `--wait`, `--no-wait` | Attend la fin et affiche le tableau. |  |
| `--timeout` | Attente maximale (secondes). | `3600` |

## gsn calls

Appels d'outils vus par la passerelle MCP (acceptés et refusés).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `--agent`, `-a` | Filtrer par agent. |  |
| `--denied` | Seulement les appels refusés. |  |
| `--limit`, `-n` | Nombre maximal d'appels. | `30` |

## gsn cancel

Annule un run qui n'a pas encore démarré.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `RUN_ID` (requis) | Numéro du run en attente. |  |

## gsn checkpoints

Checkpoints d'un run : de quoi le reprendre (gsn resume <agent> --from N).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `RUN` (requis) | Numéro du run. |  |

## gsn config

Gère les contextes de connexion (~/.garnison/config).

## gsn config current-context

Affiche le contexte courant.

## gsn config delete-context

Supprime un contexte.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du contexte. |  |

## gsn config get-contexts

Liste les contextes.

## gsn config set-context

Crée ou modifie un contexte.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du contexte, par exemple `moses`. |  |
| `--url` | URL de l'API, par exemple http://hote:8740. |  |
| `--token` | Jeton d'administration. |  |
| `--use` | En faire le contexte courant. |  |

## gsn config use-context

Change le contexte courant.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du contexte. |  |

## gsn delete

Supprime des ressources, par nom ou d'après des manifestes.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `KIND` | agents, tools, secrets, policies (ou agent/nom). |  |
| `NAMES` | Nom(s) des ressources. |  |
| `--filename`, `-f` | Supprime les ressources décrites dans ces fichiers. |  |

## gsn deny

Refuse une demande : l'agent reçoit le refus (et le motif) et continue sans l'action.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `APPROVAL_ID` (requis) | Numéro de la demande (gsn approvals). |  |
| `--reason`, `-r` | Transmis à l'agent. |  |

## gsn describe

Affiche le détail d'une ressource : statut, métadonnées et spécification.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `KIND` (requis) | agents, tools, secrets, policies (ou agent/nom). |  |
| `NAME` | Nom de la ressource. |  |

## gsn diff

Différences entre deux révisions d'un agent (configuration et consignes).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` (requis) | Nom de l'agent. |  |
| `A` (requis) | Révision de départ. |  |
| `B` | Révision d'arrivée (défaut : la plus récente). |  |

## gsn get

Liste des ressources, ou une ressource par son nom (aussi : `gsn get runs`).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `KIND` (requis) | agents, tools, secrets, policies (ou agent/nom). |  |
| `NAME` | Nom d'une ressource. |  |
| `--selector`, `-l` | Filtre de labels : cle=valeur,… |  |
| `--output`, `-o` | Format : table, wide, json ou yaml. | `table` |
| `--show-labels` | Ajoute une colonne LABELS. |  |

## gsn history

Révisions d'un agent : quand, par qui, quels champs ont changé.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` (requis) | Nom de l'agent. |  |

## gsn invoke

Invoque un agent comme le ferait un client API (sync par défaut).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` (requis) | Nom de l'agent. |  |
| `TEXT` (requis) | Demande transmise à l'agent. |  |
| `--async` | Ne pas attendre le résultat. |  |
| `--webhook` | URL qui recevra le résultat. |  |
| `--timeout` | Attente maximale (s). | `120` |
| `--output`, `-o` | text ou json. | `text` |

## gsn logs

Affiche les événements et le résultat d'un run.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `TARGET` (requis) | Nom d'agent (dernier run) ou numéro de run (#12 ou 12). |  |
| `--follow`, `-f` | Suit le run jusqu'à la fin. |  |

## gsn mcp

Expose Garnison comme serveur MCP (stdio), pour Claude Desktop, Claude Code, etc.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `--allow` | Actions en écriture autorisées, séparées par des virgules : pause, resume, run, approve, deny. Par défaut : lecture seule. |  |
| `--name` | Nom de l'acteur dans l'audit (mcp:<nom>). | `client` |

## gsn pause

Met un agent en pause : son conteneur est retiré, aucun run ne démarre.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` | Nom de l'agent. |  |
| `--all` | Arrêt d'urgence : tous les agents, tout de suite. |  |
| `--reason` | Motif (tracé dans l'audit). |  |

## gsn resume

Relance un agent en pause, ou reprend un run depuis un checkpoint (--from).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` | Nom de l'agent. |  |
| `--all` | Relance tous les agents en pause. |  |
| `--from` | Reprendre un run depuis ce checkpoint (gsn checkpoints). |  |
| `--run` | Run à reprendre (défaut : le dernier avec checkpoint). |  |

## gsn rollback

Revient au contenu d'une révision (crée une nouvelle révision, rien n'est effacé).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` (requis) | Nom de l'agent. |  |
| `--to` (requis) | Révision à restaurer. |  |

## gsn run

Déclenche un run d'agent tout de suite.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` (requis) | Nom de l'agent à déclencher. |  |
| `--input`, `-i` | Consigne pour ce run (sinon sa tâche). |  |
| `--follow`, `-f` | Suit le run jusqu'à la fin. |  |

## gsn secret

Gère les secrets chiffrés (valeurs jamais réaffichées).

## gsn secret create

Crée un secret et chiffre sa valeur dans Garnison (saisie masquée par défaut).

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du secret, par exemple `anthropic-key`. |  |
| `--stdin` | Lit la valeur sur l'entrée standard. |  |
| `--from-env` | Lit la valeur dans cette variable d'environnement. |  |
| `--description`, `-d` |  |  |

## gsn secret list

Liste les secrets : source, version de la valeur, dernière rotation (jamais la valeur).

## gsn secret rotate

Remplace la valeur d'un secret ; les passerelles l'utilisent aussitôt, sans redémarrage.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom du secret. |  |
| `--stdin` | Lit la valeur sur l'entrée standard. |  |
| `--from-env` | Lit la valeur dans cette variable d'environnement. |  |

## gsn set

Modifie un réglage d'un agent vivant, sans le redéployer.

## gsn set model

Change le modèle d'un agent au tour suivant, sans recréer son conteneur.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `AGENT` (requis) | Nom de l'agent. |  |
| `MODEL` | fournisseur/modèle, ex. ollama/qwen2.5:3b ou anthropic/claude-sonnet-5-5. |  |
| `--secret` | Secret de la clé (sinon : héritée du même fournisseur). |  |
| `--base-url` | URL du fournisseur (Ollama, vLLM). |  |
| `--reset` | Revient au modèle du manifeste. |  |

## gsn template

Catalogue d'agents prêts à l'emploi : lister, vérifier, installer.

## gsn template check

Vérifie des templates (fiche, README, réglages, manifestes) sans serveur : pour la CI.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `PATHS` (requis) | Dossier(s) de template, ou templates/. |  |

## gsn template install

Installe un template : `gsn template install veille-gitea --set GITEA_HOST=https://…`.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `NAME` (requis) | Nom d'un template du serveur, ou dossier local. |  |
| `--set` | Réglage NOM=valeur (répétable). |  |
| `--dry-run` | Valide sans rien installer. |  |
| `--force` | Remplace des ressources existantes du même nom. |  |

## gsn template list

Liste les templates du serveur, installés ou non, et leurs prérequis.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `--json` | Sortie JSON. |  |

## gsn validate

Valide des manifestes sans rien envoyer au serveur.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `--filename`, `-f` (requis) | Fichier ou dossier YAML (répétable). `-` : entrée standard. |  |
| `--strict` | Les avertissements comptent comme des erreurs. |  |

## gsn version

Affiche la version de Garnison.

| Argument / option | Rôle | Défaut |
|---|---|---|
| `--server` | Interroge aussi le serveur. |  |
