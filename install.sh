#!/usr/bin/env bash
# ./install.sh                    start the service, and list the agents found on this machine
# ./install.sh claude codex       and connect those agents
# ./install.sh all                and connect every agent found
# ./install.sh remove claude      disconnect it and put back what it had (or: remove all)
# ./install.sh remove             stop the service; add --data to delete its cache too
#
# Agents: claude (Claude Code), claude-desktop, codex, opencode, gemini, cursor, vscode, hermes, openclaw
# Anything else: https://github.com/MardsCE/miga/blob/HEAD/docs/connect.md
#
# Without a copy of the repository, the same:  curl -fsSL ADDRESS/install.sh | bash -s claude codex
# It keeps what it needs in ~/.miga. To update, run that again. In a copy of the repository, it runs the code that is there.
set -euo pipefail
RELEASE=${MIGA_RELEASE:-https://github.com/MardsCE/miga/releases/latest/download}
DOCS=https://github.com/MardsCE/miga/blob/HEAD/docs

if [ ! -f "${BASH_SOURCE[0]:-}" ]; then     # it came through a pipe: get a folder, and go on from there
  dir=${MIGA_HOME:-$HOME/.miga}; mkdir -p "$dir"
  for f in compose.yml install.sh; do
    curl -fsSL --retry 3 "$RELEASE/$f" -o "$dir/$f.new" || { echo "✗ could not download $RELEASE/$f" >&2; exit 1; }
  done
  chmod +x "$dir/install.sh.new"
  for f in compose.yml install.sh; do mv "$dir/$f.new" "$dir/$f"; done
  exec bash "$dir/install.sh" "$@" < /dev/null
fi

cd "$(dirname "${BASH_SOURCE[0]}")"
ME=$PWD/install.sh; case $ME in "$HOME"/*) ME="~${ME#"$HOME"}" ;; esac     # how to call it, in the messages
IMAGE=$(sed -n 's/^ *image: *\(ghcr\.io[^ ]*\).*/\1/p' compose.yml)
fail() { echo "✗ $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null || fail "cannot find the command $1"; }
# A setting, as compose sees it: the environment first, then .env.
setting() { local v=${!1:-}; [ -n "$v" ] || [ ! -f .env ] || v=$(sed -n "s/^$1=\([^ #]*\).*/\1/p" .env | tail -1); printf %s "$v"; }
container() { docker compose ps -a --format '{{.Name}}' server; }

address() {
  local host port; host=$(setting MIGA_BIND); port=$(setting MIGA_PORT)
  case $host in "" | 0.0.0.0) host=127.0.0.1 ;; esac
  echo "http://$host:${port:-8890}"
}

# at_least 2.20.2 VERSION
at_least() { printf '%s\n%s\n' "$1" "${2#v}" | awk -F'[.+-]' '{v[NR]=$1*1000000+$2*1000+$3} END {exit !(v[2]>=v[1])}'; }

check_docker() {
  command -v docker >/dev/null || fail "Docker is missing. Install it and run this again: https://docs.docker.com/get-started/get-docker/"
  local v; v=$(docker version --format '{{.Server.Version}}' 2>/dev/null) ||
    fail "Docker does not answer. Start it (Docker Desktop, or: sudo systemctl start docker). If it is running, your user may not have permission: https://docs.docker.com/engine/install/linux-postinstall/"
  at_least 25 "$v" || fail "Docker 25 or newer is needed; this one is $v"
  v=$(docker compose version --short 2>/dev/null) || fail "Docker Compose is missing: https://docs.docker.com/compose/install/"
  at_least 2.20.2 "$v" || fail "Docker Compose 2.20.2 or newer is needed; this one is $v"
}

# If another program has the port, take the next free one and remember it.
choose_port() {
  [ -z "$(docker compose ps -q server 2>/dev/null)" ] || return 0
  local first port; first=$(setting MIGA_PORT); first=${first:-8890}; port=$first
  while (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do
    port=$((port + 1)); [ $port -le $((first + 20)) ] || fail "ports $first to $port are all taken. Put a free one in $PWD/.env: MIGA_PORT=..."
  done
  [ "$port" = "$first" ] || { echo "MIGA_PORT=$port" >> .env; echo "! Another program uses port $first, so Miga takes $port (written in $PWD/.env)"
    [ -z "$(container)" ] || echo "! Its address has changed: connect your agents again"; }
}

service() {
  check_docker; need curl; choose_port
  [ ! -f Dockerfile ] || docker build -t "$IMAGE" . || fail "could not build the image"
  docker compose up -d --wait --remove-orphans || fail "it did not start; see: docker compose -p miga logs"
  # A real search: a running container does not tell whether this network is allowed to search.
  local url r; url=$(address)
  r=$(curl -sS -m 60 "$url/search?q=wikipedia&limit=3") || fail "no answer at $url (if MIGA_BIND is a specific address, add it to MIGA_HOSTS)"
  case $r in
    *'"error"'*) echo "! It is running, but the search engines are not answering this network right now. Details: $url/health" ;;
    *'"results"'*) echo "✓ Miga is searching at $url" ;;
    *) fail "unexpected answer at $url: ${r:0:120}" ;;
  esac
}

