#!/usr/bin/env bash
# Test de démarrage : installe chaque composant comme son Dockerfile, dans un venv vierge
# (sans les dépendances de dev), puis le démarre vraiment.
# Usage : SMOKE_DATABASE_URL=postgresql+psycopg://… ci/smoke.sh
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
PIDS=()
cleanup() { for p in "${PIDS[@]:-}"; do kill "$p" 2>/dev/null || true; done; rm -rf "$WORK"; }
trap cleanup EXIT
fail() { echo "ÉCHEC : $*" >&2; for f in "$WORK"/*.log; do [ -f "$f" ] && { echo "--- $f"; tail -20 "$f"; }; done; exit 1; }

venv() { python3 -m venv "$WORK/$1" && "$WORK/$1/bin/pip" install -q --disable-pip-version-check "${@:2}"; }

wait_ok() {  # url, nom
  for _ in $(seq 1 40); do
    curl -sf -o /dev/null "$1" && { echo "  ✓ $2 répond ($1)"; return 0; }
    sleep 0.5
  done
  fail "$2 ne répond pas sur $1"
}

echo "1/4 plan de contrôle (comme Dockerfile : ./core[server] ./cli)"
venv cp "$ROOT/core[server]" "$ROOT/cli"
"$WORK/cp/bin/python" -c "import garnison_core.api, garnison_core.gateway, garnison_core.reconciler, garnison_core.server, garnison_cli.main" \
  || fail "import du plan de contrôle"
"$WORK/cp/bin/garnison" version >/dev/null || fail "garnison version"
"$WORK/cp/bin/garnison" validate -f "$ROOT/examples" >/dev/null || fail "garnison validate"
echo "  ✓ imports, CLI et validation des exemples"

if [ -n "${SMOKE_DATABASE_URL:-}" ]; then
  export GARNISON_DATABASE_URL="$SMOKE_DATABASE_URL" GARNISON_ADMIN_TOKEN=smoke-smoke-smoke-smoke-smoke GARNISON_HOST=127.0.0.1
  "$WORK/cp/bin/garnison-server" migrate >/dev/null || fail "migrations"
  GARNISON_PORT=18740 "$WORK/cp/bin/garnison-server" serve >"$WORK/api.log" 2>&1 & PIDS+=($!)
  GARNISON_HOST=127.0.0.1 "$WORK/cp/bin/garnison-server" gateway --port 18750 >"$WORK/gateway.log" 2>&1 & PIDS+=($!)
  wait_ok http://127.0.0.1:18740/healthz "API"
  wait_ok http://127.0.0.1:18750/healthz "passerelle"
  code=$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:18750/anthropic/v1/messages -d '{}')
  [ "$code" = "401" ] || fail "la passerelle devrait refuser un appel sans jeton (reçu $code)"
  echo "  ✓ la passerelle refuse un appel sans jeton d'agent"
else
  echo "  (SMOKE_DATABASE_URL absent : démarrage de l'API et de la passerelle non testé)"
fi

echo "2/4 runtime d'agent (comme runtime/Dockerfile : ./runtime)"
venv rt "$ROOT/runtime"
"$WORK/rt/bin/python" -c "import garnison_runtime.worker, garnison_runtime.agent, garnison_runtime.tools" || fail "import du runtime"
set +e; "$WORK/rt/bin/garnison-agent" >"$WORK/agent.log" 2>&1; code=$?; set -e
[ "$code" = "2" ] && grep -q "GARNISON_AGENT_TOKEN absent" "$WORK/agent.log" || fail "garnison-agent sans jeton (code $code)"
echo "  ✓ imports ; garnison-agent démarre et refuse de tourner sans jeton"

echo "3/4 serveur MCP Prometheus (comme son Dockerfile)"
grep -o '"[^"]*>=[^"]*"' "$ROOT/mcp-servers/prometheus/Dockerfile" | tr -d '"' > "$WORK/mcp-reqs.txt"
venv mcp -r "$WORK/mcp-reqs.txt"
MCP_HOST=127.0.0.1 MCP_PORT=18000 MCP_ALLOWED_HOSTS='127.0.0.1:*' "$WORK/mcp/bin/python" "$ROOT/mcp-servers/prometheus/server.py" >"$WORK/mcp.log" 2>&1 & PIDS+=($!)
for _ in $(seq 1 40); do grep -q "Uvicorn running" "$WORK/mcp.log" && break; sleep 0.5; done
grep -q "Uvicorn running" "$WORK/mcp.log" || fail "le serveur MCP ne démarre pas"
echo "  ✓ le serveur MCP démarre"

echo "4/4 pont MCP stdio (comme son Dockerfile, sans Node)"
venv bridge "mcp>=2.3,<3" "uvicorn>=0.30"
"$WORK/bridge/bin/python" -c "import importlib.util, sys; s = importlib.util.spec_from_file_location('bridge', '$ROOT/mcp-servers/bridge/bridge.py'); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)" \
  || fail "import du pont MCP"
set +e; "$WORK/bridge/bin/python" "$ROOT/mcp-servers/bridge/bridge.py" >"$WORK/bridge.log" 2>&1; code=$?; set -e
grep -q "GARNISON_MCP_COMMAND missing" "$WORK/bridge.log" || fail "le pont devrait refuser de démarrer sans commande (code $code)"
echo "  ✓ le pont s'importe et refuse de démarrer sans commande"

echo "Test de démarrage réussi."
