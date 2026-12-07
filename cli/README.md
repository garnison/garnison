# garnison

**Sovereign control plane for AI agents, without Kubernetes.**

The Garnison CLI (`garnison`, short alias `gsn`). Declare agents in YAML, run them in containers
on your own machine, control their models, MCP tools, secrets, network and budget, and audit
every action.

```bash
pip install garnison
gsn config set-context home --url https://garnison.example --token "$(cat admin-token)"
gsn get agents
gsn apply -f agent.yaml
gsn mcp            # drive Garnison from Claude Desktop, Claude Code or any MCP client
```

This package is the client. The server installs in one command (Docker):

```bash
curl -fsSL https://raw.githubusercontent.com/garnison/garnison/main/install.sh | sudo bash
```

Documentation: <https://garnison.dev/docs/> · Source: <https://github.com/garnison/garnison>

License: AGPL-3.0-or-later.
