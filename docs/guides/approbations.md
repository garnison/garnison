# Human approvals

```yaml
  tools:
    - ref: messagerie
      actions: [send_message, list_messages]
  approval:
    required_for: [send_message]
    timeout: 30m          # no answer: denied
```

When the agent wants to send, the run stops and waits:

```bash
gsn approvals                         # requests, with the exact arguments
gsn approve 12 -m "ok"                # the action goes out, as shown
gsn deny 12 --reason "not tonight"    # the agent receives the denial and its reason
```

Or from the dashboard (Approvals page, live counter).

## Why the agent cannot get around it

The MCP gateway denies `send_message` to the agent's token: the action does not even appear in
its tool list. When you approve, **Garnison** executes the call, with a one-minute token
reserved for that action and the arguments you approved. One request per call: even after a
resume, an approved action is executed only once.

## Get notified

`GARNISON_APPROVAL_WEBHOOK_URL`: a JSON POST for every request (for example to n8n, which
relays it to Telegram or Slack).
