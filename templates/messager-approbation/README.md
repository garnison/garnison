# Messager avec approbation

Prépare un message qui ne part qu'après ta validation : la passerelle refuse l'envoi à l'agent seul.

## Ce qu'il fait

Prépare un message, qui ne part qu'après ta validation (tableau de bord ou
gsn approve). L'agent ne peut pas envoyer seul : la passerelle refuse l'action à son jeton.

## Prérequis

- le secret `anthropic-key` (`gsn secret create anthropic-key`) ;

## Installer

```bash
gsn secret create anthropic-key
gsn template install messager-approbation
gsn run messager   puis   gsn approve <id>
```

Ou, dans le tableau de bord : **Catalogue** → Messager avec approbation → **Installer**.

## Réglages

| Réglage | Rôle | Défaut |
|---|---|---|
| `LANGUAGE` | Langue des réponses | `English` |

## Garde-fous

Modèle : `anthropic/claude-haiku-5-5`. Les droits, le budget et les approbations sont dans `manifests.yaml` : tout ce qui n'y est pas accordé est refusé par la passerelle.
