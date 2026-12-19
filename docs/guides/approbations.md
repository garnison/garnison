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

Add one or more channels to `/opt/garnison/.env`, then restart the server
(`docker compose -p garnison up -d server`). Nothing is sent when no channel is set.

| Variable | Channel |
|---|---|
| `GARNISON_NOTIFY_TELEGRAM_TOKEN` + `GARNISON_NOTIFY_TELEGRAM_CHAT_ID` | Telegram, with **Approve / Deny buttons** |
| `GARNISON_NOTIFY_NTFY_URL` (+ `GARNISON_NOTIFY_NTFY_TOKEN`) | [ntfy](https://ntfy.sh), public or self-hosted |
| `GARNISON_NOTIFY_SLACK_WEBHOOK_URL` | Slack incoming webhook |
| `GARNISON_APPROVAL_WEBHOOK_URL` | JSON POST (`approval.requested`, `approval.decided`), for n8n and the like |
| `GARNISON_PUBLIC_URL` | Adds a link to the dashboard's Approvals page |

Each message shows the agent, the action, its exact arguments (known secrets masked) and the
expiry time. `GARNISON_NOTIFY_ARGUMENTS=false` leaves the arguments out, since they go through
a third party.

### Decide from Telegram

1. Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and copy its token.
2. Send any message to your bot, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `message.chat.id`.
3. Set both variables and restart the server.

The buttons need no public URL: the server asks Telegram for clicks itself (long polling).
Only the configured chat can decide; in a group, `GARNISON_NOTIFY_TELEGRAM_USERS` (comma-separated
user ids) limits who can. A decision taken in Telegram is recorded in the audit as
`telegram:<username>`, and the message is updated whatever the decision comes from (Telegram,
dashboard, CLI, expiry). `GARNISON_NOTIFY_TELEGRAM_BUTTONS=false` keeps the messages without
buttons.

!!! warning "One server per bot"
    Telegram delivers clicks to a single reader: do not share a bot between two Garnison
    servers, or with a bot that uses a webhook.
