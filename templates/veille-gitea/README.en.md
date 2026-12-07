# Gitea watch

Every Monday, a report on the open issues and pull requests of your Gitea, read-only.

## What it does

Every Monday, a report on open issues and pull requests, read-only (the official Gitea MCP server runs with -r).

## Prerequisites

- the `anthropic-key` secret (`gsn secret create anthropic-key`);
- the `gitea-token` secret (`gsn secret create gitea-token`);
- A read-only Gitea token (read:repository, read:issue, read:user) in the `gitea-token` secret.

## Install

```bash
gsn secret create anthropic-key
gsn secret create gitea-token
gsn template install veille-gitea --set GITEA_HOST=…
gsn run veille-gitea -f
```

Or, in the dashboard: **Catalogue** → Gitea watch → **Install**.

## Settings

| Setting | Role | Default |
|---|---|---|
| `LANGUAGE` | Answer language | `English` |
| `GITEA_HOST` | URL of your Gitea | `https://gitea.example.org` |

## Guardrails

Model: `anthropic/claude-haiku-5-5`. Permissions, budget and approvals are in `manifests.yaml`: anything not granted there is denied by the gateway.
