#!/usr/bin/env bash
# ./install.sh                    start the service (also: update it after a git pull)
# ./install.sh hermes             and make it Hermes' search and page reader
# ./install.sh openclaw           and connect it to OpenClaw
# ./install.sh remove hermes      disconnect it and restore the previous backends (same for openclaw)
# ./install.sh remove             stop the service; add --data to delete its cache too
# Any other agent: MCP at http://127.0.0.1:8890/mcp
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
    *'"results"'*) echo "✓ search-stack is searching at $url" ;;
    *) fail "unexpected answer at $url: ${r:0:120}" ;;
  esac
}

# Remembers a setting's value the first time, so that `remove` can put it back.
remember() { mkdir -p .previous; [ -e ".previous/$1" ] || printf %s "$2" > ".previous/$1"; }

hermes_get() { hermes config get "$1" 2>/dev/null || true; }

connect_hermes() {
  need hermes
  local dir="${HERMES_HOME:-$HOME/.hermes}/plugins/search-stack" k
  mkdir -p "$dir"; cp plugins/hermes/plugin.yaml plugins/hermes/__init__.py "$dir/"
  hermes plugins enable search-stack --no-allow-tool-override
  for k in web.search_backend web.extract_backend; do
    remember "hermes.$k" "$(hermes_get $k)"
    hermes config set $k search-stack
  done
  # Otherwise Hermes sends whatever fails here (the query, or the address of the page) to hosted services.
  remember hermes.web.keyless_rescue "$(hermes_get web.keyless_rescue)"
  hermes config set web.keyless_rescue false
  [ "$(address)" = http://127.0.0.1:8890 ] || echo "! Set SEARCH_STACK_URL=$(address) in Hermes' environment."
  echo "✓ Hermes uses search-stack. Restart open sessions and the gateway. To undo: ./install.sh remove hermes"
}

remove_hermes() {
  need hermes
  local k old
  for k in web.search_backend web.extract_backend; do
    [ "$(hermes_get $k)" = search-stack ] || continue
    old=$(cat ".previous/hermes.$k" 2>/dev/null || true)
    if [ -n "$old" ] && [ "$old" != search-stack ]; then hermes config set $k "$old"; else hermes config unset $k; fi
  done
  if [ -e .previous/hermes.web.keyless_rescue ]; then
    old=$(cat .previous/hermes.web.keyless_rescue)
    if [ -n "$old" ]; then hermes config set web.keyless_rescue "$old"; else hermes config unset web.keyless_rescue; fi
  fi
  hermes plugins disable search-stack || true
  rm -rf "${HERMES_HOME:-$HOME/.hermes}/plugins/search-stack" .previous/hermes.*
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
  if openclaw config set tools.web.search.provider search-stack >/dev/null 2>&1; then
    remember openclaw.search "$old"; tools="web_search and local_web_read"
  fi
  # web_fetch downloads every page by itself, whatever is installed. With both, the agent would keep using it.
  remember openclaw.fetch "$(openclaw_get tools.web.fetch.enabled)"
  openclaw config set tools.web.fetch.enabled false >/dev/null
  [ "$(address)" = http://127.0.0.1:8890 ] || echo "! Run: openclaw config set plugins.entries.search-stack.config.baseUrl $(address)"
  echo "✓ OpenClaw uses search-stack through $tools; web_fetch is off. Restart the gateway. To undo: ./install.sh remove openclaw"
}

remove_openclaw() {
  need openclaw
  local old
  if [ "$(openclaw_get tools.web.search.provider)" = search-stack ]; then
    old=$(cat .previous/openclaw.search 2>/dev/null || true)
    if [ -n "$old" ] && [ "$old" != search-stack ]; then openclaw config set tools.web.search.provider "$old"; else openclaw config unset tools.web.search.provider; fi
  fi
  if [ -e .previous/openclaw.fetch ]; then
    old=$(cat .previous/openclaw.fetch)
    if [ -n "$old" ]; then openclaw config set tools.web.fetch.enabled "$old"; else openclaw config unset tools.web.fetch.enabled; fi
  fi
  openclaw plugins uninstall search-stack --force || openclaw plugins disable search-stack
  # Old versions leave both behind, and refuse to start if the setting outlives the files.
  openclaw config unset plugins.entries.search-stack >/dev/null 2>&1 || true
  rm -rf "${OPENCLAW_STATE_DIR:-$HOME/.openclaw}/extensions/search-stack"
  rm -f .previous/openclaw.*
  echo "✓ Disconnected from OpenClaw. Restart the gateway."
}

case "${1:-} ${2:-}" in
  " ") service ;;
  "hermes ") service; connect_hermes ;;
  "openclaw ") service; connect_openclaw ;;
  "remove hermes") remove_hermes ;;
  "remove openclaw") remove_openclaw ;;
  "remove ") docker compose down; echo "✓ Stopped. The cache is kept; to delete it: ./install.sh remove --data" ;;
  "remove --data") docker compose down --volumes; echo "✓ Stopped, and its cache deleted." ;;
  *) sed -n '2,7s/^# //p' "$0"; exit 2 ;;
esac
