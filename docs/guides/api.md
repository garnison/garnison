# Call an agent through the API

## Client key

```bash
gsn apikey create n8n --agents watch,resumeur-local --rate 10/m --quota 200/d \
    --webhook-allow https://n8n.example.org/ --save ~/.garnison/n8n.env
```

The key (`gsk.…`) and the webhook signing secret are shown only once (or written to the
`--save` file). A client can only target its allowed webhook prefixes.

## Invoke

```bash
curl -X POST https://garnison.example.org/v1/agents/watch/invoke \
  -H "Authorization: Bearer $GARNISON_API_KEY" -H "Content-Type: application/json" \
  -d '{"input": "Quick report", "mode": "async", "webhook": "https://n8n.example.org/webhook/watch"}'
```

- `mode: sync` waits for the result (up to `timeout` seconds, 600 max); otherwise `202` and
  the follow-up address `GET /v1/invocations/{id}`.
- `429` + `Retry-After` beyond the rate or the quota.
- Error messages follow the `Accept-Language` header (`en` or `fr`).

## Webhook

Body: `{"type": "run.finished", "run": {"id", "agent", "status", "output", "error", "usage",
"costEur", …}}`. Header `X-Garnison-Signature: t=<timestamp>,v1=<hmac>`, with
`hmac = HMAC-SHA256(secret, "<t>." + body)`. Six attempts over ~45 minutes on failure.

```python
import hashlib, hmac, time


def valid(signature: str, body: bytes, secret: bytes) -> bool:
    parts = dict(p.split("=", 1) for p in signature.split(","))
    if abs(time.time() - int(parts["t"])) > 300:
        return False
    expected = hmac.new(secret, f"{parts['t']}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(parts["v1"], expected)
```

## OpenAI-compatible

```python
from openai import OpenAI

client = OpenAI(base_url="https://garnison.example.org/v1", api_key=GARNISON_API_KEY)
r = client.chat.completions.create(
    model="agent/watch", messages=[{"role": "user", "content": "Quick report"}]
)
```

Not streamed: the response is the output of the agent's run.
