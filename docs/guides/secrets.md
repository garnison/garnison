# Secrets

```bash
gsn secret create anthropic-key        # hidden input (or --stdin, --from-env VAR)
gsn secret rotate anthropic-key        # applied immediately, without a restart
gsn secret list                        # source, version, rotation — never the value
```

- Values are encrypted in the database (AES-256-GCM) with a **master key** generated at first
  start. **Back it up** (`install.sh backup`): without it, secrets are lost.
- Only the gateways decrypt, at call time. No agent container ever sees a key.
- Known values and key shapes (`sk-ant-…`, `Bearer …`, JWT) are masked in run events and
  results.
- A manifest never contains a value: `value:` is refused by validation.

```yaml
apiVersion: garnison.dev/v1
kind: Secret
metadata:
  name: gitea-token
spec:
  source:
    store: true      # or env: VARIABLE, file: /path
```
