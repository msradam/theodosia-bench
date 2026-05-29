#!/usr/bin/env bash
# Stage 0/1 smoke: run stock tau2 baseline (no FSM, no custom agent) on a small
# telecom task set, then classify the failures by shape. No Theodosia code is
# involved; this measures the baseline the FSM would later be compared against.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
export TAU2_DATA_DIR="$ROOT/vendor/tau2-bench/data"
if [ -f .env ]; then set -a; . ./.env; set +a; fi

# litellm's native together_ai provider drops tools/tool_choice, which breaks
# tau2's function-calling agent. Together also exposes an OpenAI-compatible
# endpoint that passes tools through, so route Together models via the openai
# provider (use AGENT_LLM=openai/<together-model-id>). Bridges only when a
# Together key is present and no real OpenAI key is set.
if [ -n "${TOGETHER_API_KEY:-}" ] && [ -z "${OPENAI_API_KEY:-}" ]; then
  export OPENAI_API_KEY="$TOGETHER_API_KEY"
  export OPENAI_BASE_URL="${OPENAI_BASE_URL:-https://api.together.xyz/v1}"
fi

: "${AGENT_LLM:?set AGENT_LLM to a litellm model string, e.g. AGENT_LLM=openai/moonshotai/Kimi-K2.6 (Together via the openai-compatible route); a mid-tier model surfaces more procedure failures to analyze}"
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
