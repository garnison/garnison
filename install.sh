#!/usr/bin/env bash
# Garnison — installation en une commande, mise à jour et sauvegarde.
#
#   ./install.sh                       installe (ou complète) Garnison
#   ./install.sh upgrade [--version V] sauvegarde, met à jour les images, redémarre
#   ./install.sh backup                sauvegarde la base et la clé maître dans backups/
#   ./install.sh status                état des services
#
# Options : --dir DIR (défaut /opt/garnison, ou ~/garnison sans root), --listen ADRESSE
# (défaut 127.0.0.1), --registry R, --registry-user U, --registry-token-file F, --yes.
# Idempotent : relancer ne régénère ni les secrets ni les données.
set -euo pipefail

VERSION="${GARNISON_VERSION:-1.2.1}"
REGISTRY="${GARNISON_REGISTRY:-ghcr.io/garnison}"
REGISTRY_USER="${GARNISON_REGISTRY_USER:-}"
REGISTRY_TOKEN_FILE="${GARNISON_REGISTRY_TOKEN_FILE:-}"
SOURCE_URL="${GARNISON_SOURCE_URL:-https://raw.githubusercontent.com/garnison/garnison/main}"
LISTEN="127.0.0.1"
ASSUME_YES=0
CMD="install"
if [[ $EUID -eq 0 ]]; then DIR="/opt/garnison"; else DIR="$HOME/garnison"; fi
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || echo "")"
START=$(date +%s)

# --- Langue : GARNISON_LANGUAGE, sinon celle du système (français → fr, sinon anglais) ------
UI_LANG="${GARNISON_LANGUAGE:-}"
if [[ -z "$UI_LANG" ]]; then [[ "${LC_ALL:-${LANG:-}}" == fr* ]] && UI_LANG=fr || UI_LANG=en; fi
L() { if [[ "$UI_LANG" == fr ]]; then printf '%s' "$1"; else printf '%s' "$2"; fi; }  # L "fr" "en"

# --- Affichage -------------------------------------------------------------------------------
if [[ -t 1 ]]; then B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; N=$'\e[0m'; else B='' G='' Y='' R='' N=''; fi
step() { echo "${B}==>${N} $*"; }
ok() { echo "    ${G}✓${N} $*"; }
warn() { echo "    ${Y}!${N} $*" >&2; }
die() { echo "${R}$(L "Erreur :" "Error:")${N} $*" >&2; exit 1; }
ask() {  # ask "question" → 0 si oui
  [[ $ASSUME_YES -eq 1 ]] && return 0
  [[ -t 0 ]] || return 1
  read -r -p "    $1 $(L "[o/N]" "[y/N]") " a; [[ "$a" =~ ^[oOyY] ]]
}

usage() {
  if [[ "$UI_LANG" == fr ]]; then sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; else cat <<'EOF'
Garnison — one-command install, upgrade and backup.

  ./install.sh                       install (or complete) Garnison
  ./install.sh upgrade [--version V] back up, update the images, restart
  ./install.sh backup                back up the database and the master key into backups/
  ./install.sh status                state of the services

Options: --dir DIR (default /opt/garnison, or ~/garnison without root), --listen ADDRESS
(default 127.0.0.1), --registry R, --registry-user U, --registry-token-file F, --yes.
Idempotent: running it again regenerates neither secrets nor data.
EOF
  fi
}

# --- Arguments -------------------------------------------------------------------------------
while [[ $# -gt 0 ]]; do
  case "$1" in
    install|upgrade|backup|status) CMD="$1" ;;
    --dir) DIR="$2"; shift ;;
    --listen) LISTEN="$2"; shift ;;
    --version) VERSION="$2"; shift ;;
    --registry) REGISTRY="$2"; shift ;;
    --registry-user) REGISTRY_USER="$2"; shift ;;
    --registry-token-file) REGISTRY_TOKEN_FILE="$2"; shift ;;
    --yes|-y) ASSUME_YES=1 ;;
    -h|--help) usage; exit 0 ;;
    *) die "$(L "option inconnue : $1 (voir --help)" "unknown option: $1 (see --help)")" ;;
  esac
  shift
