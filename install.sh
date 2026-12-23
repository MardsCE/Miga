#!/usr/bin/env bash
# ./install.sh                    start the service, and list the agents found on this machine (also: update it after a git pull)
# ./install.sh claude codex       and connect those agents
# ./install.sh all                and connect every agent found
# ./install.sh remove claude      disconnect it and put back what it had (or: remove all)
# ./install.sh remove             stop the service; add --data to delete its cache too
#
# Agents: claude (Claude Code), claude-desktop, codex, opencode, gemini, cursor, vscode, hermes, openclaw
# Anything else: docs/connect.md
set -euo pipefail
cd "$(dirname "$0")"
fail() { echo "✗ $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null || fail "cannot find the command $1"; }
setting() { [ -f .env ] && sed -n "s/^$1=\([^ #]*\).*/\1/p" .env | tail -1; return 0; }

address() {
  local host; host=$(setting BIND)
  case $host in "" | 0.0.0.0) host=127.0.0.1 ;; esac
  local port; port=$(setting PORT)
  echo "http://$host:${port:-8890}"
}

service() {
  docker compose version >/dev/null 2>&1 || fail "Docker with the compose plugin is required"
  if [ ! -f .env ]; then
    (umask 077; sed "s/^SEARXNG_SECRET=.*/SEARXNG_SECRET=$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')/" .env.example > .env)
  fi
  export SETTINGS_SUM; SETTINGS_SUM=$(cksum < searxng/settings.yml | tr ' ' -)
  docker compose up -d --build --wait --remove-orphans || fail "it did not start; see: docker compose logs"
  # A real search: a running container does not tell whether this network is allowed to search.
  local url r; url=$(address)
  r=$(curl -sS -m 60 "$url/search?q=wikipedia&limit=3") || fail "no answer at $url (if BIND is a specific address, add it to HOSTS)"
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
  new=$(docker run --rm -i --network none --entrypoint .venv/bin/python miga-server -c '
import json, sys
d = n = json.load(sys.stdin)
*path, last = sys.argv[1].split("/")
for k in path: n = n.setdefault(k, {})
if len(sys.argv) > 2: n[last] = json.loads(sys.argv[2])
else: n.pop(last, None)
print(json.dumps(d, indent=2, ensure_ascii=False))' "${@:2}" < "$1" 2>/dev/null) || fail "could not edit $1 (does it have comments?). By hand: docs/connect.md"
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
      '{"command":"docker","args":["exec","-i","miga-server-1",".venv/bin/python","-m","miga","stdio"]}' ;;
  esac || fail "$1 did not accept it. By hand: docs/connect.md"
  echo "✓ $1 has web_search and web_read. Restart its open sessions. To undo: ./install.sh remove $1"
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
# Remembers a setting's value the first time, so that `remove` can put it back.
remember() { mkdir -p .previous; [ -e ".previous/$1" ] || printf %s "$2" > ".previous/$1"; }

hermes_get() { hermes config get "$1" 2>/dev/null || true; }

connect_hermes() {
  need hermes
  local dir="${HERMES_HOME:-$HOME/.hermes}/plugins/miga" k
  mkdir -p "$dir"; cp plugins/hermes/plugin.yaml plugins/hermes/__init__.py "$dir/"
  hermes plugins enable miga --no-allow-tool-override
  for k in web.search_backend web.extract_backend; do
    remember "hermes.$k" "$(hermes_get $k)"
    hermes config set $k miga
  done
  # Otherwise Hermes sends whatever fails here (the query, or the address of the page) to hosted services.
  remember hermes.web.keyless_rescue "$(hermes_get web.keyless_rescue)"
  hermes config set web.keyless_rescue false
  [ "$(address)" = http://127.0.0.1:8890 ] || echo "! Set MIGA_URL=$(address) in Hermes' environment."
  echo "✓ Hermes uses Miga. Restart open sessions and the gateway. To undo: ./install.sh remove hermes"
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
  openclaw plugins install "$PWD/plugins/openclaw" ${options[@]+"${options[@]}"}
  # Versions with web providers take it as the backend of web_search; older ones get a second tool instead.
  local old; old=$(openclaw_get tools.web.search.provider)
  if openclaw config set tools.web.search.provider miga >/dev/null 2>&1; then
    remember openclaw.search "$old"; tools="web_search and local_web_read"
  fi
  # web_fetch downloads every page by itself, whatever is installed. With both, the agent would keep using it.
  remember openclaw.fetch "$(openclaw_get tools.web.fetch.enabled)"
  openclaw config set tools.web.fetch.enabled false >/dev/null
  [ "$(address)" = http://127.0.0.1:8890 ] || echo "! Run: openclaw config set plugins.entries.miga.config.baseUrl $(address)"
  echo "✓ OpenClaw uses Miga through $tools; web_fetch is off. Restart the gateway. To undo: ./install.sh remove openclaw"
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
known() { case " $ALL " in *" $1 "*) ;; *) fail "unknown agent: $1. Known: $ALL. Any other: docs/connect.md" ;; esac; }
here() { local a; for a in $ALL; do ! found "$a" || printf '%s ' "$a"; done; }

# each connect|remove AGENT...: one that fails does not stop the others.
each() {
  local action=$1 a failed=0; shift
  for a in "$@"; do known "$a"; done
  for a in "$@"; do
    found "$a" || { echo "✗ $a is not on this machine" >&2; failed=1; continue; }
    ./install.sh --one "$action" "$a" || failed=1      # a process of its own, so that it stops at its first error
  done
  return $failed
}

case "${1:-}" in
  "") service
      agents=$(here)
      [ -z "$agents" ] || echo "  Agents found here: $agents
  Connect one with ./install.sh ${agents%% *}, or all of them with ./install.sh all"
      echo "  Any other: docs/connect.md" ;;
  all) service; each connect $(here) ;;
  remove)
    case "${2:-}" in
      "") docker compose down; echo "✓ Stopped. The cache is kept; to delete it: ./install.sh remove --data" ;;
      --data) docker compose down --volumes; echo "✓ Stopped, and its cache deleted." ;;
      all) each remove $(here) ;;
      *) shift; each remove "$@" ;;
    esac ;;
  --one) case $3 in hermes | openclaw) "$2_$3" ;; *) "$2_mcp" "$3" ;; esac ;;
  -*) sed -n '2,9s/^# \{0,1\}//p' "$0"; exit 2 ;;
  *) for a in "$@"; do known "$a"; done; service; each connect "$@" ;;
esac
