# Folder reader

A weekly inventory of a shared folder (new files, duplicates, large files), without ever writing to it.

## What it does

A weekly inventory of a shared folder (new files, likely duplicates, large files), with no way of writing to it.

## Prerequisites

- the `anthropic-key` secret (`gsn secret create anthropic-key`);
- The folder is mounted read-only in the "filesystem" MCP server.

## Install

```bash
gsn secret create anthropic-key
gsn template install lecteur-dossier --set DOSSIER=…
gsn run lecteur-dossier -f
```

Or, in the dashboard: **Catalogue** → Folder reader → **Install**.

## Settings

| Setting | Role | Default |
|---|---|---|
| `LANGUAGE` | Answer language | `English` |
| `DOSSIER` | Folder on the machine to inventory | `/srv/partage` |

## Guardrails

Model: `anthropic/claude-haiku-5-5`. Permissions, budget and approvals are in `manifests.yaml`: anything not granted there is denied by the gateway.
