# MCP tools

A `Tool` is an [MCP](https://modelcontextprotocol.io) server. Three ways to declare it:

=== "External"
    ```yaml
    spec:
      type: mcp
      transport: http
      url: http://my-mcp-server:8000/mcp
    ```
=== "Managed image"
    ```yaml
    spec:
      type: mcp
      transport: http
      image: docker.gitea.com/gitea-mcp-server:1.13.0
      command: ["/app/gitea-mcp", "-t", "http", "-p", "8000", "-r"]
      env: { GITEA_HOST: https://gitea.example.org }
      secretRef: gitea-token
    ```
=== "stdio (npx, uvx…)"
    ```yaml
    spec:
      type: mcp
      transport: stdio
      command: ["npx", "-y", "@modelcontextprotocol/server-filesystem@2.4.0", "/data"]
      mounts:
        - { hostPath: /srv/share, path: /data }     # always read-only
    ```

Managed tools run in `garnison-tool-<name>` containers, on the tools network.

## Restrict who can use it

```yaml
  allowedAgents:
    selector: { team: infra }
```

## The tool's secret

`secretRef`: the MCP gateway adds `Authorization: Bearer <value>` to every request. Neither
the agent nor the tool's container receives the value through an environment variable.

## See what a server exposes

```bash
gsn describe tool gitea    # exposed actions and the agents that have access
gsn calls --agent watch    # real calls, accepted and denied
```
