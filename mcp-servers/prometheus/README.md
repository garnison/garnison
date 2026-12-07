# mcp-prometheus

Serveur MCP en lecture seule sur l'API Prometheus : `query`, `query_range`, `alerts`, `targets`.
Il n'effectue que des requêtes GET sur les routes de lecture.

```bash
docker build -t garnison/mcp-prometheus:0.1 mcp-servers/prometheus/
docker run -e PROMETHEUS_URL=http://prometheus:9090 -e MCP_ALLOWED_HOSTS='mcp-prometheus:*' \
  -p 8000:8000 garnison/mcp-prometheus:0.1
```
