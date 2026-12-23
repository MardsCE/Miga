#!/usr/bin/env bash
# Multi-step tasks: the model searches as often as it wants before answering.
#   evals/agent.sh BENCHMARK TAG N RETRIEVER [extra harness options]
#   evals/agent.sh frames f1 50 search-stack
#   evals/agent.sh seal s1 50 search-stack --subset seal-hard
# Which model answers and which one grades: evals/.env.example
set -euo pipefail
cd "$(dirname "$0")/.."
bench=$1 tag=$2 n=$3 r=$4; shift 4
given=$(export -p | grep -E '^declare -x (MODEL|MODEL_URL|EFFORT|JUDGE|JUDGE_URL|TASKS)=' || true)
[ -f evals/.env ] && { set -a; . evals/.env; set +a; }
eval "$given"      # what the caller sets wins over the file
model=${MODEL:?set MODEL; see evals/.env.example}; url=${MODEL_URL-}
judge=${JUDGE:-$model}; judge_url=${JUDGE_URL-$url}
mkdir -p runs
log="runs/$bench-$tag-$r.log"
options=(--answerer "$model" --judge "$judge" --allow-nonreference-judge)
# effort none: otherwise a local model's reasoning can end up glued to the answer (see README)
[ -z "$url" ] || options+=(--answerer-base-url "$url")
[ -z "$judge_url" ] || options+=(--judge-base-url "$judge_url" --judge-reasoning-effort none)
effort=${EFFORT-${url:+none}}
[ -z "$effort" ] || options+=(--reasoning-effort "$effort")
attempt() {   # three searches at a time for every variant
  evals/.venv/bin/python evals/bench.py "$bench" --retriever "$r" "${options[@]}" \
    --limit "$n" --concurrency "${TASKS:-8}" --concurrency-search 3 --cache evals/.datasets --trace \
    --tag "$tag-$r" "$@" > "$log" 2>&1
}
# The harness first checks that the model calls the tool; without reasoning it often just answers (it asks for the capital of France).
for _ in $(seq 40); do
  attempt "$@" && exit
  grep -q "preflight failed" "$log" || exit 1
done
exit 1
