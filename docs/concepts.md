# Concepts

## The pieces

```mermaid
flowchart LR
  you([You: gsn, dashboard, API]) --> api[API<br/>desired state, audit]
  api --- db[(PostgreSQL)]
  rec[Reconciler] --- db
  rec -->|Docker| agent
  subgraph restricted [Internal network, no egress]
    agent[Agent container<br/>runtime]
  end
  agent -->|1 h JWT| gw[Model gateway<br/>keys, budget]
  agent -->|1 h JWT| mcp[MCP gateway<br/>agentgateway]
  gw --> llm[(Claude, OpenAI, Ollama)]
  mcp --> tools[MCP servers<br/>tools network]
```

| Component | Role |
|---|---|
| **API** | Receives manifests, keeps the desired state, hands out runs, keeps the audit log. |
| **Reconciler** | Makes reality match the desired state: one container per agent, recreated if it disappears. Schedules runs (cron), generates the MCP gateway configuration, delivers webhooks. |
| **Model gateway** | The only component that holds provider keys. Counts every call in euros, enforces budgets and policies. |
| **MCP gateway** | [agentgateway](https://agentgateway.dev): checks the agent's token, exposes only the granted actions, adds the tool's secret, records every call. |
| **Runtime** | Inside the agent's container: the model ↔ tools loop, checkpoints, limits. |

## A tool call, step by step

1. The runtime receives two one-hour tokens: one for the model gateway, the other for the MCP
   gateway. No provider key, no tool secret.
2. The model asks for `prometheus_query`. The runtime calls the MCP gateway.
3. agentgateway checks the token's signature, then the rule: *this agent, this tool, this
   action*. Otherwise: denied, and recorded.
4. It adds the tool's secret, relays to the MCP server (on a network the agent cannot reach)
   and returns the result.
5. The reconciler collects the gateway's log: the call shows up in the audit log.

## Networks

| Network | Who | Egress |
|---|---|---|
| `garnison-restricted` | `restricted` agents (default), API, gateways | **none** |
| `garnison-agents` | `open` agents, API, gateways | yes |
| `garnison-tools` | MCP gateway, MCP servers | yes |

So an agent never reaches an MCP server, the Internet or your local network.

## Resources

| Kind | Describes |
|---|---|
| `Agent` | Model, instructions, granted tools, limits, trigger, checkpoints, approvals. |
| `Tool` | An MCP server: external (`url`), or started by Garnison (`image`, `command`). |
| `Secret` | Where a sensitive value comes from (preferably encrypted in Garnison). |
| `Policy` | Rules enforced on a group of agents: models, denied actions, network, caps. |

See the [YAML reference](reference/yaml.md).

## Run

A run is one execution of an agent: manual (`gsn run`), scheduled (cron) or through the API.
It goes `queued` → `running` → `succeeded` / `failed`. If it is interrupted (outage, pause),
it is requeued from its last checkpoint.
