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

`GARNISON_APPROVAL_WEBHOOK_URL` : un POST JSON à chaque demande (par exemple vers n8n, qui relaie
sur Telegram ou Slack).
