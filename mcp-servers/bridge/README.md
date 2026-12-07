# mcp-bridge

Pont MCP stdio → HTTP. Le réconciliateur lance un conteneur `garnison/mcp-bridge` par outil
`transport: stdio`, avec `GARNISON_MCP_COMMAND` = la commande du manifeste. Seuls les outils sont
relayés (pas de ressources ni de prompts).

```bash
docker build -t garnison/mcp-bridge:0.1 mcp-servers/bridge/
```
