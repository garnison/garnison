# Approbations humaines

```yaml
  tools:
    - ref: messagerie
      actions: [send_message, list_messages]
  approval:
    required_for: [send_message]
    timeout: 30m          # sans réponse : refus
```

Quand l'agent veut envoyer, le run s'arrête et attend :

```bash
gsn approvals                         # demandes, avec les arguments exacts
gsn approve 12 -m "ok"                # l'action part, telle qu'affichée
gsn deny 12 --reason "pas ce soir"    # l'agent reçoit le refus et son motif
```

Ou depuis le tableau de bord (page Approbations, compteur en direct).

## Pourquoi l'agent ne peut pas contourner

La passerelle MCP refuse `send_message` au jeton de l'agent : l'action n'apparaît même pas dans
sa liste d'outils. Quand tu approuves, c'est **Garnison** qui exécute l'appel, avec un jeton d'une
minute réservé à cette action et les arguments que tu as validés. Une demande par appel : même
après une reprise, une action approuvée n'est exécutée qu'une fois.

## Être prévenu

Ajoute un ou plusieurs canaux dans `/opt/garnison/.env`, puis redémarre le serveur
(`docker compose -p garnison up -d server`). Sans canal, rien n'est envoyé.

| Variable | Canal |
|---|---|
| `GARNISON_NOTIFY_TELEGRAM_TOKEN` + `GARNISON_NOTIFY_TELEGRAM_CHAT_ID` | Telegram, avec des **boutons Approuver / Refuser** |
| `GARNISON_NOTIFY_NTFY_URL` (+ `GARNISON_NOTIFY_NTFY_TOKEN`) | [ntfy](https://ntfy.sh), public ou auto-hébergé |
| `GARNISON_NOTIFY_SLACK_WEBHOOK_URL` | Incoming webhook Slack |
| `GARNISON_APPROVAL_WEBHOOK_URL` | POST JSON (`approval.requested`, `approval.decided`), pour n8n et consorts |
| `GARNISON_PUBLIC_URL` | Ajoute un lien vers la page Approbations du tableau de bord |

Chaque message indique l'agent, l'action, ses arguments exacts (secrets connus masqués) et
l'heure d'expiration. `GARNISON_NOTIFY_ARGUMENTS=false` retire les arguments, puisqu'ils passent
par un tiers.

### Décider depuis Telegram

1. Crée un bot avec [@BotFather](https://t.me/BotFather) (`/newbot`) et copie son jeton.
2. Envoie un message à ton bot, puis ouvre
   `https://api.telegram.org/bot<JETON>/getUpdates` et copie `message.chat.id`.
3. Renseigne les deux variables et redémarre le serveur.

Les boutons ne demandent aucune URL publique : le serveur demande lui-même les clics à Telegram
(long polling). Seul le chat configuré peut décider ; dans un groupe,
`GARNISON_NOTIFY_TELEGRAM_USERS` (identifiants séparés par des virgules) restreint à certaines
personnes. Une décision prise dans Telegram est tracée dans l'audit comme
`telegram:<utilisateur>`, et le message est mis à jour quelle que soit l'origine de la décision
(Telegram, tableau de bord, CLI, expiration). `GARNISON_NOTIFY_TELEGRAM_BUTTONS=false` garde les
messages sans boutons.

!!! warning "Un serveur par bot"
    Telegram ne livre les clics qu'à un seul lecteur : ne partage pas un bot entre deux serveurs
    Garnison, ni avec un bot qui utilise un webhook.
