#!/usr/bin/env bash
# The rivals that need a server, each in a throwaway container bound to localhost.
#   evals/rivals.sh          start them
#   evals/rivals.sh remove   delete them
#
#   :18995  SearXNG as it installs, with the one change agents need (allow JSON)
#   :18996  the same, but with only the engines search-stack uses: what is left is what our own layer adds
#   :18997  wigolo, another local search server for agents (AGPL-3.0), with Chrome installed
set -euo pipefail
cd "$(dirname "$0")/.."
docker rm -fv eval-searxng eval-searxng-same eval-wigolo >/dev/null 2>&1 || true
[ "${1:-}" = remove ] && exit
image=$(grep -om1 'searxng/searxng@sha256:[0-9a-f]*' compose.yml)
searxng() {   # name port, settings on stdin
  local dir; dir=$(mktemp -d); chmod 755 "$dir"; cat > "$dir/settings.yml"
  docker run -d --name "$1" -p "127.0.0.1:$2:8080" -v "$dir:/etc/searxng" \
    -e SEARXNG_SECRET="$(openssl rand -hex 32)" "$image" >/dev/null
}
searxng eval-searxng 18995 <<'YML'
use_default_settings: true
server: {limiter: false}
search: {formats: [html, json]}
YML
searxng eval-searxng-same 18996 <<'YML'
use_default_settings:
  engines: {keep_only: [yahoo, yandex, duckduckgo, brave]}
server: {limiter: false}
search: {formats: [html, json]}
engines:   # Yahoo, Yandex and Brave ship disabled
  - {name: yahoo, disabled: false}
  - {name: yandex, disabled: false}
  - {name: duckduckgo, disabled: false}
  - {name: brave, disabled: false}
YML
# wigolo's last resort is Bing through an installed Chrome, which its image lacks. Without it, it finds almost nothing on a
# network where Bing and DuckDuckGo turn away plain requests. Chrome's own sandbox needs Playwright's seccomp profile.
docker build -q -t eval-wigolo - >/dev/null <<'DOCKER'
FROM ghcr.io/knockoutez/wigolo:0.4.0-full
USER root
RUN ./node_modules/.bin/playwright install --with-deps chrome
USER node
DOCKER
profile=$(mktemp)
curl -fsS https://raw.githubusercontent.com/microsoft/playwright/v1.56.1/utils/docker/seccomp_profile.json -o "$profile"
docker run -d --init --name eval-wigolo -p 127.0.0.1:18997:3333 --security-opt "seccomp=$profile" --memory 6g --shm-size 1g \
  -e WIGOLO_SERVE_ALLOW_UNAUTHENTICATED=1 eval-wigolo serve --host 0.0.0.0 --port 3333 >/dev/null
for url in 18995/healthz 18996/healthz 18997/health; do
  curl -sf -o /dev/null --retry 60 --retry-delay 1 --retry-all-errors --max-time 90 "http://127.0.0.1:$url" || { echo "✗ $url" >&2; exit 1; }
done
