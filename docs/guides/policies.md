# Policies

A Policy enforces rules on a group of agents, whatever their manifest says. The most
restrictive one wins.

```yaml
apiVersion: garnison.dev/v1
kind: Policy
metadata:
  name: prod-guardrails
spec:
  selector: { env: prod }
  models:
    allow: ["anthropic/claude-*"]
  tools:
    deny:
      - { ref: gitea, actions: [delete_file, create_release] }
  network: [restricted, none]
  limits:
    maxCostPerDay: 2 EUR
```

`gsn describe agent <name>` shows the **effective** permissions, with policies applied.
