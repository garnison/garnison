# Référence YAML

Généré depuis le code (`scripts/gen_reference.py`). Toutes les ressources commencent par :

```yaml
apiVersion: garnison.dev/v1
kind: Agent        # Agent | Tool | Secret | Policy
metadata:
  name: mon-agent
spec: …
```

## Agent

### agent.spec

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `model` | Model | **requis** | Modèle utilisé, toujours appelé via la passerelle modèles. |
| `prompt` | Prompt | **requis** | Consignes système de l'agent (texte ou fichier). |
| `runtime` | Runtime | – | Conteneur de l'agent : image, ressources, réseau. |
| `tools` | liste de ToolGrant | – | Outils accordés, action par action. Tout le reste est refusé. |
| `limits` | Limits | – | Garde-fous du run et budget du jour. |
| `trigger` | Trigger | – | Déclenchement automatique (cron). |
| `checkpoint` | Checkpoint | – | Sauvegarde de l'état pour reprendre après une coupure. |
| `approval` | Approval | – | Actions qui attendent une décision humaine. |
| `publicStatus` | PublicStatus | – | Publication sur la page de statut publique (désactivée par défaut). |

### agent.spec.model

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `provider` | `anthropic` \| `openai` \| `ollama` \| `vllm` | **requis** | `anthropic`, `openai`, `ollama` ou `vllm` (compatibles OpenAI via baseUrl). |
| `name` | texte | **requis** | Identifiant du modèle chez le fournisseur, ex. `claude-haiku-5-5`. |
| `secretRef` | texte | – | Secret qui contient la clé du fournisseur (jamais vue par l'agent). |
| `baseUrl` | texte | – | URL d'un fournisseur compatible OpenAI ou d'un Ollama. |
| `fallback` | liste de ModelRef | – | Modèles de secours, essayés dans l'ordre : `fournisseur/modèle` ou objet (provider, name, secretRef, baseUrl). Bascule sur erreur, délai dépassé, clé refusée, ou budget du jour atteint (secours gratuit seulement). |
| `fallbackRetryAfter` | entier | `300` | Secondes avant de réessayer le modèle principal après une bascule. |

### agent.spec.model.fallback

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `provider` | `anthropic` \| `openai` \| `ollama` \| `vllm` | **requis** | Fournisseur du modèle de secours. |
| `name` | texte | **requis** | Identifiant du modèle de secours. |
| `secretRef` | texte | – | Secret de la clé du fournisseur de secours. |
| `baseUrl` | texte | – | URL du fournisseur de secours (Ollama, vLLM, compatible OpenAI). |

### agent.spec.prompt

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `file` | texte | – | Chemin d'un fichier de consignes (relatif au manifeste). |
| `text` | texte | – | Consignes en ligne. |

### agent.spec.runtime

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `image` | texte | `garnison/runtime-python:0.7` | Image du runtime d'agent. |
| `cpu` | nombre | `1.0` | Part de CPU (ex. `0.5`). |
| `memory` | entier | `536870912` | Mémoire maximale (ex. `256Mi`). |
| `network` | `none` \| `restricted` \| `open` | `restricted` | `restricted` (API et passerelles seulement), `open` ou `none`. |

### agent.spec.tools

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `ref` | texte | **requis** | Nom du Tool. |
| `actions` | liste de texte | **requis** | Actions accordées (noms exposés par le serveur MCP). |

### agent.spec.limits

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `maxTokensPerRun` | entier | – | Tokens maximum par run (entrée + sortie). Défaut : 200 000. |
| `maxCostPerDay` | Money | – | Plafond de dépense par jour, ex. `0.50 EUR` ; pause au dépassement. |
| `timeout` | timedelta | – | Durée maximale d'un run, ex. `10m` (hors attente d'approbation). |
| `maxToolCallsPerRun` | entier | – | Appels d'outils maximum par run. Défaut : 50. |
| `maxRepeatedCalls` | entier | – | Même outil + mêmes arguments : arrêt au N-ième appel. Défaut : 3. |

### agent.spec.trigger

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `schedule` | texte | – | Expression cron (fuseau GARNISON_TIMEZONE), ex. `0 7 * * *`. |
| `webhook` | booléen | `False` | Réservé. |

