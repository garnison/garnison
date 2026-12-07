# CLI reference

Generated from the code. `gsn` is the short alias of `garnison`.

## gsn apikey

API keys for clients that invoke agents (n8n, scripts…).

## gsn apikey create

Create an API client's key (shown only once).

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Client name, e.g. n8n. |  |
| `--agents` | Allowed agents, comma-separated (default: all). |  |
| `--webhook-allow` | Allowed webhook URL prefix (repeatable). |  |
| `--rate` | Maximum rate, e.g. 10/m. | `10/m` |
| `--quota` | Invocations per day, e.g. 200/d. | `200/d` |
| `--save` | Write the key to this file (600) instead of printing it. |  |

## gsn apikey list

API clients: allowed agents, limits, today's usage (never the key).

## gsn apikey revoke

Revoke a client's key: its calls are denied immediately.

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Client name. |  |

## gsn apikey rotate

Replace a client's key (and webhook secret); the old one stops working immediately.

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Client name. |  |
| `--agents` | Allowed agents, comma-separated (default: all). |  |
| `--webhook-allow` | Allowed webhook URL prefix (repeatable). |  |
| `--rate` | Maximum rate, e.g. 10/m. | `10/m` |
| `--quota` | Invocations per day, e.g. 200/d. | `200/d` |
| `--save` | Write the key to this file (600) instead of printing it. |  |

## gsn apply

Send the desired state to the control plane (create or update).

| Argument / option | Role | Default |
|---|---|---|
| `--filename`, `-f` (required) | YAML file or folder (repeatable). `-`: standard input. |  |
| `--dry-run` | Validate on the server without saving anything. |  |
| `--output`, `-o` | json or yaml. |  |

## gsn approvals

Actions waiting for a human decision (approval.required_for).

| Argument / option | Role | Default |
|---|---|---|
| `--all` | All of them, not only pending ones. |  |
| `--agent`, `-a` |  |  |
| `--output`, `-o` | table or json. | `table` |

## gsn approve

Approve a request: the action is sent immediately, with exactly the arguments shown.

| Argument / option | Role | Default |
|---|---|---|
| `APPROVAL_ID` (required) | Request number (gsn approvals). |  |
| `--comment`, `-m` |  |  |

## gsn audit

Audit log: who did what, when, for how much (append-only, hash-chained).

| Argument / option | Role | Default |
|---|---|---|
| `TARGET` | Agent name, or `verify` to check the chain. |  |
| `--since`, `-s` | Period: 24h, 7d, or an ISO date. | `24h` |
| `--kind`, `-k` | Event type: model, tool, run, resource… |  |
| `--run` | Seulement ce run. |  |
| `--output`, `-o` | table, json or csv. | `table` |
| `--limit`, `-n` |  | `1000` |

## gsn bench

Have several models do the same task and pick the cheapest one that succeeds.

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` (required) | Name of the agent that does the task. |  |
| `--models` (required) | Comma-separated models, e.g. ollama/qwen2.5:3b,anthropic/claude-haiku-5-5. |  |
| `--task` (required) | YAML file: input, and expect (contains, notContains, regex, maxToolCalls). |  |
| `--json` | Write the results as JSON to this file. |  |
| `--wait`, `--no-wait` | Wait for the end and print the table. |  |
| `--timeout` | Attente maximale (secondes). | `3600` |

## gsn calls

Tool calls seen by the MCP gateway (accepted and denied).

| Argument / option | Role | Default |
|---|---|---|
| `--agent`, `-a` | Filter by agent. |  |
| `--denied` | Only denied calls. |  |
| `--limit`, `-n` | Nombre maximal d'appels. | `30` |

## gsn cancel

Cancel a run that has not started yet.

| Argument / option | Role | Default |
|---|---|---|
| `RUN_ID` (required) | Number of the queued run. |  |

## gsn checkpoints

A run's checkpoints: what it can resume from (gsn resume <agent> --from N).

| Argument / option | Role | Default |
|---|---|---|
| `RUN` (required) | Run number. |  |

## gsn config

Manage connection contexts (~/.garnison/config).

## gsn config current-context

Show the current context.

## gsn config delete-context

Delete a context.

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Context name. |  |

## gsn config get-contexts

List the contexts.

## gsn config set-context

Create or modify a context.

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Context name, for example `moses`. |  |
| `--url` | API URL, for example http://host:8740. |  |
| `--token` | Jeton d'administration. |  |
| `--use` | Make it the current context. |  |

## gsn config use-context

Change the current context.

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Context name. |  |

## gsn delete

Delete resources, by name or from manifests.

| Argument / option | Role | Default |
|---|---|---|
| `KIND` | agents, tools, secrets, policies (or agent/name). |  |
| `NAMES` | Name(s) of the resources. |  |
| `--filename`, `-f` | Delete the resources described in these files. |  |

## gsn deny

Deny a request: the agent receives the denial (and the reason) and continues without the action.

| Argument / option | Role | Default |
|---|---|---|
| `APPROVAL_ID` (required) | Request number (gsn approvals). |  |
| `--reason`, `-r` | Passed to the agent. |  |

## gsn describe

Show a resource's details: status, metadata and spec.

| Argument / option | Role | Default |
|---|---|---|
| `KIND` (required) | agents, tools, secrets, policies (or agent/name). |  |
| `NAME` | Name of the resource. |  |

## gsn diff

Differences between two revisions of an agent (configuration and instructions).

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` (required) | Nom de l'agent. |  |
| `A` (required) | Starting revision. |  |
| `B` | Target revision (default: the latest). |  |

