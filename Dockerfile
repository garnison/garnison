# Tableau de bord (React) : construit ici, servi par l'API sur /ui. Node ne part pas en prod.
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 garnison
WORKDIR /src
COPY core ./core
COPY cli ./cli
RUN pip install --no-cache-dir "./core[server]" ./cli && rm -rf /src
# Volumes de la clé de signature et de la configuration MCP, accessibles à l'utilisateur 10001.
RUN mkdir -p /var/lib/garnison/keys /var/lib/garnison/master /var/lib/garnison/mcp \
        /var/lib/garnison/mcp-secrets \
    && chown -R 10001:10001 /var/lib/garnison \
    && chmod 700 /var/lib/garnison/keys /var/lib/garnison/master \
    && chmod 750 /var/lib/garnison/mcp-secrets
COPY --from=web /web/dist /opt/garnison/ui
COPY templates /opt/garnison/templates
ENV GARNISON_UI_DIR=/opt/garnison/ui
USER garnison
WORKDIR /home/garnison
EXPOSE 8740
# CLI par défaut ; le plan de contrôle se lance avec `garnison-server serve`.
CMD ["garnison", "--help"]
