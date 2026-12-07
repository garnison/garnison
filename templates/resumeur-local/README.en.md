# 100% local summarizer

Summarizes a text on your machine with Ollama: no key, no tool, nothing leaves.

## What it does

No call leaves your machine, no key, no tool. Called through the API (n8n, scripts) or from the dashboard: "summarize this text".

## Prerequisites

- Ollama reachable by the model gateway, with the model pulled (`ollama pull qwen3.5:4b`). Ollama from the stack (`ollama` profile): `http://ollama:11434`.

## Install

```bash
gsn template install resumeur-local
gsn invoke resumeur-local "Summarize in 3 points: …"
```

Or, in the dashboard: **Catalogue** → 100% local summarizer → **Install**.

## Settings

| Setting | Role | Default |
|---|---|---|
| `LANGUAGE` | Answer language | `English` |
| `MODELE` | Ollama model | `qwen3.5:4b` |
| `OLLAMA_URL` | Ollama address | `http://host.docker.internal:11434` |

## Guardrails

Model: `ollama/qwen3.5:4b`. Permissions, budget and approvals are in `manifests.yaml`: anything not granted there is denied by the gateway.
