# Garnison

**Le plan de contrôle souverain pour agents IA, sans Kubernetes.**

Garnison fait tourner des agents IA sur tes propres machines et contrôle tout ce qu'ils font :
quel modèle ils appellent et pour combien, quels outils ils peuvent utiliser, action par action,
quels secrets servent en leur nom (sans qu'ils les voient jamais), et qui a fait quoi, quand.

```yaml
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: sentinelle
spec:
  model: { provider: anthropic, name: claude-haiku-5-5, secretRef: anthropic-key }
  prompt: { text: "Fais le point sur l'infrastructure chaque matin." }
  tools:
    - ref: prometheus
      actions: [query, alerts]       # tout le reste est refusé
  trigger: { schedule: "0 7 * * *" }
  limits: { maxCostPerDay: 0.50 EUR }
```

```bash
gsn apply -f sentinelle.yaml
```

## Ce que Garnison garantit

| | |
|---|---|
| **Rien n'est permis par défaut** | Un agent n'atteint que les actions d'outils accordées, via une passerelle MCP qui refuse le reste. |
| **Aucune clé dans un agent** | Les clés des modèles et des outils sont chiffrées et injectées par les passerelles, au moment de l'appel. |
| **Budget tenu** | Chaque appel de modèle est compté en euros ; l'agent se met en pause au plafond du jour. |
| **Isolé** | Réseau interne sans sortie, système de fichiers en lecture seule, détection de boucle, arrêt d'urgence. |
| **Humain dans la boucle** | Les actions sensibles attendent ta validation, avec les arguments exacts. |
| **Reprise sans perte** | Un run coupé en pleine tâche repart de son dernier checkpoint. |
| **Traçable** | Journal d'audit en ajout seul, chaîné : toute modification est détectée. |
| **Ouvert** | Les agents s'appellent par API, y compris en compatible OpenAI. |

## Par où commencer

- [Démarrage](demarrage.md) : installation en une commande, premier agent en 5 minutes.
- [Concepts](concepts.md) : comment les pièces s'emboîtent.
- [Catalogue](catalogue.md) : 5 agents prêts à l'emploi.
