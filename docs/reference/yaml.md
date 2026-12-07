# YAML reference

Generated from the code (`scripts/gen_reference.py`). Every resource starts with:

```yaml
apiVersion: garnison.dev/v1
kind: Agent        # Agent | Tool | Secret | Policy
metadata:
  name: my-agent
spec: …
```

## Agent

### agent.spec

| Field | Type | Default | Description |
|---|---|---|---|
| `model` | Model | **required** | Model used, always called through the model gateway. |
| `prompt` | Prompt | **required** | The agent's system instructions (text or file). |
| `runtime` | Runtime | – | The agent's container: image, resources, network. |
| `tools` | list of ToolGrant | – | Granted tools, action by action. Everything else is denied. |
| `limits` | Limits | – | Run guardrails and daily budget. |
| `trigger` | Trigger | – | Automatic trigger (cron). |
| `checkpoint` | Checkpoint | – | State backup to resume after an interruption. |
| `approval` | Approval | – | Actions that wait for a human decision. |
| `publicStatus` | PublicStatus | – | Publication on the public status page (off by default). |

### agent.spec.model

| Field | Type | Default | Description |
|---|---|---|---|
| `provider` | `anthropic` \| `openai` \| `ollama` \| `vllm` | **required** | `anthropic`, `openai`, `ollama` or `vllm` (OpenAI-compatible through baseUrl). |
| `name` | text | **required** | The model's identifier at the provider, e.g. `claude-haiku-5-5`. |
| `secretRef` | text | – | Secret holding the provider key (never seen by the agent). |
| `baseUrl` | text | – | URL of an OpenAI-compatible provider or of an Ollama. |
| `fallback` | list of ModelRef | – | Fallback models, tried in order: `provider/model` or an object (provider, name, secretRef, baseUrl). Switches on error, timeout, rejected key, or daily budget reached (free fallback only). |
| `fallbackRetryAfter` | integer | `300` | Seconds before retrying the main model after a switch. |

### agent.spec.model.fallback

| Field | Type | Default | Description |
|---|---|---|---|
| `provider` | `anthropic` \| `openai` \| `ollama` \| `vllm` | **required** | Provider of the fallback model. |
| `name` | text | **required** | Identifier of the fallback model. |
| `secretRef` | text | – | Secret holding the fallback provider's key. |
| `baseUrl` | text | – | URL of the fallback provider (Ollama, vLLM, OpenAI-compatible). |

### agent.spec.prompt

| Field | Type | Default | Description |
|---|---|---|---|
| `file` | text | – | Path to an instructions file (relative to the manifest). |
| `text` | text | – | Inline instructions. |

### agent.spec.runtime

| Field | Type | Default | Description |
|---|---|---|---|
| `image` | text | `garnison/runtime-python:0.7` | Agent runtime image. |
| `cpu` | number | `1.0` | CPU share (e.g. `0.5`). |
| `memory` | integer | `536870912` | Maximum memory (e.g. `256Mi`). |
| `network` | `none` \| `restricted` \| `open` | `restricted` | `restricted` (API and gateways only), `open` or `none`. |

### agent.spec.tools

| Field | Type | Default | Description |
|---|---|---|---|
| `ref` | text | **required** | Name of the Tool. |
| `actions` | list of text | **required** | Granted actions (names exposed by the MCP server). |

### agent.spec.limits

| Field | Type | Default | Description |
|---|---|---|---|
| `maxTokensPerRun` | integer | – | Maximum tokens per run (input + output). Default: 200,000. |
| `maxCostPerDay` | Money | – | Daily spending cap, e.g. `0.50 EUR`; paused when exceeded. |
| `timeout` | timedelta | – | Maximum run duration, e.g. `10m` (excluding approval waits). |
| `maxToolCallsPerRun` | integer | – | Maximum tool calls per run. Default: 50. |
| `maxRepeatedCalls` | integer | – | Same tool + same arguments: stop at the Nth call. Default: 3. |

### agent.spec.trigger

| Field | Type | Default | Description |
|---|---|---|---|
| `schedule` | text | – | Cron expression (GARNISON_TIMEZONE time zone), e.g. `0 7 * * *`. |
| `webhook` | boolean | `False` | Reserved. |

