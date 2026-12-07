<div align="center">

# Garnison

**Le plan de contrôle souverain pour agents IA, sans Kubernetes.**

[English](README.md) · **Français**

![No Kubernetes required](https://img.shields.io/badge/Kubernetes-non%20requis-8a3b2e)
![Licence AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-2d5f8a)
![Auto-hébergé](https://img.shields.io/badge/h%C3%A9bergement-chez%20toi-2a7146)
[![CI](/yao/garnison/actions/workflows/ci.yml/badge.svg)](/yao/garnison/actions)

![Garnison en 15 secondes : installer un agent, discuter avec lui, refuser une action, rejouer la session](docs/assets/garnison-demo.gif)

</div>

**[Voir la démo de 2 minutes](docs/assets/garnison-demo-2min.mp4)** (en anglais) : installer un agent, discuter, approuver ou refuser, carte, rejeu, bancs d'essai, audit, page de statut.

## Pourquoi Garnison

1. Tes agents IA ont des clés, des outils et un budget : il leur faut un chef de poste, pas un cluster.
2. Une machine avec Docker suffit : `./install.sh`, deux minutes, et chaque agent tourne dans son conteneur.
3. Tout est refusé par défaut ; chaque outil MCP s'ouvre action par action, chaque euro est plafonné.
4. Les actions sensibles attendent ton accord, depuis le tableau de bord ou ton téléphone.
5. Un journal d'audit chaîné répond à « qui a fait quoi, quand, pour combien », et tout se rejoue.

## Comparatif

|  | **Garnison** | **Kubernetes + Kagent** | **Scripts maison** |
|---|---|---|---|
| Il te faut | une machine avec Docker | un cluster Kubernetes | Python et cron |
| Installer | `./install.sh`, ~2 min | Helm et CRDs sur le cluster | rien, puis tout le reste |
| Déclarer un agent | YAML `garnison.dev/v1`, `gsn apply` ou un clic dans le catalogue | CRDs (`Agent`, `AgentTemplate`, `RemoteMCPServer`) | du code |
| Droits sur les outils MCP | refus par défaut, action par action, imposé par la passerelle | liste d'outils par serveur (pas sur le harness Claude) | à coder |
| Budget par agent | plafond en euros par jour, pause automatique | absent de la doc consultée | à coder |
| Approbation humaine | par action, dans le tableau de bord ou la CLI | par serveur MCP (`requireApproval`), via un client A2A | à coder |
| Audit | journal chaîné et vérifiable, rejeu pas à pas | traces OpenTelemetry (« pas un journal de conformité ») | des logs |
| Secrets | chiffrés, jamais dans le conteneur de l'agent | Secrets Kubernetes, injectés par la passerelle de sortie | variables d'environnement |
| Modèle local de secours | bascule automatique vers Ollama, retour au modèle principal | absent de la doc consultée | à coder |
| Licence | AGPL-3.0 | Apache-2.0 | la tienne |

Kagent : d'après sa documentation 1.0 (novembre 2026). Une erreur ? Une demande de fusion suffit.
Si tu as déjà un cluster et une équipe plateforme, Kagent est un bon choix. Garnison vise
l'autre cas : une machine, une personne, et l'envie de dormir tranquille.

## Démarrer

```bash
sudo ./install.sh                      # Docker installé si besoin, secrets générés
gsn template install resumeur-local    # un premier agent, 100 % local (Ollama)
gsn invoke resumeur-local "Résume : …"
```

Puis le tableau de bord : `http://<machine>:8740/ui` (jeton : `sudo cat /opt/garnison/admin-token`).

Un agent, c'est un fichier :

```yaml
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: sentinelle
spec:
  model: { provider: anthropic, name: claude-haiku-5-5, secretRef: anthropic-key, fallback: [ollama/qwen2.5:3b] }
  prompt: { text: "Chaque matin, un point sur l'infrastructure : RAS ou ATTENTION, 10 lignes." }
  tools:
    - ref: prometheus
      actions: [query, alerts, targets]      # tout le reste est refusé
  trigger: { schedule: "0 7 * * *" }
  limits: { maxCostPerDay: 0.50 EUR }
```

```bash
gsn apply -f sentinelle.yaml && gsn run sentinelle -f
```

## Ce qu'il y a dedans

- **Isolation** : un conteneur par agent, `cap_drop: ALL`, réseau interne sans sortie.
- **Passerelles** : modèles (clés, coût, plafonds, modèle de secours) et MCP
  ([agentgateway](https://agentgateway.dev) : jeton court, actions accordées seulement).
- **Gouvernance** : policies par labels, score de risque A à F, approbations humaines,
  arrêt d'urgence, versions des agents avec diff et retour arrière.
- **Exploitation** : checkpoints et reprise, planification sans cron, page de statut publique,
  agents appelables comme une API (compatible OpenAI), serveur MCP pour piloter Garnison depuis Claude.
- **Tableau de bord** : chat en direct, carte des accès (2D et 3D), rejeu des sessions, bancs
  d'essai de modèles, catalogue d'agents, thèmes. Utilisable au téléphone.

## Catalogue

Six agents prêts à l'emploi dans [`templates/`](templates/) : résumeur local, sentinelle
Prometheus, messager avec approbation, courrier du matin, veille Gitea, lecteur de dossier.
`gsn template list`, ou **Catalogue** dans le tableau de bord. Proposer le tien :
[Contribuer un template](docs/catalogue.fr.md#contribuer-un-template).

## Documentation

`mkdocs serve`, ou le dossier [`docs/`](docs/) : démarrage, concepts, guides (agents, outils,
secrets, policies, approbations, modèles, API, tableau de bord), référence YAML, CLI et API.

## Structure

| Dossier | Rôle |
|---|---|
| `core/` | Modèle de ressources et plan de contrôle (`garnison-core`) |
| `cli/` | CLI `garnison` / `gsn` |
| `runtime/` | Image d'agent : worker, boucle de modèle, outils MCP |
| `web/` | Tableau de bord (React) |
| `mcp-servers/` | Serveurs MCP fournis (Prometheus, mail, messagerie, pont stdio) |
| `templates/` | Catalogue d'agents |
| `examples/` | Manifestes d'exemple |

## Développement

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e "core[server,dev]" -e cli
export TEST_DATABASE_URL=postgresql+psycopg://garnison:garnison@localhost:5432/garnison_test
ruff check . && ruff format --check . && pytest
gsn template check templates/
docker build -t garnison:dev .
```

## Nouveautés

[CHANGELOG.md](CHANGELOG.md) (en anglais).

## Licence

AGPL-3.0-or-later. Voir [LICENSE](LICENSE).
