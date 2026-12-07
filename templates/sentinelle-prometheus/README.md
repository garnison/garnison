# Sentinelle Prometheus

Chaque matin, un point sur tes serveurs à partir de Prometheus : RAS ou ATTENTION, en 10 lignes.

## Ce qu'il fait

Un point quotidien sur ton infrastructure à partir de Prometheus, en lecture seule.

## Prérequis

- le secret `anthropic-key` (`gsn secret create anthropic-key`) ;
- Le serveur MCP Prometheus démarré : `COMPOSE_PROFILES=prometheus` et `PROMETHEUS_URL` dans `.env`, puis `./install.sh`.

## Installer

```bash
gsn secret create anthropic-key
gsn template install sentinelle-prometheus
gsn run sentinelle -f
```

Ou, dans le tableau de bord : **Catalogue** → Sentinelle Prometheus → **Installer**.

## Réglages

| Réglage | Rôle | Défaut |
|---|---|---|
| `LANGUAGE` | Langue des réponses | `English` |

## Garde-fous

Modèle : `anthropic/claude-haiku-5-5`. Les droits, le budget et les approbations sont dans `manifests.yaml` : tout ce qui n'y est pas accordé est refusé par la passerelle.
