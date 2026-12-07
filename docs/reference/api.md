# API reference

Generated from the code. Full, interactive OpenAPI specification: `/docs` on your server.

Authentication: `Authorization: Bearer <admin token>`, API key `gsk.…` (invocation), agent token (`/v1/agent/…` routes, reserved for the runtime), or a dashboard session.

| Method | Path | Access | Role |
|---|---|---|---|
| POST | `/v1/apply` | admin | Apply YAML manifests (`?dryRun=true`: validation only). |
| POST | `/v1/agents/{name}/runs` | admin | Start a manual run. |
| POST | `/v1/agents/pause-all` | admin | Emergency stop: every agent paused. The reconciler immediately removes their containers and closes running runs; queued runs are cancelled. |
| POST | `/v1/agents/resume-all` | admin | Resume all paused agents. |
| POST | `/v1/agents/{name}/pause` | admin | Pause an agent (container stopped immediately). |
| POST | `/v1/agents/{name}/resume` | admin | Resume an agent; `?from=N&run=R` resumes a run from a checkpoint. |
| GET | `/v1/tool-calls` | admin | Tool calls seen by the MCP gateway. |
| GET | `/v1/runs` | admin | List of runs (`?agent=`). |
| GET | `/v1/runs/{run_id}` | admin | Details of a run. |
| GET | `/v1/runs/{run_id}/events` | admin | A run's action log (`?after=` for what follows). |
| POST | `/v1/runs/{run_id}/cancel` | admin | Cancel a queued run. |
| POST | `/v1/agent/runs/next` | agent | Long polling (`wait` seconds): a run created during the wait (chat message, manual run) is picked up immediately, without waiting for the next poll. |
| POST | `/v1/agent/runs/{run_id}/checkpoint` | agent | The worker saves a checkpoint. |
| GET | `/v1/runs/{run_id}/checkpoints` | admin | A run's checkpoints. |
| POST | `/v1/agent/runs/{run_id}/events` | agent | The worker sends events. |
| POST | `/v1/agent/runs/{run_id}/finish` | agent | The worker closes the run (result, usage). |
| GET | `/v1/audit/verify` | admin | Verify the audit log's hash chain. |
| GET | `/v1/audit` | admin | Audit log (`?agent=&kind=&since=&run=&format=csv\|json`). |
| POST | `/v1/secrets/{name}/value` | admin | Create or rotate a secret's encrypted value. |
| POST | `/v1/agent/mcp-token` | agent | Agent's short-lived MCP token (legacy route, see /v1/agent/tokens). |
| POST | `/v1/agent/tokens` | agent | The agent's short-lived tokens: MCP gateway and model gateway. |
| GET | `/v1/tools/{name}/catalog` | admin | Actions exposed by an MCP server, and who has access. |
| GET | `/v1/agent/approval-tools` | agent | Definitions of approval-gated actions: agentgateway hides them from the agent (it cannot call them), yet the runtime must offer them to the model. |
| POST | `/v1/agent/runs/{run_id}/approvals` | agent | The runtime requests an approval (exact arguments). |
| GET | `/v1/agent/approvals/{approval_id}` | agent | The runtime follows an approval request. |
| GET | `/v1/approvals` | admin | Approval requests (`?status=pending\|all`). |
| POST | `/v1/approvals/{approval_id}/approve` | admin | Approve: Garnison executes the approved call. |
| POST | `/v1/approvals/{approval_id}/deny` | admin | Deny (the reason is passed to the agent). |
| POST | `/v1/agents/{name}/invoke` | admin or API key | Invoke an agent (`mode: sync\|async`, `webhook`). |
| GET | `/v1/invocations/{run_id}` | admin or API key | Follow an invocation (a client only sees its own). |
| POST | `/v1/chat/completions` | admin or API key | OpenAI-compatible: `model: "agent/<name>"`. Not streamed; the response is the output of the agent's run. |
| POST | `/v1/api-clients` | admin | Create or rotate an API client's key (shown once). |
| GET | `/v1/api-clients` | admin | API clients, limits and today's usage. |
| DELETE | `/v1/api-clients/{name}` | admin | Revoke an API client. |
| POST | `/v1/session` | public | Open a dashboard session (admin token → cookie). |
| GET | `/v1/session` | public | Is a session open? |
| DELETE | `/v1/session` | public | Close the session. |
| GET | `/v1/access-map` | admin | Who can call what: agents × tools, with the granted, denied and approval-gated actions. |
| GET | `/v1/events` | admin | Server-Sent Events: every new audit event, live (the dashboard's live feed). `after` resumes after an id; by default, only new ones. |
| GET | `/v1/overview` | admin | Overview indicators of the dashboard. |
| GET | `/v1/agents/{name}/revisions` | admin | An agent's revision history (newest first), changed fields. |
| GET | `/v1/agents/{name}/revisions/{revision}` | admin | Full manifest of a revision. |
| POST | `/v1/agents/{name}/rollback` | admin | Go back to a revision's content: creates a NEW revision identical to it. |
| POST | `/v1/agents/{name}/sessions` | admin | Open a conversation with an agent. |
| GET | `/v1/agents/{name}/sessions` | admin | An agent's conversations, newest first. |
| GET | `/v1/sessions/{sid}` | admin | A conversation: its turns (message, status, cost) and their events. |
| POST | `/v1/sessions/{sid}/messages` | admin | Send a message: a chat run of the agent, under its usual rules. |
| GET | `/v1/sessions/{sid}/stream` | admin | SSE: the conversation's events, live (after the `after` event). |
| DELETE | `/v1/sessions/{sid}` | admin | Delete a conversation (runs and audit are kept). |
| GET | `/v1/sessions/{sid}/replay` | admin | Timeline of a conversation, step by step (checkpoint of each step). |
| GET | `/v1/runs/{run_id}/replay` | admin | Timeline of a run, step by step. |
| POST | `/v1/replays` | admin | Create a share link (read-only, redacted); the token is shown only here. |
| GET | `/v1/replays` | admin | Share links: target, expiry, views (never the token). |
| DELETE | `/v1/replays/{link_id}` | admin | Revoke a share link: it stops working immediately. |
| GET | `/v1/public/replays/{token}` | admin | Shared replay, WITHOUT authentication: read-only and redacted. |
| PUT | `/v1/agents/{name}/model` | admin | Replace an agent's model without redeploying it (`model: null` goes back to the manifest). |
| PUT | `/v1/sessions/{sid}/model` | admin | A conversation's model, effective from the next turn (`model: null`: the agent's). |
| POST | `/v1/agents/{name}/bench` | admin | Run the same task on several models (one run each, in the given order). |
| GET | `/v1/benches` | admin | Benchmarks, newest first (with their results). |
| GET | `/v1/benches/{bench_id}` | admin | A benchmark's results: per model, success, cost, latency, tokens, tools; verdict. |
| GET | `/v1/schedule/preview` | admin | Translate a cron expression and give its next 5 times (without changing anything). |
| GET | `/v1/agents/{name}/schedule` | admin | An agent's schedule: expression, translation, next times, history. |
| PUT | `/v1/agents/{name}/schedule` | admin | Schedule an agent (`schedule`: cron expression) or remove the schedule (null). |
| GET | `/v1/public/status` | admin | Public status, WITHOUT authentication: published agents, state, 30-day availability. |
| PUT | `/v1/agents/{name}/public-status` | admin | Publish (or remove) an agent on the status page: `enabled`, `name`, `description`. |
| GET | `/v1/templates` | admin | Template catalogue: card, README, resources, state (installed, missing secrets). |
| GET | `/v1/templates/{name}` | admin | A template: card, README, manifests (default settings), state. |
| POST | `/v1/templates/{name}/install` | admin | Install a template: settings (`params`), usual apply (`dryRun`); `force` replaces existing resources created outside this template (refused otherwise, 409). |
| GET | `/v1/{plural}` | admin | List resources (`agents`, `tools`, `secrets`, `policies`). |
| GET | `/v1/{plural}/{name}` | admin | Details of a resource (effective permissions for an agent). |
| DELETE | `/v1/{plural}/{name}` | admin | Delete a resource. |
