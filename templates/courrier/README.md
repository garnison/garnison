# Courrier du matin

Trie ta boîte mail chaque matin et prépare des brouillons ; rien ne part sans ton accord, rien ne se supprime.

## Ce qu'il fait

Chaque matin, le tri de ta boîte mail, des brouillons de réponse prêts, et rien
d'envoyé sans ton accord. Aucune suppression possible (le serveur MCP n'en a pas).

## Prérequis

- le secret `anthropic-key` (`gsn secret create anthropic-key`) ;
- le secret `mail-motdepasse` (`gsn secret create mail-motdepasse`) ;
- Gmail : validation en deux étapes, puis un mot de passe d'application à mettre dans le secret `mail-motdepasse`.

## Installer

```bash
gsn secret create anthropic-key
gsn secret create mail-motdepasse
gsn template install courrier --set MAIL_USER=…
gsn run courrier -f
```

Ou, dans le tableau de bord : **Catalogue** → Courrier du matin → **Installer**.

## Réglages

| Réglage | Rôle | Défaut |
|---|---|---|
| `LANGUAGE` | Langue des réponses | `English` |
| `MAIL_USER` | Adresse de la boîte | `toi@gmail.com` |
| `IMAP_HOST` | Serveur IMAP | `imap.gmail.com` |
| `SMTP_HOST` | Serveur SMTP | `smtp.gmail.com` |
| `SMTP_PORT` | Port SMTP | `465` |
| `SMTP_SECURITY` | Sécurité SMTP (ssl ou starttls) | `ssl` |

## Garde-fous

Modèle : `anthropic/claude-haiku-5-5`. Les droits, le budget et les approbations sont dans `manifests.yaml` : tout ce qui n'y est pas accordé est refusé par la passerelle.
