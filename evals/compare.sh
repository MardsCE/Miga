#!/usr/bin/env bash
# Every variant on the same questions:  evals/compare.sh BENCHMARK TAG N [harness options]
# One after another: together they would compete for the model, and each question has a time limit. They share one IP, so
# the rivals go first (any wear falls on us) and there is a PAUSE between variants for the search engines to calm down.
set -uo pipefail
cd "$(dirname "$0")/.."
b=$1 t=$2 n=$3 first=1; shift 3
for r in ${VARIANTS:-ddgs searxng-same search-stack search-stack-pages no-search}; do
  [ -n "$first" ] || sleep "${PAUSE:-300}"
  first=
  s=$(date +%s); evals/agent.sh "$b" "$t" "$n" "$r" "$@"; echo "$r exit=$? $(($(date +%s) - s))s"
done