done

# Images : nom publié (registre) → nom canonique local, celui qu'utilisent compose et les agents.
IMAGES=(
  "garnison-server:${VERSION}|garnison/server:${VERSION}"
  "garnison-runtime-python:0.7|garnison/runtime-python:0.7"
  "garnison-mcp-bridge:0.1|garnison/mcp-bridge:0.1"
  "garnison-mcp-messagerie:0.1|garnison/mcp-messagerie:0.1"
  "garnison-mcp-mail:0.1|garnison/mcp-mail:0.1"
)

compose() { docker compose --project-directory "$DIR" -p garnison "$@"; }
env_get() { grep -E "^$1=" "$DIR/.env" 2>/dev/null | tail -1 | cut -d= -f2- || true; }
env_set() {  # remplace ou ajoute une variable dans .env
  if grep -qE "^$1=" "$DIR/.env"; then sed -i "s|^$1=.*|$1=$2|" "$DIR/.env"; else echo "$1=$2" >>"$DIR/.env"; fi
}
rand_hex() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# --- Prérequis -------------------------------------------------------------------------------
check_prereqs() {
  step "$(L "Vérification des prérequis" "Checking requirements")"
  [[ "$(uname -s)" == "Linux" ]] || die "$(L "Linux requis (détecté : $(uname -s))." "Linux required (detected: $(uname -s)).")"
  local arch; arch="$(uname -m)"
  [[ "$arch" == "x86_64" || "$arch" == "aarch64" ]] || warn "$(L "architecture $arch non testée" "architecture $arch not tested")"
  if ! command -v curl >/dev/null 2>&1; then
    [[ $EUID -eq 0 ]] && command -v apt-get >/dev/null && apt-get update -qq && apt-get install -y -qq curl ca-certificates >/dev/null
    command -v curl >/dev/null 2>&1 || die "$(L "curl est requis." "curl is required.")"
  fi
  local mem_mb; mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
  if (( mem_mb < 1500 )); then warn "$(L "mémoire : ${mem_mb} Mo (1,5 Go conseillés, 2 Go et plus pour plusieurs agents)" "memory: ${mem_mb} MB (1.5 GB recommended, 2 GB or more for several agents)")"; else ok "$(L "mémoire : ${mem_mb} Mo" "memory: ${mem_mb} MB")"; fi

  if ! command -v docker >/dev/null 2>&1; then
    warn "$(L "Docker n'est pas installé." "Docker is not installed.")"
    [[ $EUID -eq 0 ]] || die "$(L "relance en root (sudo) pour installer Docker, ou installe-le : https://docs.docker.com/engine/install/" "run again as root (sudo) to install Docker, or install it: https://docs.docker.com/engine/install/")"
    ask "$(L "Installer Docker avec le script officiel (get.docker.com) ?" "Install Docker with the official script (get.docker.com)?")" || die "$(L "Docker est nécessaire." "Docker is required.")"
    command -v curl >/dev/null || { apt-get update -qq && apt-get install -y -qq curl >/dev/null; }
    curl -fsSL https://get.docker.com | sh >/dev/null
    ok "$(L "Docker installé" "Docker installed")"
  fi
  if ! docker info >/dev/null 2>&1; then
    if command -v systemctl >/dev/null 2>&1 && [[ $EUID -eq 0 ]]; then
      systemctl enable --now docker >/dev/null 2>&1 || true
    fi
    docker info >/dev/null 2>&1 || die "$(L "le démon Docker ne répond pas (droits ? ajoute ton utilisateur au groupe docker, ou lance en root)." "the Docker daemon does not answer (permissions? add your user to the docker group, or run as root).")"
  fi
  ok "Docker $(docker version --format '{{.Server.Version}}')"
  docker compose version >/dev/null 2>&1 || die "$(L "le plugin Docker Compose v2 est requis (docker compose)." "the Docker Compose v2 plugin is required (docker compose).")"
  ok "Docker Compose $(docker compose version --short)"
  if [[ ! -f "$DIR/.env" ]] && command -v ss >/dev/null && ss -ltn 2>/dev/null | grep -q ":8740 "; then
    die "$(L "le port 8740 est déjà utilisé." "port 8740 is already in use.")"
  fi
}

