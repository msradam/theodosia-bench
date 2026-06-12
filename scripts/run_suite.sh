#!/usr/bin/env bash
# Overnight suite: raw vs FSM-gate A/B across a capability-spread panel of
# Together-hosted models, retail, with a pinned Anthropic Haiku user simulator.
# Sequential (one model's full A/B at a time) for clean monitoring and resume.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

MODELS=(
  "Qwen/Qwen2.5-7B-Instruct-Turbo"
  "meta-llama/Llama-3.3-70B-Instruct-Turbo"
  "Qwen/Qwen3-235B-A22B-Instruct-2507-tput"
)

export NUM_TASKS="${NUM_TASKS:-12}"
export TRIALS="${TRIALS:-4}"
export MAX_STEPS="${MAX_STEPS:-40}"
export MAX_CONC="${MAX_CONC:-6}"
export TEMPERATURE="${TEMPERATURE:-0.7}"
export SEED="${SEED:-300}"

echo "######## SUITE START $(date '+%F %T') | tasks=$NUM_TASKS trials=$TRIALS steps=$MAX_STEPS conc=$MAX_CONC ########"
for m in "${MODELS[@]}"; do
  echo "################ MODEL: $m ################"
  MODEL="$m" "$ROOT/scripts/retail_ab_hosted.sh" || echo "!!!! MODEL $m FAILED, continuing !!!!"
done
echo "######## SUITE COMPLETE $(date '+%F %T') ########"
echo "######## AGGREGATE ########"
"$ROOT/.venv/bin/python" "$ROOT/harness/suite_report.py" "$ROOT/results/runs" retail || true
