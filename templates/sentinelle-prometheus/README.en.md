# Prometheus sentinel

Every morning, a report on your servers from Prometheus: OK or WARNING, in 10 lines.

## What it does

A daily report on your infrastructure from Prometheus, read-only.

## Prerequisites

- the `anthropic-key` secret (`gsn secret create anthropic-key`);
- The Prometheus MCP server running: `COMPOSE_PROFILES=prometheus` and `PROMETHEUS_URL` in `.env`, then `./install.sh`.

## Install

```bash
gsn secret create anthropic-key
gsn template install sentinelle-prometheus
gsn run sentinelle -f
```

Or, in the dashboard: **Catalogue** → Prometheus sentinel → **Install**.

## Settings

| Setting | Role | Default |
|---|---|---|
| `LANGUAGE` | Answer language | `English` |

## Guardrails

Model: `anthropic/claude-haiku-5-5`. Permissions, budget and approvals are in `manifests.yaml`: anything not granted there is denied by the gateway.
