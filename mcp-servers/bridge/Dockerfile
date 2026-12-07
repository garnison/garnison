# Pont MCP stdio → HTTP (garnison/mcp-bridge) : Python et Node 24, pour lancer les serveurs
# MCP en stdio (npx, uvx, python…) dans un conteneur dédié, géré par le réconciliateur.
FROM node:24-slim AS node

FROM python:3.12-slim
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && pip install --no-cache-dir "mcp>=2.3,<3" "uvicorn>=0.30" \
    && useradd --create-home --uid 10001 mcp
COPY bridge.py /app/bridge.py
USER mcp
WORKDIR /home/mcp
ENV PYTHONUNBUFFERED=1 NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false
EXPOSE 8000
CMD ["python", "/app/bridge.py"]
