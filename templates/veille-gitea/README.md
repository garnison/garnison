# Veille Gitea

Chaque lundi, le point sur les tickets et demandes de fusion ouverts de ton Gitea, en lecture seule.

## Ce qu'il fait

Chaque lundi, le point sur les tickets et demandes de fusion ouverts,
en lecture seule (le serveur MCP Gitea officiel est lancé avec -r).

## Prérequis

- le secret `anthropic-key` (`gsn secret create anthropic-key`) ;
- le secret `gitea-token` (`gsn secret create gitea-token`) ;
- Un jeton Gitea en lecture seule (read:repository, read:issue, read:user) dans le secret `gitea-token`.

## Installer

```bash
gsn secret create anthropic-key
gsn secret create gitea-token
gsn template install veille-gitea --set GITEA_HOST=…
gsn run veille-gitea -f
```

Ou, dans le tableau de bord : **Catalogue** → Veille Gitea → **Installer**.

## Réglages

| Réglage | Rôle | Défaut |
|---|---|---|
| `LANGUAGE` | Langue des réponses | `English` |
| `GITEA_HOST` | URL de ton Gitea | `https://gitea.example.org` |

## Garde-fous

Modèle : `anthropic/claude-haiku-5-5`. Les droits, le budget et les approbations sont dans `manifests.yaml` : tout ce qui n'y est pas accordé est refusé par la passerelle.
