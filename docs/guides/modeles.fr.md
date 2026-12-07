# Modèles : secours, changement, banc d'essai

Un agent déclare un modèle principal. La passerelle modèles est seule à appeler les
fournisseurs : c'est elle qui bascule, traduit et compte. Le runtime de l'agent parle toujours
le format de son fournisseur déclaré et ne voit aucune différence.

## Secours automatique

```yaml
spec:
  model:
    provider: anthropic
    name: claude-haiku-5-5
    secretRef: anthropic-key
    fallback:
      - ollama/qwen2.5:3b          # forme courte : fournisseur/modèle
      - provider: openai           # forme complète, avec sa clé
        name: gpt-5-mini
        secretRef: openai-key
    fallbackRetryAfter: 600        # secondes avant de réessayer le principal (défaut 300)
```

**Quand la passerelle bascule :**

- le fournisseur est injoignable ou ne répond pas dans le délai (`GARNISON_FALLBACK_TIMEOUT_S`,
  120 s par défaut, appliqué seulement quand un secours existe) ;
- il refuse la clé (401, 403), ne connaît pas le modèle (404), est saturé (429, 529) ou en
  panne (5xx) ;
- le **budget du jour** est atteint et un secours **gratuit** existe (Ollama, vLLM) : l'agent
  continue sur le local au lieu d'être mis en pause.

Une requête invalide (400, 413, 422) échouerait aussi ailleurs : pas de bascule.

**Ce qui se passe :** l'appel est rejoué sur le secours dans la même requête. Tout l'historique
est traduit (Anthropic ↔ OpenAI : messages, appels d'outils, résultats), le run continue sans
interruption. L'audit note `model.fallback` (de quoi vers quoi, et pourquoi). Le coût est compté
au tarif du modèle réellement utilisé. Le tableau de bord affiche un badge **⤵ secours** sur
l'agent.

**Retour au principal :** la passerelle reste sur le secours pendant `fallbackRetryAfter`, puis
réessaie le principal. S'il répond, l'audit note `model.recovered` et le badge disparaît. Sinon,
nouvelle bascule.

Les policies s'appliquent aux secours : un secours refusé par `models.allow` est ignoré.

!!! warning "Un modèle local sur un petit processeur est lent"
    Sur un i5 de portable, `qwen2.5:3b` a mis 3 min 30 à relire l'historique d'un run de
    surveillance (6 appels d'outils). Le secours garde l'agent en vie, il ne remplace pas le
    principal en vitesse ni en qualité. Prévois un `limits.timeout` qui laisse cette marge.

### Ollama fourni avec Garnison

Le fichier compose contient un service `ollama` optionnel, joignable par la passerelle modèles
seulement (jamais par un agent) :

```bash
# .env
COMPOSE_PROFILES=ollama          # ajouter aux profils existants, séparés par des virgules

docker compose up -d ollama
docker compose exec ollama ollama pull qwen2.5:3b
```

L'URL par défaut d'un modèle `ollama` est `http://ollama:11434` : rien d'autre à configurer.
Mémoire maximale : `OLLAMA_MEM_LIMIT` (4 Go par défaut). Modèle gardé en mémoire 15 min après
le dernier appel (`OLLAMA_KEEP_ALIVE`). Un Ollama déjà installé sur la machine reste
utilisable avec `baseUrl: http://host.docker.internal:11434`.

## Changer de modèle sans redéployer

```bash
gsn set model veille ollama/qwen2.5:3b              # dès le prochain appel au modèle
gsn set model veille anthropic/claude-sonnet-5-5    # clé reprise du même fournisseur
gsn set model veille openai/gpt-5-mini --secret openai-key
gsn set model veille --reset                        # retour au modèle du manifeste
```

Le conteneur de l'agent n'est pas recréé et un `apply` n'efface pas le remplacement : il est
gardé à part du manifeste. `gsn get agents` affiche le modèle effectif, le tableau de bord
indique « au lieu de … ». Sans `--secret`, la clé est reprise du modèle principal ou d'un
secours du même fournisseur ; un fournisseur cloud sans clé connue est refusé. Les policies
(`models.allow`) s'appliquent. Chaque changement est tracé (`agent.model_set`).

**Dans le chat**, le sélecteur **Modèle** change le modèle de la conversation seulement, au
message suivant. L'historique, appels d'outils compris, est traduit pour le nouveau
fournisseur : la conversation continue sans perdre le fil. L'en-tête du chat montre le coût
par modèle, et chaque tour indique le modèle qui a répondu.

Ordre de priorité : modèle imposé au run (conversation, banc d'essai) → `gsn set model` →
manifeste. Les secours du manifeste restent valables dans tous les cas.

## Banc d'essai : quel modèle fait le travail, pour combien

```yaml
# tache.yaml
name: cibles-prometheus
input: Combien de cibles Prometheus sont up ? Donne leur nombre et leurs noms.
expect:                       # facultatif : sans attente, réussir = finir sans erreur
  contains: [alertmanager, cadvisor, node-exporter]   # sans tenir compte de la casse
  notContains: [erreur]
  regex: '\b4\b'
  maxToolCalls: 4
```

```bash
gsn bench sentinelle --models anthropic/claude-haiku-5-5,anthropic/claude-sonnet-5-5,ollama/qwen2.5:3b \
  --task tache.yaml --json resultats.json
```

```text
MODÈLE                          RÉSULTAT   COÛT       LATENCE   TOKENS   OUTILS   DÉTAIL
★ anthropic/claude-haiku-5-5    réussi     0,0003 €   1,9 s     3142     1
  anthropic/claude-sonnet-5-5   réussi     0,0063 €   5,0 s     3086     1
  ollama/qwen2.5:3b             échec      0,0000 €   13,8 s    1742     1        motif `\b4\b` introuvable

Le moins cher qui réussit : anthropic/claude-haiku-5-5
```

Un run par modèle (déclenchement `bench`), l'un après l'autre, sous les règles de l'agent :
mêmes outils, policies, approbations et budget. Le verdict désigne le moins cher qui réussit
(à coût égal, le plus rapide). Le tableau de bord (**Bancs d'essai**) lance un banc, suit sa
progression, compare les résultats et les exporte en JSON.

!!! tip "Le verdict ne vaut que ce que valent les attentes"
    Sans le `regex`, le même banc désignait `qwen2.5:3b`. Il nommait bien les quatre cibles,
    mais annonçait « 5 cibles up ». Vérifie toi-même une bonne réponse, puis écris des
    attentes qui la distinguent d'une réponse fausse.
