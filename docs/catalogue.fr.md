# Catalogue d'agents

Des agents prêts à l'emploi, installés en une commande ou en un clic. Chaque template est
un dossier `templates/<nom>/` du dépôt, livré dans l'image du plan de contrôle.

| Template | Fait | Prérequis |
|---|---|---|
| `resumeur-local` | Résume un texte, par API ou tableau de bord. 100 % local. | Ollama |
| `messager-approbation` | Prépare un message qui attend ta validation avant de partir. | clé Anthropic |
| `sentinelle-prometheus` | Point quotidien sur l'infrastructure (RAM, CPU, disques, alertes). | Prometheus, clé Anthropic |
| `veille-gitea` | Point hebdomadaire sur les tickets et demandes de fusion, en lecture seule. | Gitea, jeton lecture, clé Anthropic |
| `courrier` | Trie ta boîte chaque matin, prépare des brouillons ; envoi seulement sur approbation, aucune suppression possible. | boîte IMAP (Gmail : mot de passe d'application), clé Anthropic |
| `lecteur-dossier` | Inventaire hebdomadaire d'un dossier partagé, sans pouvoir y écrire. | un dossier, clé Anthropic |

## Installer

```bash
gsn template list                                   # catalogue, état, secrets manquants
gsn template install resumeur-local
gsn template install veille-gitea --set GITEA_HOST=https://git.example.org
gsn template install ./mon-template --dry-run       # un dossier local, sans rien installer
```

Dans le tableau de bord : **Catalogue**, puis **Installer** sur une fiche. Les réglages
(adresse, dossier, URL, langue des réponses `LANGUAGE`, anglais par défaut) se remplissent
dans la fiche ; les secrets manquants sont signalés
avec la commande qui les crée. Une installation est un `apply` comme un autre : nouvelle
version de l'agent, évènement `template.installed` dans l'audit, et la même installation
relancée ne change rien.

Chaque ressource installée reçoit le label `template: <nom>`. Installer un template dont des
ressources existent déjà sans ce label (un agent homonyme créé à la main) est refusé, sauf si tu
confirmes le remplacement (`--force` en CLI).

Les outils du catalogue ne sont ouverts qu'aux agents portant le label `catalogue: "oui"` : un
bon modèle pour tes propres outils.

## Contribuer un template

Un template, c'est trois fichiers dans `templates/<nom>/` (le dossier porte le nom du template) :

```text
templates/mon-agent/
├── template.yaml     # la fiche
├── manifests.yaml    # les ressources : Agent (au moins un), Tool, Secret, Policy
└── README.md         # ce qu'il fait, prérequis, installation, garde-fous
```

```yaml
# template.yaml
name: mon-agent                      # = nom du dossier
title: "Mon agent"
summary: "Ce qu'il fait, en une phrase."
category: "Infrastructure"
tags: ["lecture seule", "planifié"]
model: anthropic/claude-haiku-5-5
requires:
  secrets: [anthropic-key]           # signalés s'ils manquent à l'installation
  notes:
    - "Ce qu'il faut avoir avant (service, profil compose…)."
params:                              # facultatif
  - name: URL_CIBLE                  # MAJUSCULES ; "{{ URL_CIBLE }}" dans manifests.yaml
    label: "URL à surveiller"
    default: "https://example.org"
    required: true
```

Pour la version anglaise (tableau de bord et CLI en anglais), ajoute à `template.yaml` un bloc
`en:` (`title`, `summary`, `category`, `tags`, `notes`, et `params` : nom du réglage → libellé),
et un `README.en.md` à côté du `README.md`.

Dans `manifests.yaml`, un réglage s'écrit toujours **entre guillemets doubles** :
`url: "{{ URL_CIBLE }}"`. La valeur est échappée à l'insertion.

Règles :

- tout est refusé par défaut : n'accorde que les actions utiles, en lecture seule si possible ;
- toute action qui écrit, envoie ou supprime passe par `approval.required_for` ;
- un plafond `limits.maxCostPerDay` raisonnable ;
- aucun secret en clair : un `Secret` avec `source.store: true`, la valeur se donne par
  `gsn secret create` ;
- les outils s'ouvrent par label (`allowedAgents.selector`), pas à tous.

Avant la demande de fusion :

```bash
gsn template check templates/mon-agent       # fiche, README, réglages, manifestes
gsn template install ./templates/mon-agent --dry-run
```

La CI lance `gsn template check templates/` sur chaque demande de fusion : un template
invalide ne passe pas.
