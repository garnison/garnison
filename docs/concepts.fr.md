# Concepts

## Les pièces

```mermaid
flowchart LR
  you([Toi : gsn, tableau de bord, API]) --> api[API<br/>état voulu, audit]
  api --- db[(PostgreSQL)]
  rec[Réconciliateur] --- db
  rec -->|Docker| agent
  subgraph restreint [Réseau interne, sans sortie]
    agent[Conteneur d'agent<br/>runtime]
  end
  agent -->|JWT 1 h| gw[Passerelle modèles<br/>clés, budget]
  agent -->|JWT 1 h| mcp[Passerelle MCP<br/>agentgateway]
  gw --> llm[(Claude, OpenAI, Ollama)]
  mcp --> tools[Serveurs MCP<br/>réseau des outils]
```

| Composant | Rôle |
|---|---|
| **API** | Reçoit les manifestes, garde l'état voulu, distribue les runs, tient l'audit. |
| **Réconciliateur** | Fait coïncider le réel et le voulu : un conteneur par agent, recréé s'il disparaît. Planifie les runs (cron), génère la configuration de la passerelle MCP, livre les webhooks. |
| **Passerelle modèles** | Seul composant qui détient les clés des fournisseurs. Compte chaque appel en euros, applique budgets et policies. |
| **Passerelle MCP** | [agentgateway](https://agentgateway.dev) : vérifie le jeton de l'agent, n'expose que les actions accordées, ajoute le secret de l'outil, trace chaque appel. |
| **Runtime** | Dans le conteneur de l'agent : la boucle modèle ↔ outils, les checkpoints, les limites. |

## Un appel d'outil, pas à pas

1. Le runtime reçoit deux jetons d'une heure : l'un pour la passerelle modèles, l'autre pour la
   passerelle MCP. Aucune clé de fournisseur, aucun secret d'outil.
2. Le modèle demande `prometheus_query`. Le runtime appelle la passerelle MCP.
3. agentgateway vérifie la signature du jeton, puis la règle : *cet agent, cet outil, cette
   action*. Sinon : refus, tracé.
4. Il ajoute le secret de l'outil, relaie au serveur MCP (sur un réseau que l'agent ne peut pas
   joindre), renvoie le résultat.
5. Le réconciliateur relève le journal de la passerelle : l'appel apparaît dans l'audit.

## Réseaux

| Réseau | Qui | Sortie |
|---|---|---|
| `garnison-restricted` | agents `restricted` (défaut), API, passerelles | **aucune** |
| `garnison-agents` | agents `open`, API, passerelles | oui |
| `garnison-tools` | passerelle MCP, serveurs MCP | oui |

Un agent ne joint donc jamais un serveur MCP, Internet ou ton réseau local.

## Ressources

| Kind | Décrit |
|---|---|
| `Agent` | Modèle, consignes, outils accordés, limites, déclencheur, checkpoints, approbations. |
| `Tool` | Un serveur MCP : externe (`url`), ou lancé par Garnison (`image`, `command`). |
| `Secret` | D'où vient une valeur sensible (chiffrée dans Garnison de préférence). |
| `Policy` | Règles imposées à un groupe d'agents : modèles, actions interdites, réseau, plafonds. |

Voir la [référence YAML](reference/yaml.md).

## Run

Un run est une exécution d'un agent : manuel (`gsn run`), planifié (cron) ou par API. Il passe
par `queued` → `running` → `succeeded` / `failed`. S'il est interrompu (coupure, pause), il est
remis en file depuis son dernier checkpoint.
