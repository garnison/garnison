# Résumeur 100 % local

Résume un texte sur ta machine avec Ollama : aucune clé, aucun outil, rien ne sort.

## Ce qu'il fait

Aucun appel hors de ta machine, aucune clé, aucun outil.
Appelé par API (n8n, scripts) ou par le tableau de bord : « résume ce texte ».

## Prérequis

- Ollama joignable par la passerelle modèles, avec le modèle téléchargé (`ollama pull qwen3.5:4b`).

## Installer

```bash
gsn template install resumeur-local     # --set OLLAMA_URL=http://ollama:11434 --set MODELE=qwen2.5:3b
gsn invoke resumeur-local "Résume en 3 points : …"
```

Ou, dans le tableau de bord : **Catalogue** → Résumeur 100 % local → **Installer**.

## Réglages

| Réglage | Rôle | Défaut |
|---|---|---|
| `LANGUAGE` | Langue des réponses | `English` |
| `MODELE` | Modèle Ollama | `qwen3.5:4b` |
| `OLLAMA_URL` | Adresse d'Ollama vue par la passerelle | `http://host.docker.internal:11434` |

## Garde-fous

Modèle : `ollama/qwen3.5:4b`. Les droits, le budget et les approbations sont dans `manifests.yaml` : tout ce qui n'y est pas accordé est refusé par la passerelle.
