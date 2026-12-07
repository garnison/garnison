#!/usr/bin/env bash
# Publie les images Garnison sur un registre (ghcr.io/garnison par défaut, ou un registre privé).
#   GARNISON_REGISTRY=ghcr.io/garnison scripts/publish-images.sh [--build]
# Noms publiés : <registre>/garnison-<composant>:<tag>. install.sh les télécharge puis les
# ré-étiquette sous leurs noms canoniques locaux (garnison/<composant>:<tag>).
set -euo pipefail
REG="${GARNISON_REGISTRY:?définir GARNISON_REGISTRY (ex. ghcr.io/garnison)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(python3 -c "import re;print(re.search(r'__version__ = \"([^\"]+)\"', open('$ROOT/core/src/garnison_core/__init__.py').read())[1])")"

# composant | image locale | dossier de construction
IMAGES=(
  "server|garnison/server:${VERSION}|."
  "runtime-python|garnison/runtime-python:0.7|runtime"
  "mcp-bridge|garnison/mcp-bridge:0.1|mcp-servers/bridge"
  "mcp-prometheus|garnison/mcp-prometheus:0.1|mcp-servers/prometheus"
  "mcp-messagerie|garnison/mcp-messagerie:0.1|mcp-servers/messagerie"
  "mcp-mail|garnison/mcp-mail:0.1|mcp-servers/mail"
)
for entry in "${IMAGES[@]}"; do
  IFS="|" read -r name local ctx <<<"$entry"
  if [[ "${1:-}" == "--build" ]]; then
    echo "construction de $local"
    docker build -q --label "org.opencontainers.image.source=${GARNISON_SOURCE:-https://github.com/garnison/garnison}" -t "$local" "$ROOT/$ctx" >/dev/null
  fi
  remote="$REG/garnison-$name:${local##*:}"
  docker tag "$local" "$remote"
  docker push -q "$remote" >/dev/null
  echo "publié : $remote"
done
echo "version du serveur : $VERSION"
