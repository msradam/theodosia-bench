#!/usr/bin/env bash
# Stage 0/1 smoke: run stock tau2 baseline (no FSM, no custom agent) on a small
# telecom task set, then classify the failures by shape. No Theodosia code is
# involved; this measures the baseline the FSM would later be compared against.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
export TAU2_DATA_DIR="$ROOT/vendor/tau2-bench/data"
if [ -f .env ]; then set -a; . ./.env; set +a; fi

: "${AGENT_LLM:?set AGENT_LLM to a litellm model string, e.g. AGENT_LLM=anthropic/claude-opus-4-8 (a mid-tier model surfaces more procedure failures to analyze)}"
USER_LLM="${USER_LLM:-gpt-4.1}"
DOMAIN="${DOMAIN:-telecom}"
TASK_SET="${TASK_SET:-telecom_small}"
NUM_TASKS="${NUM_TASKS:-5}"
NUM_TRIALS="${NUM_TRIALS:-1}"
MAX_CONCURRENCY="${MAX_CONCURRENCY:-4}"
MAX_STEPS="${MAX_STEPS:-50}"

slug=$(printf '%s' "$AGENT_LLM" | tr '/:.' '___')
RUN="smoke_${DOMAIN}_${slug}_t${NUM_TASKS}x${NUM_TRIALS}"

echo ">> baseline: agent=$AGENT_LLM user=$USER_LLM domain=$DOMAIN set=$TASK_SET tasks=$NUM_TASKS trials=$NUM_TRIALS"
"$ROOT/.venv/bin/tau2" run \
  --domain "$DOMAIN" \
  --task-set-name "$TASK_SET" \
  --num-tasks "$NUM_TASKS" \
  --num-trials "$NUM_TRIALS" \
  --agent llm_agent \
  --agent-llm "$AGENT_LLM" \
  --user-llm "$USER_LLM" \
  --max-steps "$MAX_STEPS" \
  --max-concurrency "$MAX_CONCURRENCY" \
  --seed 0 \
  --save-to "$RUN"

SAVED="$TAU2_DATA_DIR/simulations/$RUN.json"
if [ ! -f "$SAVED" ]; then
  SAVED=$(ls -t "$TAU2_DATA_DIR"/simulations/*"$RUN"*.json 2>/dev/null | head -1 || true)
fi
[ -n "${SAVED:-}" ] && [ -f "$SAVED" ] || { echo "could not find saved results under $TAU2_DATA_DIR/simulations/"; exit 1; }

mkdir -p "$ROOT/results/runs"
cp "$SAVED" "$ROOT/results/runs/$RUN.json"
echo ">> results: results/runs/$RUN.json"
"$ROOT/.venv/bin/python" "$ROOT/harness/analyze_baseline.py" "$ROOT/results/runs/$RUN.json"