## gsn get

List resources, or one resource by name (also: `gsn get runs`).

| Argument / option | Role | Default |
|---|---|---|
| `KIND` (required) | agents, tools, secrets, policies (or agent/name). |  |
| `NAME` | Name of a resource. |  |
| `--selector`, `-l` | Filtre de labels : cle=valeur,… |  |
| `--output`, `-o` | Format: table, wide, json or yaml. | `table` |
| `--show-labels` | Add a LABELS column. |  |

## gsn history

An agent's revisions: when, by whom, which fields changed.

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` (required) | Nom de l'agent. |  |

## gsn invoke

Invoke an agent the way an API client would (sync by default).

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` (required) | Nom de l'agent. |  |
| `TEXT` (required) | Request passed to the agent. |  |
| `--async` | Don't wait for the result. |  |
| `--webhook` | URL that will receive the result. |  |
| `--timeout` | Attente maximale (s). | `120` |
| `--output`, `-o` | text or json. | `text` |

## gsn logs

Show a run's events and result.

| Argument / option | Role | Default |
|---|---|---|
| `TARGET` (required) | Agent name (latest run) or run number (#12 or 12). |  |
| `--follow`, `-f` | Follow the run until it ends. |  |

## gsn mcp

Expose Garnison as an MCP server (stdio), for Claude Desktop, Claude Code, etc.

| Argument / option | Role | Default |
|---|---|---|
| `--allow` | Allowed write actions, comma-separated: pause, resume, run, approve, deny. Default: read-only. |  |
| `--name` | Actor name in the audit log (mcp:<name>). | `client` |

## gsn pause

Pause an agent: its container is removed, no run starts.

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` | Nom de l'agent. |  |
| `--all` | Emergency stop: every agent, right now. |  |
| `--reason` | Reason (recorded in the audit log). |  |

## gsn resume

Resume a paused agent, or resume a run from a checkpoint (--from).

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` | Nom de l'agent. |  |
| `--all` | Resume all paused agents. |  |
| `--from` | Resume a run from this checkpoint (gsn checkpoints). |  |
| `--run` | Run to resume (default: the latest with a checkpoint). |  |

## gsn rollback

Go back to a revision's content (creates a new revision, nothing is erased).

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` (required) | Nom de l'agent. |  |
| `--to` (required) | Revision to restore. |  |

## gsn run

Start an agent run right now.

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` (required) | Name of the agent to run. |  |
| `--input`, `-i` | Instruction for this run (otherwise its task). |  |
| `--follow`, `-f` | Follow the run until it ends. |  |

## gsn secret

Manage encrypted secrets (values are never shown again).

## gsn secret create

Create a secret and encrypt its value in Garnison (hidden input by default).

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Secret name, for example `anthropic-key`. |  |
| `--stdin` | Read the value from standard input. |  |
| `--from-env` | Read the value from this environment variable. |  |
| `--description`, `-d` |  |  |

## gsn secret list

List secrets: source, value version, last rotation (never the value).

## gsn secret rotate

Replace a secret's value; the gateways use it immediately, without a restart.

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Secret name. |  |
| `--stdin` | Read the value from standard input. |  |
| `--from-env` | Read the value from this environment variable. |  |

## gsn set

Change a setting of a live agent, without redeploying it.

## gsn set model

Change an agent's model from the next turn, without recreating its container.

| Argument / option | Role | Default |
|---|---|---|
| `AGENT` (required) | Nom de l'agent. |  |
| `MODEL` | provider/model, e.g. ollama/qwen2.5:3b or anthropic/claude-sonnet-5-5. |  |
| `--secret` | Key secret (otherwise: inherited from the same provider). |  |
| `--base-url` | Provider URL (Ollama, vLLM). |  |
| `--reset` | Go back to the manifest's model. |  |

## gsn template

Ready-to-use agent catalogue: list, check, install.

## gsn template check

Check templates (card, README, settings, manifests) without a server: for CI.

| Argument / option | Role | Default |
|---|---|---|
| `PATHS` (required) | Template folder(s), or templates/. |  |

## gsn template install

Install a template: `gsn template install veille-gitea --set GITEA_HOST=https://…`.

| Argument / option | Role | Default |
|---|---|---|
| `NAME` (required) | Name of a template on the server, or a local folder. |  |
| `--set` | Setting NAME=value (repeatable). |  |
| `--dry-run` | Validate without installing anything. |  |
| `--force` | Replace existing resources with the same name. |  |

## gsn template list

List the server's templates, installed or not, and their prerequisites.

| Argument / option | Role | Default |
|---|---|---|
| `--json` | Sortie JSON. |  |

## gsn validate

Validate manifests without sending anything to the server.

| Argument / option | Role | Default |
|---|---|---|
| `--filename`, `-f` (required) | YAML file or folder (repeatable). `-`: standard input. |  |
| `--strict` | Warnings count as errors. |  |

## gsn version

Show the Garnison version.

| Argument / option | Role | Default |
|---|---|---|
| `--server` | Also query the server. |  |
