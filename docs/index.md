# Garnison

**The sovereign control plane for AI agents. No Kubernetes required.**

Garnison runs AI agents on your own machines and controls everything they do:
which model they call and for how much, which tools they may use, action by action,
which secrets are used on their behalf (without them ever seeing one), and who did what, when.

```yaml
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: sentinel
spec:
  model: { provider: anthropic, name: claude-haiku-5-5, secretRef: anthropic-key }
  prompt: { text: "Report on the infrastructure every morning." }
  tools:
    - ref: prometheus
      actions: [query, alerts]       # everything else is denied
  trigger: { schedule: "0 7 * * *" }
  limits: { maxCostPerDay: 0.50 EUR }
```

```bash
gsn apply -f sentinel.yaml
```

## What Garnison guarantees

| | |
|---|---|
| **Nothing is allowed by default** | An agent only reaches the tool actions it was granted, through an MCP gateway that denies the rest. |
| **No key inside an agent** | Model and tool keys are encrypted and injected by the gateways, at call time. |
| **Budget kept** | Every model call is counted in euros; the agent pauses at its daily cap. |
| **Isolated** | Internal network with no egress, read-only file system, loop detection, emergency stop. |
| **Human in the loop** | Sensitive actions wait for your approval, with the exact arguments. |
| **Resume without loss** | A run cut off mid-task restarts from its last checkpoint. |
| **Traceable** | Append-only, hash-chained audit log: any tampering is detected. |
| **Open** | Agents can be called through an API, including an OpenAI-compatible one. |

## Where to start

- [Getting started](demarrage.md): one-command install, a first agent in 5 minutes.
- [Concepts](concepts.md): how the pieces fit together.
- [Catalogue](catalogue.md): ready-to-use agents.
