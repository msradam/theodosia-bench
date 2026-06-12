#!/usr/bin/env bash
# Replication grind to separate a real gate effect from run-to-run noise.
# For each model: raw arm at several seeds (the noise floor) and gate arm at
# several seeds (the effect). A gate effect is only credible if the gate seeds
# sit clearly outside the spread of the raw seeds. Hosted Together agents,
# pinned Anthropic Haiku simulator, tau2 programmatic scoring.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
export PATH="$HOME/.local/bin:$PATH"
export TAU2_DATA_DIR="$ROOT/vendor/tau2-bench/data"
PY="$ROOT/.venv/bin/python"
set -a; . "$ROOT/.env"; set +a
unset OPENAI_API_KEY OPENAI_BASE_URL

MODELS="${MODELS:-meta-llama/Llama-3.3-70B-Instruct-Turbo Qwen/Qwen2.5-7B-Instruct-Turbo}"
SIM="${SIM:-anthropic/claude-haiku-4-5-20251001}"
DOMAIN="${DOMAIN:-retail}"
NUM_TASKS="${NUM_TASKS:-20}"
TRIALS="${TRIALS:-4}"
MAX_STEPS="${MAX_STEPS:-40}"
TEMPERATURE="${TEMPERATURE:-0.7}"
MAX_CONC="${MAX_CONC:-6}"
RAW_SEEDS="${RAW_SEEDS:-300 700 1100}"
GATE_SEEDS="${GATE_SEEDS:-300 700}"
OUT="$ROOT/results/runs"; mkdir -p "$OUT"

# Preflight: one cheap call; abort the whole grind if the provider rejects it
# (credit exhaustion silently produces empty arms otherwise).
preflight() {
  local model="$1"
  # Set the openai-compatible Together creds for this bare call (it does not go
  # through run_fsm's bridge).
  OPENAI_API_KEY="$TOGETHER_API_KEY" OPENAI_BASE_URL="https://api.together.xyz/v1" \
    "$PY" - "$model" <<'PYEOF' || { echo "!!!! preflight failed for $1, aborting grind"; exit 1; }
import sys
from litellm import completion
completion(model="openai/" + sys.argv[1], messages=[{"role": "user", "content": "hi"}], max_tokens=2)
PYEOF
}

one() {
  local model="$1" agent="$2" seed="$3" save="$4"
  echo ">>> $(date '+%F %T') $save  ($model $agent seed=$seed)"
  # Log full output (do not filter stderr, or provider errors vanish).
  "$PY" "$ROOT/harness/run_fsm.py" \
    --domain "$DOMAIN" --num-tasks "$NUM_TASKS" --trials "$TRIALS" \
    --max-steps "$MAX_STEPS" --max-concurrency "$MAX_CONC" \
    --temperature "$TEMPERATURE" --seed "$seed" \
    --model "openai/$model" --user-llm "$SIM" \
    --agent "$agent" --save-to "$save"
  [ -f "$ROOT/$save" ] && cp -f "$ROOT/$save" "$OUT/$save.json"
}

echo "######## GRIND START $(date '+%F %T') ########"
for m in $MODELS; do
  slug=$(printf '%s' "$m" | tr '/:.' '___')
  preflight "$m"
  for s in $RAW_SEEDS;  do one "$m" llm_agent   "$s" "grind_${slug}_raw${s}";  done
  for s in $GATE_SEEDS; do one "$m" retail_gate "$s" "grind_${slug}_gate${s}"; done
done
echo "######## GRIND COMPLETE $(date '+%F %T') ########"
"$PY" "$ROOT/harness/grind_report.py" "$OUT" || true