# ── Agents that take an MCP server ──
MCP_AGENTS="claude claude-desktop codex opencode gemini cursor vscode"

# Where a desktop program keeps its settings: on Linux and on macOS.
settings_dir() { if [ "$(uname)" = Darwin ]; then echo "$HOME/Library/Application Support/$1"; else echo "${XDG_CONFIG_HOME:-$HOME/.config}/$1"; fi; }

found() {
  case $1 in
    cursor) [ -d "$HOME/.cursor" ] ;;
    claude-desktop) [ -d "$(settings_dir Claude)" ] ;;
    vscode) command -v code ;;
    *) command -v "$1" ;;
  esac >/dev/null 2>&1
}

# edit_json FILE PATH/TO/KEY [VALUE]: sets a key, or deletes it, and keeps the rest. It uses the Python of our own image.
edit_json() {
  local new
  if [ ! -s "$1" ]; then
    [ $# = 3 ] || return 0
    mkdir -p "$(dirname "$1")"; echo '{}' > "$1"
  fi
  new=$(docker run --rm -i --network none --entrypoint .venv/bin/python "$IMAGE" -c '
import json, sys
d = n = json.load(sys.stdin)
*path, last = sys.argv[1].split("/")
for k in path: n = n.setdefault(k, {})
if len(sys.argv) > 2: n[last] = json.loads(sys.argv[2])
else: n.pop(last, None)
print(json.dumps(d, indent=2, ensure_ascii=False))' "${@:2}" < "$1" 2>/dev/null) || fail "could not edit $1 (does it have comments?). By hand: $DOCS/connect.md"
  [ -e "$1.before-miga" ] || cp -p "$1" "$1.before-miga"
  printf '%s\n' "$new" > "$1"
}

connect_mcp() {
  local url; url=$(address)/mcp
  case $1 in
    claude) claude mcp remove --scope user miga >/dev/null 2>&1 || true
            claude mcp add --scope user --transport http miga "$url" >/dev/null ;;
    codex) codex mcp add miga --url "$url" >/dev/null 2>&1 ;;
    opencode) opencode mcp add --global miga --url "$url" >/dev/null ;;
    gemini) gemini mcp add --scope user --transport http miga "$url" >/dev/null ;;
    vscode) code --add-mcp "{\"name\":\"miga\",\"type\":\"http\",\"url\":\"$url\"}" >/dev/null ;;
    cursor) edit_json "$HOME/.cursor/mcp.json" mcpServers/miga "{\"url\":\"$url\"}" ;;
    # It only starts commands, so it goes in through the container.
    claude-desktop) edit_json "$(settings_dir Claude)/claude_desktop_config.json" mcpServers/miga \
      "{\"command\":\"docker\",\"args\":[\"exec\",\"-i\",\"$(container)\",\".venv/bin/python\",\"-m\",\"miga\",\"stdio\"]}" ;;
  esac || fail "$1 did not accept it. By hand: $DOCS/connect.md"
  echo "✓ $1 has web_search and web_read. Restart its open sessions. To undo: $ME remove $1"
}

remove_mcp() {
  case $1 in
    claude) claude mcp remove --scope user miga >/dev/null ;;
    codex) codex mcp remove miga >/dev/null 2>&1 ;;
    gemini) gemini mcp remove --scope user miga >/dev/null ;;
    opencode) edit_json "${XDG_CONFIG_HOME:-$HOME/.config}/opencode/opencode.json" mcp/servers/miga ;;
    vscode) edit_json "$(settings_dir Code)/User/mcp.json" servers/miga ;;
    cursor) edit_json "$HOME/.cursor/mcp.json" mcpServers/miga ;;
    claude-desktop) edit_json "$(settings_dir Claude)/claude_desktop_config.json" mcpServers/miga ;;
  esac || true
  echo "✓ Disconnected from $1."
}

# ── Agents with a plugin of ours ──
# The plugin comes out of the running service, so both are always the same version.
plugin() { mkdir -p "$2"; docker cp "$(container):/app/plugins/$1/." "$2" >/dev/null; }

# Remembers a setting's value the first time, so that `remove` can put it back.
remember() { mkdir -p .previous; [ -e ".previous/$1" ] || printf %s "$2" > ".previous/$1"; }

hermes_get() { hermes config get "$1" 2>/dev/null || true; }

