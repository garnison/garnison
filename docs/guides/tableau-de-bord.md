# Dashboard

`/ui` on your server. Sign in with the admin token: a 12-hour session opens (httpOnly,
SameSite=Strict cookie; changing the admin token closes every session).

| Page | For |
|---|---|
| **Overview** (home) | today's indicators (agents, cost, runs, model and tool calls, approvals), cost and runs over 14 days, what needs attention, upcoming scheduled runs, recent activity |
| **Agents** | status, today's cost, last run; run, pause, resume |
| **Agent page** | effective permissions, configuration, runs, audit |
| **Run** | live action log, result, checkpoints and resume |
| **Approvals** | decide, with the arguments in clear; history |
| **Access map** | which agents can call what |
| **Benchmarks** | the same task on several models, cheapest success |
| **Catalogue** | ready-to-use agents, installed in one click |
| **Audit** | search, live mode, CSV/JSON export, chain verification |
| **Tool** | container state, actions exposed by the server, agents with access |
| **Resources** | tools, secrets, policies, API keys; apply YAML |

## Create and edit

Every object (agent, tool, secret, policy) is created and edited through a form, or directly
in YAML (synchronized tabs). **Validate** shows what would change without saving anything;
**Create / Save** applies, exactly like `gsn apply`, and the change is recorded in the audit
log.

- **Agent**: model and key, instructions, tools with their actions to tick (read from the MCP
  server's catalogue) and the "approval" box, trigger, limits, network, checkpoints.
- **Tool**: existing server (URL), managed Docker image or stdio command; variables, read-only
  folders, secret, allowed agents.
- **Secret**: the value is typed hidden and encrypted; it is never shown again.
- **Policy**: targeted agents, allowed models, denied actions, network, caps.

The **Emergency stop** button stops every agent immediately.

## Language

The dashboard is available in English and French. It follows the browser's language;
the **Language** selector at the bottom of the menu changes it (kept in the browser). Dates and
numbers follow the chosen language, and the API answers in the same language.

## On a phone

Below 900 px, navigation moves into a menu (☰, closed with Esc) and the number of pending
approvals stays visible in the top bar. Below 640 px, tables become cards and every touch
target is at least 44 px.

![Before / after](../images/avant-apres-telephone.png)

## Chat with an agent

The **Chat** tab of an agent's page opens a conversation. Each message is executed as a task
of the agent, in its container and under its rules: granted tools, policies, daily budget,
approvals, checkpoints, audit. Tool calls show in the thread (expandable); a denial by the
gateway or by a human shows in red, and the conversation carries on. An approval request is
decided right in the thread. The agent keeps the context from one message to the next; each
turn shows its tokens and its cost.

API: `POST /v1/agents/{name}/sessions`, `POST /v1/sessions/{id}/messages`, and the
`GET /v1/sessions/{id}/stream` feed (SSE: `message`, `tool_call`, `tool_result`, `approval`,
`cost`, `status`).

## Replay a conversation or a run

The **▶ Replay** button (in the chat or on a run's page) opens the player: play and pause
(space), step by step (← →), speed ×1 or ×4, progress bar. Long silences (waiting for an
approval) are shortened. Each step shows the checkpoint that covers it.

**Share** creates a read-only link, without sign-in, valid 7 days and revocable
(`/ui/partage/<token>`). Secret values and known key shapes are masked everywhere.

!!! warning "What redaction does not cover"
    Only secrets are masked: the rest of the conversation (machine names, tool result content)
    is visible as is to anyone with the link. Read the replay before sharing it.

## Access map

The **Graph** tab shows what is connected to what: agents → tools → MCP servers. Each link has
a colour **and** a line pattern by permission (read, write, with approval, denied) and a label
that details the actions. On every tool call, the link lights up (⚡) in under a second.
Clicking an agent or a tool opens its page. On a phone, the map gives way to the table.

The **3D** tab shows the same map in volume: agents (spheres, colour = risk grade), tools
(cubes), MCP servers (cylinders). Drag to rotate, scroll or pinch to zoom, click a shape or its
name to open its page; a pulse travels along the link on every tool call. The view rotates
slowly as long as nobody touches it (never if the system asks for reduced motion).

## Schedule an agent

The **Schedule** card, in the agent's overview, schedules without writing a cron expression:

- **presets**: every morning at 8:00, weekdays at 8:00, every hour, every 15 min, every
  Monday at 9:00, the 1st of the month;
- **builder**: every day, weekdays, once a week, once a month (at a chosen time), every N
  hours or every N minutes;
- **free cron** (advanced), with the translation shown as you type ("Monday to Friday at
  7:00") and the next 5 runs, in the server's time zone (`GARNISON_TIMEZONE`).

Saving changes `spec.trigger.schedule` like an `apply`: a new agent version (Versions tab)
and an `agent.schedule_set` event in the audit log. **Run now** starts a manual run without
touching the schedule. The **Scheduled runs** table lists the last 20, with their status, the
delay between the due time and the start, the duration and the cost.

A new schedule does not catch up a time already past: scheduling "every day at 8:00" at 15:00
gives a first run the next day at 8:00.

API: `GET /v1/schedule/preview?expr=…`, `GET|PUT /v1/agents/{name}/schedule`.

## Public status page

`/status` (or `/statut`) shows that the agents are running, **without authentication** and
without anything sensitive. Every agent is **off by default**; you publish it from the
**Public status page** card of its overview, or in the manifest:

```yaml
spec:
  publicStatus:
    enabled: true
    name: Infrastructure watch       # required: the internal name never appears
    description: Checks the fleet every morning.
```

The page shows the public name, the state (operational, degraded, incident, paused, starting)
and the 30-day availability: the share of successful runs, day by day. It contains no internal
name, tools, model, costs, logs, error messages or JavaScript. It is computed on the server,
cached for 60 s (`GARNISON_STATUS_CACHE_S`), rendered in the visitor's language (English or
French), and its title is set with `GARNISON_STATUS_TITLE`. The same as JSON:
`GET /v1/public/status`.

!!! note "Sharing the address"
    The page is served by the API, in the same place as the dashboard. To make it visible
    outside the private network, publish **only** this path (for example Tailscale Funnel or a
    Caddy route limited to `/status`), never the whole API.

## Themes

The **Theme** selector, at the bottom of the menu, offers four themes:

- **System**: follows the browser's light or dark setting;
- **Light**;
- **Dark**;
- **Garnison**: heraldic, gules and gold, on a parchment background.

The choice is kept in the browser and applied before the first paint, so there is no flash.
Every screen, charts and diffs included, uses the same CSS tokens. WCAG AA contrast (4.5:1 for
text) is checked on every theme by `core/tests/test_themes.py`.
