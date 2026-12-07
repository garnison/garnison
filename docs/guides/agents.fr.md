# Écrire un agent

```yaml
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: veille
  labels: { equipe: infra }          # utilisés par les sélecteurs
spec:
  model:
    provider: anthropic              # anthropic | openai | ollama | vllm
    name: claude-haiku-5-5
    secretRef: anthropic-key         # gsn secret create anthropic-key
  prompt:
    text: |
      Tu surveilles…
  tools:
    - ref: prometheus
      actions: [query, alerts]
  trigger:
    schedule: "0 7 * * *"            # fuseau GARNISON_TIMEZONE
  limits:
    maxCostPerDay: 0.50 EUR
    maxToolCallsPerRun: 25
    timeout: 10m
  checkpoint:
    every: step
```

```bash
gsn validate -f veille.yaml      # erreurs avec ligne et correction proposée
gsn apply -f veille.yaml
gsn run veille -f                # lance et suit le fil des actions
gsn describe agent veille        # droits effectifs, après policies
```

## Bonnes pratiques

- **Accorde le minimum** : listez les actions une par une. `gsn describe tool <outil>` montre ce
  que le serveur expose.
- **Plafonne** : `maxCostPerDay` ; à défaut, 1 € par jour (GARNISON_DEFAULT_MAX_COST_PER_DAY).
- **Garde `network: restricted`** sauf besoin réel ; une Policy peut l'imposer.
- **Demande une approbation** pour toute action qui écrit ou envoie (`approval.required_for`).
- **Consignes testables** : format de sortie précis, critères explicites (« RAM > 70 % »).

## Modèle local

```yaml
  model:
    provider: ollama
    name: qwen3.5:4b
    baseUrl: http://host.docker.internal:11434
```

L'agent n'appelle toujours que la passerelle modèles, qui joint Ollama : budget et audit
s'appliquent (coût nul).

## Versions, diff et retour arrière

Chaque `apply` qui crée ou modifie un agent enregistre une **révision** : le manifeste complet,
consignes comprises, avec la date et l'auteur (`admin`, ou `mcp:<nom>` depuis un assistant).

```bash
gsn history veille            # révisions et champs modifiés
gsn diff veille 3 4           # ce qui a changé (consignes ligne par ligne)
gsn rollback veille --to 3    # revient au contenu de la révision 3
```

Le retour arrière ne réécrit rien : il crée une **nouvelle** révision identique à la révision
visée, tracée dans l'audit (`agent.rollback`). Dans le tableau de bord, l'onglet **Versions** de
la fiche d'un agent montre l'historique, la comparaison côte à côte et le bouton « Revenir à ».
L'historique survit à la suppression d'un agent : s'il est recréé, la numérotation continue.
