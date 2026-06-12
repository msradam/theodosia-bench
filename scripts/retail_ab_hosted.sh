#!/usr/bin/env bash
# Reproducible hosted A/B for tau2: agent via Together (litellm openai bridge),
# user simulator pinned to Anthropic Haiku. The simulator is held identical
# across both arms, so it is not a between-arm confound. pass^k is real here:
# Together yields independent trials for distinct per-trial seeds (verified),
# unlike mlx_lm.server. Writes a manifest and a per-arm report.
#
# Usage:
#   MODEL=Qwen/Qwen2.5-7B-Instruct-Turbo NUM_TASKS=12 TRIALS=4 \
#     scripts/retail_ab_hosted.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
export PATH="$HOME/.local/bin:$PATH"
export TAU2_DATA_DIR="$ROOT/vendor/tau2-bench/data"
PY="$ROOT/.venv/bin/python"

# secrets: source .env, then let run_fsm bridge Together (it sets OPENAI_* from
# TOGETHER_API_KEY only when OPENAI_API_KEY is unset).
set -a; . "$ROOT/.env"; set +a
unset OPENAI_API_KEY OPENAI_BASE_URL

MODEL="${MODEL:-Qwen/Qwen2.5-7B-Instruct-Turbo}"     # Together id, no prefix
SIM="${SIM:-anthropic/claude-haiku-4-5-20251001}"
DOMAIN="${DOMAIN:-retail}"
NUM_TASKS="${NUM_TASKS:-12}"
TRIALS="${TRIALS:-4}"
MAX_STEPS="${MAX_STEPS:-40}"
TEMPERATURE="${TEMPERATURE:-0.7}"
SEED="${SEED:-300}"
MAX_CONC="${MAX_CONC:-6}"
GATE_AGENT="${GATE_AGENT:-retail_gate}"
slug=$(printf '%s' "$MODEL" | tr '/:.' '___')
TAG="${TAG:-${DOMAIN}_${slug}}"
OUT="$ROOT/results/runs"
mkdir -p "$OUT"

"$PY" - "$MODEL" "$SIM" "$TAG" "$DOMAIN" "$NUM_TASKS" "$TRIALS" "$MAX_STEPS" "$TEMPERATURE" "$SEED" "$GATE_AGENT" "$MAX_CONC" "$OUT" "$ROOT" <<'PYEOF'
import glob, hashlib, json, os, platform, sys
import importlib.metadata as M
(model, sim, tag, domain, ntasks, trials, maxsteps, temp, seed, gate, conc, out, root) = sys.argv[1:14]
def ver(p):
    try:
        return M.version(p)
    except Exception:
        return None
h = hashlib.sha256()
for f in sorted(glob.glob(os.path.join(root, "harness", "*.py"))):
    with open(f, "rb") as fh:
        h.update(fh.read())
manifest = {
    "tag": tag, "domain": domain, "provider": "together", "model": model,
    "user_simulator": sim, "num_tasks": int(ntasks), "trials": int(trials),
    "max_steps": int(maxsteps), "temperature": float(temp), "seed": int(seed),
    "max_concurrency": int(conc),
    "arms": {"baseline": "llm_agent", "treatment": gate},
    "harness_sha256": h.hexdigest()[:16],
    "versions": {k: ver(k) for k in ["litellm", "tau2", "transformers"]},
    "python": platform.python_version(),
    "scoring": "tau2 programmatic reward (final DB state vs goal); not LLM-judged",
}
with open(os.path.join(out, tag + "_manifest.json"), "w") as fh:
    json.dump(manifest, fh, indent=2)
print(">> manifest:", os.path.join(out, tag + "_manifest.json"))
PYEOF

run() {
  local agent="$1" save="$2"
  echo ">>> $(date '+%F %T') START $agent -> $save  ($MODEL, sim=$SIM, ${NUM_TASKS}x${TRIALS})"
  "$PY" "$ROOT/harness/run_fsm.py" \
    --domain "$DOMAIN" --num-tasks "$NUM_TASKS" --trials "$TRIALS" \
    --max-steps "$MAX_STEPS" --max-concurrency "$MAX_CONC" \
    --temperature "$TEMPERATURE" --seed "$SEED" \
    --model "openai/$MODEL" --user-llm "$SIM" \
    --agent "$agent" --save-to "$save" 2>&1 | grep -vE "Provider List|LiteLLM|Give Feedback|docs.litellm" || true
  [ -f "$ROOT/$save" ] && cp -f "$ROOT/$save" "$OUT/$save.json"
  echo ">>> $(date '+%F %T') DONE $save"
}

run llm_agent     "${TAG}_raw"
run "$GATE_AGENT" "${TAG}_gate"

echo ">>> ===== REPORT baseline ====="; "$PY" "$ROOT/harness/report.py" "$OUT/${TAG}_raw.json"  2>&1 | grep -vE "WARNING|INFO" || true
echo ">>> ===== REPORT gate ====="    ; "$PY" "$ROOT/harness/report.py" "$OUT/${TAG}_gate.json" 2>&1 | grep -vE "WARNING|INFO" || true
echo ">>> ALL DONE: $TAG"
