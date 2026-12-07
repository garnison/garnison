# Getting started

## Requirements

- A Linux server (x86_64 or arm64), 2 GB of RAM recommended, 10 GB of disk.
- Docker and Docker Compose v2: installed by the script if missing (Debian, Ubuntu…).

## Install

```bash
curl -fsSL https://garnison.dev/install.sh -o install.sh
sudo bash install.sh
```

The script is idempotent. It:

1. checks the requirements (and installs Docker if needed, after confirmation);
2. creates `/opt/garnison` with `compose.yaml` and a `.env` holding random secrets (mode 600);
3. creates the networks (`garnison-restricted` is internal: no egress);
4. pulls the images and starts the database, the API, the reconciler and both gateways;
5. installs the `gsn` command.

It takes about 2 minutes on a fresh machine. Messages are in English, or in French if the
system language is French (`GARNISON_LANGUAGE` in `.env`).

!!! tip "Useful options"
    `--listen 100.x.y.z` (API listen address, default `127.0.0.1`), `--dir`, `--yes`.

## Reach the dashboard

The API listens on `127.0.0.1:8740` by default, on purpose. Three ways to reach it:

=== "SSH tunnel"
    ```bash
    ssh -L 8740:127.0.0.1:8740 my-server
    # then http://localhost:8740/ui
    ```
=== "Tailscale"
    ```bash
    sudo tailscale serve --bg --https=443 http://127.0.0.1:8740
    # then https://<machine>.<tailnet>.ts.net/ui
    ```
=== "HTTPS reverse proxy"
    Point Caddy, Nginx or Nginx Proxy Manager at `127.0.0.1:8740`, over HTTPS only.

Sign in with the admin token: `sudo cat /opt/garnison/admin-token`. The dashboard follows
your browser's language (English or French); change it under **Language** in the menu.

## First agent

Without any key, with a local model (Ollama):

```bash
gsn template install resumeur-local
gsn invoke resumeur-local "Summarize: Garnison controls AI agents…"
```

With Claude:

```bash
gsn secret create anthropic-key          # hidden input
gsn template install messager-approbation
gsn run messager
gsn approvals                            # the message waits for your approval
gsn approve 1
```

## Next

- [Write an agent](guides/agents.md)
- [Back up](exploitation.md#backup): the master key protects your secrets.
