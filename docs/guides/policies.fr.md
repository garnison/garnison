# Policies

Une Policy impose des règles à un groupe d'agents, quel que soit leur manifeste. La plus
restrictive l'emporte.

```yaml
apiVersion: garnison.dev/v1
kind: Policy
metadata:
  name: garde-fous-prod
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

`gsn describe agent <nom>` affiche les droits **effectifs**, policies appliquées.