connect_hermes() {
  need hermes
  local dir="${HERMES_HOME:-$HOME/.hermes}/plugins/miga" k
  plugin hermes "$dir"
  hermes plugins enable miga --no-allow-tool-override
  for k in web.search_backend web.extract_backend; do
    remember "hermes.$k" "$(hermes_get $k)"
    hermes config set $k miga
  done
  # Otherwise Hermes sends whatever fails here (the query, or the address of the page) to hosted services.
  remember hermes.web.keyless_rescue "$(hermes_get web.keyless_rescue)"
  hermes config set web.keyless_rescue false
  [ "$(address)" = http://127.0.0.1:8890 ] || echo "! Set MIGA_URL=$(address) in Hermes' environment."
  echo "✓ Hermes uses Miga. Restart open sessions and the gateway. To undo: $ME remove hermes"
}

remove_hermes() {
  need hermes
  local k old
  for k in web.search_backend web.extract_backend; do
    [ "$(hermes_get $k)" = miga ] || continue
    old=$(cat ".previous/hermes.$k" 2>/dev/null || true)
    if [ -n "$old" ] && [ "$old" != miga ]; then hermes config set $k "$old"; else hermes config unset $k; fi
  done
  if [ -e .previous/hermes.web.keyless_rescue ]; then
    old=$(cat .previous/hermes.web.keyless_rescue)
    if [ -n "$old" ]; then hermes config set web.keyless_rescue "$old"; else hermes config unset web.keyless_rescue; fi
  fi
  hermes plugins disable miga || true
  rm -rf "${HERMES_HOME:-$HOME/.hermes}/plugins/miga" .previous/hermes.*
  echo "✓ Disconnected from Hermes. Restart open sessions and the gateway."
}

openclaw_get() { openclaw config get "$1" 2>/dev/null | tail -1 | grep -E '^[A-Za-z0-9_-]+$' || true; }

connect_openclaw() {
  need openclaw
  local help o tools="local_web_search and local_web_read" options=()
  help=$(openclaw plugins install --help 2>&1)
  for o in --force --accept-capabilities; do case $help in *"$o"*) options+=("$o") ;; esac; done
  plugin openclaw .plugins/openclaw
  openclaw plugins install "$PWD/.plugins/openclaw" ${options[@]+"${options[@]}"}
  # Versions with web providers take it as the backend of web_search; older ones get a second tool instead.
  local old; old=$(openclaw_get tools.web.search.provider)
  if openclaw config set tools.web.search.provider miga >/dev/null 2>&1; then
    remember openclaw.search "$old"; tools="web_search and local_web_read"
  fi
  # web_fetch downloads every page by itself, whatever is installed. With both, the agent would keep using it.
  remember openclaw.fetch "$(openclaw_get tools.web.fetch.enabled)"
  openclaw config set tools.web.fetch.enabled false >/dev/null
  [ "$(address)" = http://127.0.0.1:8890 ] || echo "! Run: openclaw config set plugins.entries.miga.config.baseUrl $(address)"
  echo "✓ OpenClaw uses Miga through $tools; web_fetch is off. Restart the gateway. To undo: $ME remove openclaw"
}

remove_openclaw() {
  need openclaw
  local old
  if [ "$(openclaw_get tools.web.search.provider)" = miga ]; then
    old=$(cat .previous/openclaw.search 2>/dev/null || true)
    if [ -n "$old" ] && [ "$old" != miga ]; then openclaw config set tools.web.search.provider "$old"; else openclaw config unset tools.web.search.provider; fi
  fi
  if [ -e .previous/openclaw.fetch ]; then
    old=$(cat .previous/openclaw.fetch)
    if [ -n "$old" ]; then openclaw config set tools.web.fetch.enabled "$old"; else openclaw config unset tools.web.fetch.enabled; fi
  fi
  openclaw plugins uninstall miga --force || openclaw plugins disable miga
  # Old versions leave both behind, and refuse to start if the setting outlives the files.
  openclaw config unset plugins.entries.miga >/dev/null 2>&1 || true
  rm -rf "${OPENCLAW_STATE_DIR:-$HOME/.openclaw}/extensions/miga"
  rm -f .previous/openclaw.*
  echo "✓ Disconnected from OpenClaw. Restart the gateway."
}

ALL="$MCP_AGENTS hermes openclaw"
known() { case " $ALL " in *" $1 "*) ;; *) fail "unknown agent: $1. Known: $ALL. Any other: $DOCS/connect.md" ;; esac; }
here() { local a; for a in $ALL; do ! found "$a" || printf '%s ' "$a"; done; }

# each connect|remove AGENT...: one that fails does not stop the others.
each() {
  local action=$1 a failed=0; shift
  for a in "$@"; do known "$a"; done
  for a in "$@"; do
    found "$a" || { echo "✗ $a is not on this machine" >&2; failed=1; continue; }
    bash ./install.sh --one "$action" "$a" || failed=1      # a process of its own, so that it stops at its first error
  done
  return $failed
}

case "${1:-}" in
  "") service
      agents=$(here)
      [ -z "$agents" ] || echo "  Agents found here: $agents
  Connect one with $ME ${agents%% *}, or all of them with $ME all"
      echo "  Any other: $DOCS/connect.md" ;;
  all) service; each connect $(here) ;;
  remove)
    case "${2:-}" in
      "") docker compose down; echo "✓ Stopped. The cache is kept; to delete it: $ME remove --data" ;;
      --data) docker compose down --volumes; echo "✓ Stopped, and its cache deleted." ;;
      all) each remove $(here) ;;
      *) shift; each remove "$@" ;;
    esac ;;
  --one) case $3 in hermes | openclaw) "$2_$3" ;; *) "$2_mcp" "$3" ;; esac ;;
  -*) sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 2 ;;
  *) for a in "$@"; do known "$a"; done; service; each connect "$@" ;;
esac
