# Drive Garnison from Claude (MCP)

`gsn mcp` exposes Garnison as an [MCP](https://modelcontextprotocol.io) server: from Claude
Desktop, Claude Code or any MCP client, you ask "which agent cost the most today?" or "pause
the watch agent".

## Exposed tools

| Tool | Role | Access |
|---|---|---|
| `overview` | overall state: agents, today's cost, runs, things to watch | read |
| `list_agents` | agents, risk grade, today's cost, schedule | read |
| `describe_agent` | effective permissions, risk details, budget | read |
| `list_runs`, `get_run` | runs and their result | read |
| `audit` | audit log | read |
| `list_approvals` | pending requests, exact arguments | read |
| `pause_agent`, `resume_agent` | pause and resume | `--allow pause,resume` |
| `run_agent` | start a run | `--allow run` |
| `approve`, `deny` | decide on an approval | `--allow approve,deny` |

**Read-only by default.** A write action only exists for the client if you allowed it. Every
action is recorded in the audit log under the `mcp:<name>` actor (`--name` option), distinct
from "admin": you know what an assistant did on your behalf.

## Connect

`gsn` must know your server: `gsn config set-context` or the `GARNISON_URL` and
`GARNISON_TOKEN` variables. Answers follow the CLI language (`GARNISON_LANG`, then `LANG`).

=== "Claude Code"
    ```bash
    claude mcp add garnison -- gsn mcp --allow pause,resume --name claude-code
    ```
=== "Claude Desktop"
    In `claude_desktop_config.json`:
    ```json
    {
      "mcpServers": {
        "garnison": {
          "command": "gsn",
          "args": ["mcp", "--allow", "pause,resume", "--name", "claude-desktop"]
        }
      }
    }
    ```

!!! warning "Approving from an assistant"
    `--allow approve` lets the assistant approve actions in your place. Only allow it if you
    read every request yourself in the conversation: the human in the loop is what gives the
    approval its value.
