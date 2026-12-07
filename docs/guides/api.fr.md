# Appeler un agent par API

## Clé client

```bash
gsn apikey create n8n --agents veille,resumeur-local --rate 10/m --quota 200/d \
    --webhook-allow https://n8n.example.org/ --save ~/.garnison/n8n.env
```

La clé (`gsk.…`) et le secret de signature des webhooks ne sont affichés qu'une fois (ou écrits
dans le fichier `--save`). Un client ne peut viser que ses préfixes de webhook autorisés.

## Invoquer

```bash
curl -X POST https://garnison.example.org/v1/agents/veille/invoke \
  -H "Authorization: Bearer $GARNISON_API_KEY" -H "Content-Type: application/json" \
  -d '{"input": "Point rapide", "mode": "async", "webhook": "https://n8n.example.org/webhook/veille"}'
```

- `mode: sync` attend le résultat (jusqu'à `timeout` secondes, 600 au plus) ; sinon `202` et
  l'adresse de suivi `GET /v1/invocations/{id}`.
- `429` + `Retry-After` au-delà du débit ou du quota.

## Webhook

Corps : `{"type": "run.finished", "run": {"id", "agent", "status", "output", "error", "usage",
"costEur", …}}`. En-tête `X-Garnison-Signature: t=<horodatage>,v1=<hmac>`, avec
`hmac = HMAC-SHA256(secret, "<t>." + corps)`. Six tentatives sur ~45 minutes en cas d'échec.

```python
import hashlib, hmac, time


def valide(signature: str, corps: bytes, secret: bytes) -> bool:
    parts = dict(p.split("=", 1) for p in signature.split(","))
    if abs(time.time() - int(parts["t"])) > 300:
        return False
    attendu = hmac.new(secret, f"{parts['t']}.".encode() + corps, hashlib.sha256).hexdigest()
    return hmac.compare_digest(parts["v1"], attendu)
```

## Compatible OpenAI

```python
from openai import OpenAI

client = OpenAI(base_url="https://garnison.example.org/v1", api_key=GARNISON_API_KEY)
r = client.chat.completions.create(
    model="agent/veille", messages=[{"role": "user", "content": "Point rapide"}]
)
```

Non streamé : la réponse est la sortie du run de l'agent.
