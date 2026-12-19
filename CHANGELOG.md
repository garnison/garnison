# Changelog

All notable changes to Garnison. Versions follow [Semantic Versioning](https://semver.org).

## [1.2.1] — 2026-12-19

### Fixed

- An approval decided at the same moment from two places (for example the Telegram button and
  the dashboard) could run the action twice. The decision is now taken atomically: the second
  decider gets `409 already_decided` and nothing is executed again.

## [1.2.0] — 2026-12-19

### Added

- **Approval notifications** on Telegram, ntfy and Slack, plus the JSON webhook (now also
  `approval.decided`). Each message shows the agent, the action, its exact arguments (known
  secrets masked) and the expiry time; `GARNISON_PUBLIC_URL` adds a link to the dashboard.
- **Approve or deny from Telegram** with inline buttons. The server polls Telegram itself:
  nothing to expose on the Internet. Only the configured chat (and optionally listed users) can
  decide; the audit records `telegram:<username>`, and the message is updated whatever the
  decision comes from.

### Fixed

- `install.sh` now keeps a copy of itself in the install directory, so `backup` and `upgrade`
  work after a `curl | bash` install; the final summary shows the right command.
- `GARNISON_APPROVAL_WEBHOOK_URL` was not passed to the server container by `compose.yaml`.

## [1.1.0] — 2026-11-23

Garnison 1.1 turns the 1.0 control plane into something you can live with every day: a
dashboard that works on a phone, live chat and replay, model fallback and benchmarks, a
template catalogue, and English as the default language.

### Dashboard

- Common layout grid and a phone-friendly dashboard: burger menu, tables as cards, 44 px
  touch targets.
- **Overview** home page: today's indicators, 14-day cost and runs, what needs attention.
- **Live chat** with any agent, under its usual rules (tools, policies, budget, approvals);
  approvals are decided right in the thread.
- **Replay** of a conversation or a run, step by step, ×1 / ×4, with each step's checkpoint;
  read-only **share links**, secrets redacted, valid 7 days and revocable.
- **Access map**: agents → tools → MCP servers as a 2D graph and an interactive **3D view**;
  links coloured and dashed by permission, lighting up live on every tool call.
- **Schedule** an agent without writing cron: presets, a builder, free cron with a plain-language
  translation, next runs, "Run now" and the history of scheduled runs.
- **Themes**: System, Light, Dark and Garnison (gules and gold); WCAG AA contrast tested on
  every theme.
- Every object (agent, tool, secret, policy) can be created and edited from the dashboard,
  as a form or as YAML.

### Governance

- **Risk score** from A to F per agent, computed on effective permissions, with the detail of
  every point (dashboard, `gsn get agents`, `gsn describe agent`).
- **Agent versions**: every apply records a revision; `gsn history`, `gsn diff`,
  `gsn rollback`, and a side-by-side diff in the dashboard.
- **Garnison as an MCP server** (`gsn mcp`): drive Garnison from Claude Desktop or Claude Code,
  read-only by default, every action recorded as `mcp:<name>`.
- **Public status page** (`/status`): opt-in per agent, public name, state and 30-day
  availability, nothing sensitive, server-rendered and cached.

### Models

- **Automatic fallback** to other models (`model.fallback`), including a local Ollama: on
  provider errors, timeouts, rejected keys, or when the daily budget is reached (free fallback);
  automatic return to the main model. Optional `ollama` service in the compose file.
- **Switch models** of a live agent (`gsn set model`) or of a single conversation, without
  redeploying; the history is converted between providers.
- **Benchmarks** (`gsn bench`, Benchmarks page): the same task on several models, with cost,
  latency, tokens, tool calls and success; the verdict picks the cheapest model that succeeds.

### Catalogue

- **Template store**: `templates/<name>/` (card, manifests, README), `gsn template list | check
  | install`, one-click install from the **Catalogue** page, settings with defaults, missing
  secrets flagged, and a refusal to overwrite resources created outside the template.
- Six templates: local summarizer, Prometheus sentinel, messenger with approval, morning mail,
  Gitea watch, folder reader. Their instructions are in English, with a `LANGUAGE` setting.
- Contributing guide; CI validates every template.

### Languages

- **English by default, French available everywhere**: dashboard (follows the browser, with a
  language selector), API messages (`Accept-Language`), CLI (`GARNISON_LANG`, `LANG`), agent
  messages and the status page (`GARNISON_LANGUAGE`), bundled MCP servers, server logs,
  documentation (`/fr/`), `install.sh`, README.

### Fixes

- A newly added schedule no longer fires the day's already-past slot immediately.
- Replay offsets never go backwards when database and server clocks differ by a few ms.
- `gsn template list` printed its table with the wrong helper.

### Upgrade notes

- New migrations (`0010` to `0014`) run automatically when the API starts.
- New optional settings: `GARNISON_LANGUAGE`, `GARNISON_STATUS_CACHE_S`, `GARNISON_STATUS_TITLE`,
  `GARNISON_FALLBACK_TIMEOUT_S`, `OLLAMA_MEM_LIMIT`, `OLLAMA_KEEP_ALIVE`.
- Agents gain an optional `spec.publicStatus` block; re-applying an unchanged manifest may
  create one new revision as the field's default is recorded.
- `examples/catalogue/` moved to `templates/`; `install.sh` no longer copies it, use
  `gsn template install <name>`.

## [1.0.0] — 2026-11-22

First complete version of the control plane: declarative agents in YAML (`gsn apply`), one
container per agent, model gateway with per-agent budgets in euros, MCP gateway
(agentgateway) with deny-by-default permissions per action, encrypted secrets never seen by
agents, label-based policies, hash-chained audit log, checkpoints and resume, human approvals,
agents callable through an API (including OpenAI-compatible), web dashboard, one-command
installer, catalogue of ready-to-use agents and documentation.
