<div align="center">

# Garnison

**The sovereign control plane for AI agents. No Kubernetes required.**

**English** · [Français](README.fr.md)

![No Kubernetes required](https://img.shields.io/badge/Kubernetes-not%20required-8a3b2e)
![License AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-2d5f8a)
![Self-hosted](https://img.shields.io/badge/hosting-yours-2a7146)
[![CI](/yao/garnison/actions/workflows/ci.yml/badge.svg)](/yao/garnison/actions)

![Garnison in 15 seconds: install an agent, chat with it, deny an action, replay the session](docs/assets/garnison-demo.gif)

</div>

**[Watch the 2-minute demo](docs/assets/garnison-demo-2min.mp4)**: install an agent, chat with it, approve or deny, map, replay, benchmarks, audit, status page.

## Why Garnison

1. Your AI agents hold keys, tools and a budget: they need a guard post, not a cluster.
2. One machine with Docker is enough: `./install.sh`, two minutes, and every agent runs in its own container.
3. Everything is denied by default; each MCP tool opens action by action, every euro is capped.
4. Sensitive actions wait for your approval, from the dashboard or your phone.
5. A hash-chained audit log answers "who did what, when, for how much", and every session can be replayed.

## Comparison

|  | **Garnison** | **Kubernetes + Kagent** | **Home-made scripts** |
|---|---|---|---|
| You need | one machine with Docker | a Kubernetes cluster | Python and cron |
| Install | `./install.sh`, ~2 min | Helm and CRDs on the cluster | nothing, then everything else |
| Declare an agent | YAML `garnison.dev/v1`, `gsn apply` or one click in the catalogue | CRDs (`Agent`, `AgentTemplate`, `RemoteMCPServer`) | code |
| MCP tool permissions | deny by default, action by action, enforced by the gateway | tool list per server (not on the Claude harness) | to be written |
| Per-agent budget | daily cap in euros, automatic pause | not found in the docs we read | to be written |
| Human approval | per action, in the dashboard or the CLI | per MCP server (`requireApproval`), through an A2A client | to be written |
| Audit | hash-chained, verifiable log, step-by-step replay | OpenTelemetry traces ("not a compliance log") | logs |
| Secrets | encrypted, never inside the agent's container | Kubernetes Secrets, injected by the egress gateway | environment variables |
| Local fallback model | automatic switch to Ollama, then back to the main model | not found in the docs we read | to be written |
| License | AGPL-3.0 | Apache-2.0 | yours |

Kagent: based on its 1.0 documentation (November 2026). Spotted a mistake? A pull request is welcome.
If you already run a cluster with a platform team, Kagent is a good choice. Garnison targets
the other case: one machine, one person, and a good night's sleep.

## Get started

```bash
sudo ./install.sh                      # installs Docker if needed, generates secrets
gsn template install resumeur-local    # a first agent, 100% local (Ollama)
gsn invoke resumeur-local "Summarize: …"
```

Then open the dashboard: `http://<machine>:8740/ui` (token: `sudo cat /opt/garnison/admin-token`).

An agent is a file:

```yaml
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: sentinel
spec:
  model: { provider: anthropic, name: claude-haiku-5-5, secretRef: anthropic-key, fallback: [ollama/qwen2.5:3b] }
  prompt: { text: "Every morning, an infrastructure report: OK or WARNING, 10 lines max." }
  tools:
    - ref: prometheus
      actions: [query, alerts, targets]      # everything else is denied
  trigger: { schedule: "0 7 * * *" }
  limits: { maxCostPerDay: 0.50 EUR }
```

```bash
gsn apply -f sentinel.yaml && gsn run sentinel -f
```

## What's inside

- **Isolation**: one container per agent, `cap_drop: ALL`, internal network with no egress.
- **Gateways**: models (keys, cost, caps, fallback model) and MCP
  ([agentgateway](https://agentgateway.dev): short-lived token, granted actions only).
- **Governance**: label-based policies, A-to-F risk score, human approvals, emergency stop,
  agent versions with diff and rollback.
- **Operations**: checkpoints and resume, scheduling without cron, public status page,
  agents callable as an API (OpenAI-compatible), an MCP server to drive Garnison from Claude.
- **Dashboard**: live chat, access map (2D and 3D), session replay, model benchmarks,
  agent catalogue, themes. Works on a phone.

## Catalogue

Six ready-to-use agents in [`templates/`](templates/): local summarizer, Prometheus sentinel,
messenger with approval, morning mail triage, Gitea watch, folder reader.
`gsn template list`, or **Catalogue** in the dashboard. Share yours:
[Contributing a template](docs/catalogue.md#contributing-a-template).

## Documentation

`mkdocs serve`, or the [`docs/`](docs/) folder: getting started, concepts, guides (agents,
tools, secrets, policies, approvals, models, API, dashboard), YAML, CLI and API reference.

## Layout

| Folder | Role |
|---|---|
| `core/` | Resource model and control plane (`garnison-core`) |
| `cli/` | `garnison` / `gsn` CLI |
| `runtime/` | Agent image: worker, model loop, MCP tools |
| `web/` | Dashboard (React) |
| `mcp-servers/` | Bundled MCP servers (Prometheus, mail, messaging, stdio bridge) |
| `templates/` | Agent catalogue |
| `examples/` | Example manifests |

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e "core[server,dev]" -e cli
export TEST_DATABASE_URL=postgresql+psycopg://garnison:garnison@localhost:5432/garnison_test
ruff check . && ruff format --check . && pytest
gsn template check templates/
docker build -t garnison:dev .
```

## Changelog

[CHANGELOG.md](CHANGELOG.md).

## License

AGPL-3.0-or-later. See [LICENSE](LICENSE).
