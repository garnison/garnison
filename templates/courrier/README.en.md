# Morning mail

Sorts your mailbox every morning and drafts replies; nothing is sent without your approval, nothing is deleted.

## What it does

Every morning, your mailbox sorted, reply drafts ready, and nothing sent without your approval. No deletion possible (the MCP server has none).

## Prerequisites

- the `anthropic-key` secret (`gsn secret create anthropic-key`);
- the `mail-motdepasse` secret (`gsn secret create mail-motdepasse`);
- Gmail: 2-step verification, then an app password to put in the `mail-motdepasse` secret.

## Install

```bash
gsn secret create anthropic-key
gsn secret create mail-motdepasse
gsn template install courrier --set MAIL_USER=…
gsn run courrier -f
```

Or, in the dashboard: **Catalogue** → Morning mail → **Install**.

## Settings

| Setting | Role | Default |
|---|---|---|
| `LANGUAGE` | Answer language | `English` |
| `MAIL_USER` | Mailbox address | `toi@gmail.com` |
| `IMAP_HOST` | IMAP server | `imap.gmail.com` |
| `SMTP_HOST` | SMTP server | `smtp.gmail.com` |
| `SMTP_PORT` | SMTP port | `465` |
| `SMTP_SECURITY` | SMTP security (ssl or starttls) | `ssl` |

## Guardrails

Model: `anthropic/claude-haiku-5-5`. Permissions, budget and approvals are in `manifests.yaml`: anything not granted there is denied by the gateway.