# --- Fichiers ----------------------------------------------------------------------------------
fetch() {  # fetch <chemin dans le dépôt> <destination> : 1 en cas d'échec
  if [[ -n "$HERE" && -f "$HERE/$1" ]]; then cp "$HERE/$1" "$2"
  else curl -fsSL "$SOURCE_URL/$1" -o "$2" 2>/dev/null; fi
}

write_files() {
  step "$(L "Fichiers dans $DIR" "Files in $DIR")"
  mkdir -p "$DIR/backups"
  fetch deploy/compose.yaml "$DIR/compose.yaml" || die "$(L "compose.yaml introuvable ($SOURCE_URL)" "compose.yaml not found ($SOURCE_URL)")"
  ok "compose.yaml"
  # Le script lui-même, pour `backup`, `upgrade` et `status` (même installé par curl | bash).
  # Fichier temporaire + mv : on ne réécrit jamais en place un script bash en cours d'exécution.
  if fetch install.sh "$DIR/.install.sh.new"; then
    chmod 755 "$DIR/.install.sh.new" && mv -f "$DIR/.install.sh.new" "$DIR/install.sh"
    ok "install.sh"
  else
    rm -f "$DIR/.install.sh.new"
    warn "$(L "install.sh non copié dans $DIR ($SOURCE_URL)" "install.sh not copied to $DIR ($SOURCE_URL)")"
  fi
  if [[ -f "$DIR/.env" ]]; then
    ok "$(L ".env existant conservé (secrets inchangés)" "existing .env kept (secrets unchanged)")"
  else
    umask 077
    local tz; tz="$(cat /etc/timezone 2>/dev/null || timedatectl show -p Timezone --value 2>/dev/null || echo Europe/Paris)"
    cat >"$DIR/.env" <<EOF
# Généré par install.sh le $(date -Iseconds). À sauvegarder avec la clé maître (./install.sh backup).
POSTGRES_PASSWORD=$(rand_hex 24)
GARNISON_ADMIN_TOKEN=$(rand_hex 32)
GARNISON_MCP_SESSION_KEY=$(rand_hex 32)
GARNISON_BIND=$LISTEN
GARNISON_IMAGE=garnison/server:$VERSION
DOCKER_GID=$(stat -c %g /var/run/docker.sock)
GARNISON_TIMEZONE=${tz:-Europe/Paris}
# Langue des messages (en ou fr) ; l'interface suit celle du navigateur.
GARNISON_LANGUAGE=$UI_LANG
GARNISON_USD_EUR=0.92
GARNISON_DEFAULT_MAX_COST_PER_DAY=1 EUR
# Notifications des approbations (doc : guides/approbations) :
# GARNISON_PUBLIC_URL=https://garnison.example
# GARNISON_NOTIFY_NTFY_URL=https://ntfy.sh/un-sujet-difficile-a-deviner
# GARNISON_NOTIFY_TELEGRAM_TOKEN=123456:ABC...
# GARNISON_NOTIFY_TELEGRAM_CHAT_ID=123456789
# GARNISON_NOTIFY_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
# Serveur MCP Prometheus optionnel :
# COMPOSE_PROFILES=prometheus
# PROMETHEUS_URL=http://prometheus:9090
EOF
    printf '%s\n' "$(env_get GARNISON_ADMIN_TOKEN)" >"$DIR/admin-token"
    chmod 600 "$DIR/.env" "$DIR/admin-token"
    umask 022
    ok "$(L ".env généré (secrets aléatoires, mode 600)" ".env generated (random secrets, mode 600)")"
  fi
}

