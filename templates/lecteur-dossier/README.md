# Lecteur de dossier

L'inventaire hebdomadaire d'un dossier partagé (nouveautés, doublons, gros fichiers), sans jamais y écrire.

## Ce qu'il fait

L'inventaire hebdomadaire d'un dossier partagé (nouveaux fichiers,
doublons probables, fichiers volumineux), sans jamais pouvoir y écrire.

## Prérequis

- le secret `anthropic-key` (`gsn secret create anthropic-key`) ;
- Le dossier est monté en lecture seule dans le serveur MCP « filesystem ».

## Installer

```bash
gsn secret create anthropic-key
gsn template install lecteur-dossier --set DOSSIER=…
gsn run lecteur-dossier -f
```

Ou, dans le tableau de bord : **Catalogue** → Lecteur de dossier → **Installer**.

## Réglages

| Réglage | Rôle | Défaut |
|---|---|---|
| `LANGUAGE` | Langue des réponses | `English` |
| `DOSSIER` | Dossier de la machine à inventorier | `/srv/partage` |

## Garde-fous

Modèle : `anthropic/claude-haiku-5-5`. Les droits, le budget et les approbations sont dans `manifests.yaml` : tout ce qui n'y est pas accordé est refusé par la passerelle.