### agent.spec.checkpoint

| Field | Type | Default | Description |
|---|---|---|---|
| `every` | `tool_call` \| `step` \| `manual` | `tool_call` | `tool_call`, `step` or `manual` (no automatic resume). |
| `retain` | integer | `10` | Number of checkpoints kept per run. |
| `maxResumes` | integer | `3` | Maximum automatic resumes of an interrupted run. |

### agent.spec.approval

| Field | Type | Default | Description |
|---|---|---|---|
| `required_for` | list of text | – | Actions that require approval (must be granted in tools). |
| `timeout` | timedelta | – | Decision timeout; after it, denied. Default: 1h. |

### agent.spec.publicStatus

| Field | Type | Default | Description |
|---|---|---|---|
| `enabled` | boolean | `False` | Shows the agent on `/status`. Default: no. |
| `name` | text | – | Publicly displayed name (required if published; the internal name never appears). |
| `description` | text | – | Short public description (200 characters). |

## Tool

### tool.spec

| Field | Type | Default | Description |
|---|---|---|---|
| `type` | `mcp` | **required** | Always `mcp`. |
| `transport` | `http` \| `stdio` | **required** | `http` (HTTP MCP server) or `stdio` (started in the MCP bridge). |
| `url` | text | – | External MCP server already running (otherwise image or command). |
| `image` | text | – | Image of an HTTP MCP server started and managed by Garnison. |
| `port` | integer | `8000` | Port of the managed MCP server. |
| `path` | text | `/mcp` | MCP path of the managed server. |
| `command` | list of text | – | Server command (stdio, or an override of the image's). |
| `env` | mapping | – | Server environment variables (no secrets here: secretRef). |
| `mounts` | list of Mount | – | Mounted host folders, always read-only. |
| `secretRef` | text | – | Secret added by the MCP gateway (Authorization: Bearer). |
| `allowedAgents` | AllowedAgents | – | Agents allowed to request this tool (by labels). |

### tool.spec.mounts

| Field | Type | Default | Description |
|---|---|---|---|
| `hostPath` | text | **required** | Folder on the host machine. |
| `path` | text | **required** | Path inside the MCP server's container. |

### tool.spec.allowedAgents

| Field | Type | Default | Description |
|---|---|---|---|
| `selector` | mapping | – | Labels the agent must have. |

## Secret

### secret.spec

| Field | Type | Default | Description |
|---|---|---|---|
| `source` | SecretSource | **required** | Where the value comes from. |

### secret.spec.source

| Field | Type | Default | Description |
|---|---|---|---|
| `store` | boolean | `False` | Value encrypted in Garnison (`gsn secret create`). Recommended. |
| `env` | text | – | Gateways' environment variable. |
| `file` | text | – | File read by the gateways. |
| `value` | – | – | Forbidden: a value is never written in a manifest. |

## Policy

### policy.spec

| Field | Type | Default | Description |
|---|---|---|---|
| `selector` | mapping | – | Targeted agents (by labels; empty = all). |
| `models` | ModelRules | – | Allowed models. |
| `tools` | ToolRules | – | Denied actions, whatever the agent. |
| `limits` | Limits | – | Enforced caps (the most restrictive wins). |
| `network` | list of `none` \| `restricted` \| `open` | – | Allowed network modes. |

### policy.spec.models

| Field | Type | Default | Description |
|---|---|---|---|
| `allow` | list of text | **required** | Allowed models, `provider/name` (`*` wildcards accepted). |

### policy.spec.tools

| Field | Type | Default | Description |
|---|---|---|---|
| `deny` | list of ToolDeny | – | Denied actions. |

### policy.spec.tools.deny

| Field | Type | Default | Description |
|---|---|---|---|
| `ref` | text | **required** | Name of the Tool. |
| `actions` | list of text | **required** | Denied actions. |

## metadata (every resource)

### metadata

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | text | **required** | Unique name within its kind: lowercase letters, digits and `-` (63 characters). |
| `labels` | mapping | – | Free-form labels, used by selectors (`allowedAgents`, Policy). |
| `description` | text | – | Free-form description, shown by `gsn describe`. |