# --- Réseaux et images -------------------------------------------------------------------------
networks() {
  step "$(L "Réseaux Docker" "Docker networks")"
  docker network inspect garnison-agents >/dev/null 2>&1 || docker network create --label garnison.managed=true garnison-agents >/dev/null
  docker network inspect garnison-tools >/dev/null 2>&1 || docker network create --label garnison.managed=true garnison-tools >/dev/null
  docker network inspect garnison-restricted >/dev/null 2>&1 || docker network create --internal --label garnison.managed=true garnison-restricted >/dev/null
  ok "$(L "garnison-agents, garnison-tools, garnison-restricted (interne, sans sortie)" "garnison-agents, garnison-tools, garnison-restricted (internal, no egress)")"
}

pull_images() {
  step "Images ($REGISTRY)"
  if [[ -n "$REGISTRY_USER" && -n "$REGISTRY_TOKEN_FILE" ]]; then
    docker login "${REGISTRY%%/*}" -u "$REGISTRY_USER" --password-stdin <"$REGISTRY_TOKEN_FILE" >/dev/null 2>&1 \
      || die "$(L "connexion au registre ${REGISTRY%%/*} refusée" "login to registry ${REGISTRY%%/*} refused")"
    ok "$(L "connecté à ${REGISTRY%%/*}" "logged in to ${REGISTRY%%/*}")"
  fi
  local entry remote canonical
  for entry in "${IMAGES[@]}"; do
    remote="$REGISTRY/${entry%%|*}"; canonical="${entry##*|}"
    docker pull -q "$remote" >/dev/null || die "$(L "image introuvable : $remote" "image not found: $remote")"
    docker tag "$remote" "$canonical"
    ok "$canonical"
  done
  compose pull -q db mcp >/dev/null 2>&1 || die "$(L "téléchargement de postgres ou d'agentgateway impossible" "cannot pull postgres or agentgateway")"
  ok "postgres, agentgateway"
}

# --- CLI ---------------------------------------------------------------------------------------
install_cli() {
  step "$(L "Commande gsn" "gsn command")"
  local target url
  url="http://$(env_get GARNISON_BIND):8740"; url="${url/0.0.0.0/127.0.0.1}"
  if [[ $EUID -eq 0 ]]; then target=/usr/local/bin/gsn; else mkdir -p "$HOME/.local/bin"; target="$HOME/.local/bin/gsn"; fi
  cat >"$target" <<EOF
#!/usr/bin/env bash
# gsn : la CLI Garnison, exécutée dans l'image du serveur (rien à installer sur l'hôte).
# Le dossier courant est monté : gsn apply -f mon-agent.yaml fonctionne comme attendu.
TTY=; [[ -t 0 && -t 1 ]] && TTY=-t
exec docker run --rm -i \$TTY --network host -v "\$PWD:/work" -w /work \\
  -e GARNISON_URL=$url -e GARNISON_TOKEN="\$(cat "$DIR/admin-token")" \\
  "\$(grep -E '^GARNISON_IMAGE=' "$DIR/.env" | cut -d= -f2-)" garnison "\$@"
EOF
  chmod 755 "$target"
  ok "$target"
  [[ ":$PATH:" == *":$(dirname "$target"):"* ]] || warn "$(L "ajoute $(dirname "$target") à ton PATH" "add $(dirname "$target") to your PATH")"
}

# --- Démarrage ---------------------------------------------------------------------------------
start() {
  step "$(L "Démarrage" "Starting")"
  compose up -d --remove-orphans >/dev/null 2>&1 || { compose up -d; die "$(L "échec du démarrage (voir ci-dessus)" "start failed (see above)")"; }
  local url
  url="http://$(env_get GARNISON_BIND):8740"; url="${url/0.0.0.0/127.0.0.1}"
  for _ in $(seq 1 90); do
    if curl -fsS "$url/healthz" >/dev/null 2>&1; then ok "$(L "API en ligne : $url" "API online: $url")"; return; fi
    sleep 2
  done
  compose ps
  die "$(L "l'API ne répond pas après 3 minutes (compose -p garnison logs server)" "the API does not answer after 3 minutes (compose -p garnison logs server)")"
}

summary() {
  local url; url="http://$(env_get GARNISON_BIND):8740"
  echo
  echo "${G}${B}$(L "Garnison est installé" "Garnison is installed")${N} $(L "en" "in") $(( $(date +%s) - START )) s."
  echo
  echo "  $(L "Tableau de bord :" "Dashboard:      ") ${B}$url/ui${N}"
  [[ "$(env_get GARNISON_BIND)" == "127.0.0.1" ]] && \
    echo "                    $(L "(local seulement : tunnel SSH, Tailscale ou reverse proxy HTTPS ; voir la doc)" "(local only: SSH tunnel, Tailscale or HTTPS reverse proxy; see the docs)")"
  echo "  $(L "Jeton admin     :" "Admin token:    ") ${B}cat $DIR/admin-token${N}   $(L "(connexion au tableau de bord et CLI)" "(dashboard and CLI sign-in)")"
  echo "  $(L "CLI             :" "CLI:            ") gsn get agents"
  echo
  echo "  $(L "Premier agent, 100 % local (Ollama) :" "First agent, 100% local (Ollama):")  gsn template install resumeur-local"
  echo "  $(L "Catalogue :" "Catalogue:")    gsn template list   $(L "(ou « Catalogue » dans le tableau de bord)" "(or \"Catalogue\" in the dashboard)")"
  local self="$DIR/install.sh"; [[ $EUID -eq 0 ]] && self="sudo $self"
  echo "  $(L "Sauvegarde :" "Backup:")   $self backup   $(L "(base + clé maître : sans elle, les secrets sont perdus)" "(database + master key: without it, secrets are lost)")"
}

# --- Sauvegarde et mise à jour -----------------------------------------------------------------
backup() {
  [[ -f "$DIR/.env" ]] || die "$(L "aucune installation dans $DIR" "no installation in $DIR")"
  step "$(L "Sauvegarde" "Backup")"
  local ts out
  ts="$(date +%Y%m%d-%H%M%S)"; out="$DIR/backups/garnison-$ts"
  mkdir -p "$out"; chmod 700 "$out"
  compose exec -T db pg_dump -U garnison garnison | gzip >"$out/base.sql.gz"
  ok "$(L "base" "database"): $out/base.sql.gz ($(du -h "$out/base.sql.gz" | cut -f1))"
  docker run --rm -v garnison_masterkey:/m:ro -v garnison_keys:/k:ro -v "$out:/out" \
    "$(env_get GARNISON_IMAGE)" sh -c "tar czf /out/cles.tar.gz -C / m k" 2>/dev/null \
    || docker run --rm --user 0 -v garnison_masterkey:/m:ro -v garnison_keys:/k:ro -v "$out:/out" \
         "$(env_get GARNISON_IMAGE)" sh -c "tar czf /out/cles.tar.gz -C / m k"
  cp "$DIR/.env" "$out/env"
  chmod 600 "$out"/*
  ok "$(L "clé maître, clé de signature et .env : $out/ (à copier hors de cette machine)" "master key, signing key and .env: $out/ (copy them off this machine)")"
}

upgrade() {
  [[ -f "$DIR/.env" ]] || die "$(L "aucune installation dans $DIR (lance d'abord ./install.sh)" "no installation in $DIR (run ./install.sh first)")"
  local from; from="$(env_get GARNISON_IMAGE)"
  step "$(L "Mise à jour" "Upgrade"): ${from##*:} → $VERSION"
  backup
  write_files
  pull_images
  env_set GARNISON_IMAGE "garnison/server:$VERSION"
  start
  ok "$(L "migrations de la base appliquées au démarrage ; agents recréés par le réconciliateur" "database migrations applied at start; agents recreated by the reconciler")"
  echo "${G}${B}$(L "Mise à jour terminée" "Upgrade complete")${N} $(L "en" "in") $(( $(date +%s) - START )) s. $(L "Retour arrière : restaurer backups/ (voir la doc)." "Rollback: restore backups/ (see the docs).")"
}

case "$CMD" in
  install) check_prereqs; write_files; networks; pull_images; install_cli; start; summary ;;
  upgrade) check_prereqs; upgrade ;;
  backup) backup ;;
  status) compose ps ;;
esac
