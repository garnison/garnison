# Write an agent

```yaml
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: watch
  labels: { team: infra }            # used by selectors
spec:
  model:
    provider: anthropic              # anthropic | openai | ollama | vllm
    name: claude-haiku-5-5
    secretRef: anthropic-key         # gsn secret create anthropic-key
  prompt:
    text: |
      You monitor…
  tools:
    - ref: prometheus
      actions: [query, alerts]
  trigger:
    schedule: "0 7 * * *"            # GARNISON_TIMEZONE time zone
  limits:
    maxCostPerDay: 0.50 EUR
    maxToolCallsPerRun: 25
    timeout: 10m
  checkpoint:
    every: step
```

```bash
gsn validate -f watch.yaml       # errors with the line and a suggested fix
gsn apply -f watch.yaml
gsn run watch -f                 # starts it and follows the action log
gsn describe agent watch         # effective permissions, after policies
```

## Good practices

- **Grant the minimum**: list actions one by one. `gsn describe tool <tool>` shows what the
  server exposes.
- **Cap it**: `maxCostPerDay`; otherwise 1 € per day (GARNISON_DEFAULT_MAX_COST_PER_DAY).
- **Keep `network: restricted`** unless there is a real need; a Policy can enforce it.
- **Require approval** for any action that writes or sends (`approval.required_for`).
- **Testable instructions**: a precise output format, explicit criteria ("RAM > 70%").
- **Instructions language**: the agent answers in the language of its instructions; Garnison's
  own messages to the model follow `GARNISON_LANGUAGE`.

## Local model

```yaml
  model:
    provider: ollama
    name: qwen3.5:4b
    baseUrl: http://host.docker.internal:11434
```

The agent still only calls the model gateway, which reaches Ollama: budget and audit apply
(at zero cost).

## Versions, diff and rollback

Every `apply` that creates or changes an agent records a **revision**: the full manifest,
instructions included, with the date and the author (`admin`, or `mcp:<name>` from an assistant).

```bash
gsn history watch             # revisions and changed fields
gsn diff watch 3 4            # what changed (instructions line by line)
gsn rollback watch --to 3     # go back to the content of revision 3
```

A rollback rewrites nothing: it creates a **new** revision identical to the target one,
recorded in the audit log (`agent.rollback`). In the dashboard, the **Versions** tab of an
agent's page shows the history, a side-by-side comparison and the "Restore" button.
The history survives the deletion of an agent: if it is recreated, numbering continues.
