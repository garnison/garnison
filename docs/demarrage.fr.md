# Démarrage

## Prérequis

- Un serveur Linux (x86_64 ou arm64), 2 Go de RAM conseillés, 10 Go de disque.
- Docker et Docker Compose v2 : installés par le script s'ils manquent (Debian, Ubuntu…).

## Installation

```bash
curl -fsSL https://garnison.dev/install.sh -o install.sh
sudo bash install.sh
```

Le script, idempotent :

1. vérifie les prérequis (et installe Docker si besoin, après confirmation) ;
2. crée `/opt/garnison` avec `compose.yaml`, un `.env` aux secrets aléatoires (mode 600) ;
3. crée les réseaux (`garnison-restricted` est interne : aucune sortie) ;
4. télécharge les images et démarre la base, l'API, le réconciliateur et les deux passerelles ;
5. installe la commande `gsn`.

Compte environ 2 minutes sur une machine neuve.

!!! tip "Options utiles"
    `--listen 100.x.y.z` (adresse d'écoute de l'API, défaut `127.0.0.1`), `--dir`, `--yes`.

## Accéder au tableau de bord

L'API écoute sur `127.0.0.1:8740` par défaut, volontairement. Trois façons d'y accéder :

=== "Tunnel SSH"
    ```bash
    ssh -L 8740:127.0.0.1:8740 mon-serveur
    # puis http://localhost:8740/ui
    ```
=== "Tailscale"
    ```bash
    sudo tailscale serve --bg --https=443 http://127.0.0.1:8740
    # puis https://<machine>.<tailnet>.ts.net/ui
    ```
=== "Reverse proxy HTTPS"
    Pointe Caddy, Nginx ou Nginx Proxy Manager vers `127.0.0.1:8740`, en HTTPS uniquement.

Connexion avec le jeton admin : `sudo cat /opt/garnison/admin-token`.

## Premier agent

Sans aucune clé, avec un modèle local (Ollama) :

```bash
gsn template install resumeur-local
gsn invoke resumeur-local "Résume : Garnison contrôle les agents IA…"
```

Avec Claude :

```bash
gsn secret create anthropic-key          # saisie masquée
gsn template install messager-approbation
gsn run messager
gsn approvals                            # le message attend ta validation
gsn approve 1
```

## Et ensuite

- [Écrire un agent](guides/agents.md)
- [Sauvegarder](exploitation.md#sauvegarde) : la clé maître protège tes secrets.
