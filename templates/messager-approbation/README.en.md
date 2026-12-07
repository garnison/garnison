# Messenger with approval

Drafts a message that is only sent after your approval: the gateway denies sending to the agent alone.

## What it does

Drafts a message that only goes out after your approval (dashboard or gsn approve). The agent cannot send on its own: the gateway denies the action to its token.

## Prerequisites

- the `anthropic-key` secret (`gsn secret create anthropic-key`);

## Install

```bash
gsn secret create anthropic-key
gsn template install messager-approbation
gsn run messager   then   gsn approve <id>
```

Or, in the dashboard: **Catalogue** → Messenger with approval → **Install**.

## Settings

| Setting | Role | Default |
|---|---|---|
| `LANGUAGE` | Answer language | `English` |

## Guardrails

Model: `anthropic/claude-haiku-5-5`. Permissions, budget and approvals are in `manifests.yaml`: anything not granted there is denied by the gateway.
