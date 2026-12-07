# Agent catalogue

Ready-to-use agents, installed with one command or one click. Each template is a
`templates/<name>/` folder of the repository, shipped inside the control plane image.

| Template | Does | Requires |
|---|---|---|
| `resumeur-local` | Summarizes a text, through the API or the dashboard. 100% local. | Ollama |
| `messager-approbation` | Drafts a message that waits for your approval before it goes out. | Anthropic key |
| `sentinelle-prometheus` | Daily infrastructure report (RAM, CPU, disks, alerts). | Prometheus, Anthropic key |
| `veille-gitea` | Weekly report on issues and pull requests, read-only. | Gitea, read token, Anthropic key |
| `courrier` | Sorts your mailbox every morning and drafts replies; sending only with approval, no deletion possible. | IMAP mailbox (Gmail: app password), Anthropic key |
| `lecteur-dossier` | Weekly inventory of a shared folder, with no way of writing to it. | a folder, Anthropic key |

## Install

```bash
gsn template list                                   # catalogue, state, missing secrets
gsn template install resumeur-local
gsn template install veille-gitea --set GITEA_HOST=https://git.example.org
gsn template install ./my-template --dry-run        # a local folder, installs nothing
```

In the dashboard: **Catalogue**, then **Install** on a card. Settings (address, folder, URL, answer
`LANGUAGE`, English by default) are filled in on the card; missing secrets are flagged with the command that creates them.
An installation is an `apply` like any other: a new agent version, a `template.installed`
event in the audit log, and running the same installation again changes nothing.

Each installed resource gets the `template: <name>` label. Installing a template whose
resources already exist without that label (an agent you created yourself with the same name)
is refused, unless you confirm the replacement (`--force` in the CLI).

Catalogue tools are only open to agents with the `catalogue: "oui"` label: a good model for
your own tools.

## Contributing a template

A template is three files in `templates/<name>/` (the folder carries the template's name):

```text
templates/my-agent/
├── template.yaml     # the card
├── manifests.yaml    # the resources: Agent (at least one), Tool, Secret, Policy
└── README.md         # what it does, requirements, install, guardrails
```

```yaml
# template.yaml
name: my-agent                       # = folder name
title: "My agent"
summary: "What it does, in one sentence."
category: "Infrastructure"
tags: ["read-only", "scheduled"]
model: anthropic/claude-haiku-5-5
requires:
  secrets: [anthropic-key]           # flagged if missing at install time
  notes:
    - "What you need beforehand (service, compose profile…)."
params:                              # optional
  - name: TARGET_URL                 # UPPERCASE; "{{ TARGET_URL }}" in manifests.yaml
    label: "URL to watch"
    default: "https://example.org"
    required: true
```

The card and README are written in the template's main language. For a second language, add
an `en:` block to `template.yaml` (`title`, `summary`, `category`, `tags`, `notes`, and
`params`: setting name → label) and a `README.en.md` next to `README.md`; the dashboard and
the CLI pick the version matching their language.

In `manifests.yaml`, a setting is always written **between double quotes**:
`url: "{{ TARGET_URL }}"`. The value is escaped when inserted.

Rules:

- everything is denied by default: grant only the useful actions, read-only if possible;
- any action that writes, sends or deletes goes through `approval.required_for`;
- a reasonable `limits.maxCostPerDay` cap;
- no plain-text secret: a `Secret` with `source.store: true`, the value is given with
  `gsn secret create`;
- tools open by label (`allowedAgents.selector`), not to everyone.

Before the pull request:

```bash
gsn template check templates/my-agent        # card, README, settings, manifests
gsn template install ./templates/my-agent --dry-run
```

CI runs `gsn template check templates/` on every pull request: an invalid template does not
pass.
