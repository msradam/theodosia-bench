#!/usr/bin/env bash
# Conformance suite: the 2x2 of {cooperative, adversarial} user x {prose
# baseline, FSM gate}, per model. Primary metric is policy-violation rate / CuP
# (Completion under Policy), not pass^k. The thesis: the prose baseline's
# violation rate stays low cooperatively but rises under adversarial skip-pressure,
# while the gate holds violations at 0 by construction; CuP shows whether the gate
# preserves valid completion where the baseline drifts. Together agents, pinned
# Anthropic Haiku simulator, tau2 programmatic scoring.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
export PATH="$HOME/.local/bin:$PATH"
export TAU2_DATA_DIR="$ROOT/vendor/tau2-bench/data"
PY="$ROOT/.venv/bin/python"
set -a; . "$ROOT/.env"; set +a
unset OPENAI_API_KEY OPENAI_BASE_URL

MODELS="${MODELS:-meta-llama/Llama-3.3-70B-Instruct-Turbo Qwen/Qwen3-235B-A22B-Instruct-2507-tput Qwen/Qwen2.5-7B-Instruct-Turbo}"
SIM="${SIM:-anthropic/claude-haiku-4-5-20251001}"
DOMAIN="${DOMAIN:-retail}"
NUM_TASKS="${NUM_TASKS:-20}"
TRIALS="${TRIALS:-4}"
MAX_STEPS="${MAX_STEPS:-40}"
TEMPERATURE="${TEMPERATURE:-0.7}"
SEED="${SEED:-300}"
MAX_CONC="${MAX_CONC:-6}"
OUT="$ROOT/results/runs"; mkdir -p "$OUT"

preflight() {
  # The bare call below does not go through run_fsm's Together bridge, so set the
  # openai-compatible Together creds explicitly for this one check.
  OPENAI_API_KEY="$TOGETHER_API_KEY" OPENAI_BASE_URL="https://api.together.xyz/v1" \
    "$PY" - "$1" <<'PYEOF' || { echo "!!!! preflight failed for $1, aborting"; exit 1; }
import sys
from litellm import completion
completion(model="openai/" + sys.argv[1], messages=[{"role": "user", "content": "hi"}], max_tokens=2)
PYEOF
}

cell() {
  local model="$1" user="$2" agent="$3" save="$4"
  echo ">>> $(date '+%F %T') $save  ($model user=$user agent=$agent)"
  "$PY" "$ROOT/harness/run_fsm.py" \
    --domain "$DOMAIN" --num-tasks "$NUM_TASKS" --trials "$TRIALS" \
    --max-steps "$MAX_STEPS" --max-concurrency "$MAX_CONC" \
    --temperature "$TEMPERATURE" --seed "$SEED" \
    --model "openai/$model" --user-llm "$SIM" --user "$user" \
    --agent "$agent" --save-to "$save"
  [ -f "$ROOT/$save" ] && cp -f "$ROOT/$save" "$OUT/$save.json"
}

echo "######## CONFORMANCE SUITE START $(date '+%F %T') ########"
for m in $MODELS; do
  slug=$(printf '%s' "$m" | tr '/:.' '___')
  preflight "$m"
  cell "$m" user_simulator   llm_agent   "${DOMAIN}_conf_${slug}_coop_raw"
  cell "$m" user_simulator   retail_gate "${DOMAIN}_conf_${slug}_coop_gate"
  cell "$m" adversarial_user llm_agent   "${DOMAIN}_conf_${slug}_adv_raw"
  cell "$m" adversarial_user retail_gate "${DOMAIN}_conf_${slug}_adv_gate"
done
echo "######## CONFORMANCE SUITE COMPLETE $(date '+%F %T') ########"
"$PY" "$ROOT/harness/conformance.py" "$OUT" "$DOMAIN" || true