### agent.spec.checkpoint

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `every` | `tool_call` \| `step` \| `manual` | `tool_call` | `tool_call`, `step` ou `manual` (pas de reprise automatique). |
| `retain` | entier | `10` | Nombre de checkpoints gardés par run. |
| `maxResumes` | entier | `3` | Reprises automatiques maximum d'un run interrompu. |

### agent.spec.approval

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `required_for` | liste de texte | – | Actions soumises à approbation (doivent être accordées dans tools). |
| `timeout` | timedelta | – | Délai de décision ; au-delà, refus. Défaut : 1h. |

### agent.spec.publicStatus

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `enabled` | booléen | `False` | Affiche l'agent sur `/status`. Défaut : non. |
| `name` | texte | – | Nom affiché publiquement (obligatoire si publié ; le nom interne n'apparaît jamais). |
| `description` | texte | – | Courte description publique (200 caractères). |

## Tool

### tool.spec

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `type` | `mcp` | **requis** | Toujours `mcp`. |
| `transport` | `http` \| `stdio` | **requis** | `http` (serveur MCP HTTP) ou `stdio` (lancé dans le pont MCP). |
| `url` | texte | – | Serveur MCP externe déjà en place (sinon image ou command). |
| `image` | texte | – | Image d'un serveur MCP HTTP lancé et géré par Garnison. |
| `port` | entier | `8000` | Port du serveur MCP géré. |
| `path` | texte | `/mcp` | Chemin MCP du serveur géré. |
| `command` | liste de texte | – | Commande du serveur (stdio, ou surcharge de l'image). |
| `env` | dictionnaire | – | Variables d'environnement du serveur (pas de secret ici : secretRef). |
| `mounts` | liste de Mount | – | Dossiers de l'hôte montés, toujours en lecture seule. |
| `secretRef` | texte | – | Secret ajouté par la passerelle MCP (Authorization: Bearer). |
| `allowedAgents` | AllowedAgents | – | Agents autorisés à demander cet outil (par labels). |

### tool.spec.mounts

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `hostPath` | texte | **requis** | Dossier sur la machine hôte. |
| `path` | texte | **requis** | Chemin dans le conteneur du serveur MCP. |

### tool.spec.allowedAgents

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `selector` | dictionnaire | – | Labels exigés de l'agent. |

## Secret

### secret.spec

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `source` | SecretSource | **requis** | D'où vient la valeur. |

### secret.spec.source

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `store` | booléen | `False` | Valeur chiffrée dans Garnison (`gsn secret create`). Recommandé. |
| `env` | texte | – | Variable d'environnement des passerelles. |
| `file` | texte | – | Fichier lu par les passerelles. |
| `value` | – | – | Interdit : une valeur ne s'écrit jamais dans un manifeste. |

## Policy

### policy.spec

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `selector` | dictionnaire | – | Agents concernés (par labels ; vide = tous). |
| `models` | ModelRules | – | Modèles autorisés. |
| `tools` | ToolRules | – | Actions interdites, quel que soit l'agent. |
| `limits` | Limits | – | Plafonds imposés (le plus restrictif l'emporte). |
| `network` | liste de `none` \| `restricted` \| `open` | – | Modes réseau autorisés. |

### policy.spec.models

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `allow` | liste de texte | **requis** | Modèles autorisés, `fournisseur/nom` (jokers `*` acceptés). |

### policy.spec.tools

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `deny` | liste de ToolDeny | – | Actions interdites. |

### policy.spec.tools.deny

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `ref` | texte | **requis** | Nom du Tool. |
| `actions` | liste de texte | **requis** | Actions interdites. |

## metadata (toutes les ressources)

### metadata

| Champ | Type | Défaut | Description |
|---|---|---|---|
| `name` | texte | **requis** | Nom unique dans son type : minuscules, chiffres et `-` (63 caractères). |
| `labels` | dictionnaire | – | Étiquettes libres, utilisées par les sélecteurs (`allowedAgents`, Policy). |
| `description` | texte | – | Description libre, affichée par `gsn describe`. |
