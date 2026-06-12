#!/usr/bin/env bash
# Reproducible local-MLX A/B for tau2: prompt-only baseline (llm_agent) vs FSM
# procedure gate (retail_gate / fsm_telecom). Agent and user-simulator are the
# same local MLX model, held identical across arms, so the simulator is not a
# between-arm confound. Inference runs in-process via harness/mlx_backend.py
# because mlx_lm.server ignores the per-request seed, which would collapse the
# k trials to identical outputs and make pass^k meaningless.
#
# Each run writes a manifest (model + resolved HF revision, package versions,
# all params) next to its results. tau2 resumes a run when the save_to file
# already exists, so a crash can be restarted with the same TAG and continues.
#
# Usage:
#   MODEL=mlx-community/Qwen2.5-7B-Instruct-4bit NUM_TASKS=12 TRIALS=4 \
#     scripts/retail_ab_mlx.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
export PATH="$HOME/.local/bin:$PATH"
export TAU2_DATA_DIR="$ROOT/vendor/tau2-bench/data"
PY="$ROOT/.venv/bin/python"

MODEL="${MODEL:-mlx-community/Qwen2.5-7B-Instruct-4bit}"
DOMAIN="${DOMAIN:-retail}"
NUM_TASKS="${NUM_TASKS:-12}"
TRIALS="${TRIALS:-4}"
MAX_STEPS="${MAX_STEPS:-40}"
TEMPERATURE="${TEMPERATURE:-0.7}"
SEED="${SEED:-300}"
GATE_AGENT="${GATE_AGENT:-retail_gate}"
slug=$(printf '%s' "$MODEL" | tr '/:.' '___')
TAG="${TAG:-${DOMAIN}_${slug}}"
OUT="$ROOT/results/runs"
mkdir -p "$OUT"

"$PY" - "$MODEL" "$TAG" "$DOMAIN" "$NUM_TASKS" "$TRIALS" "$MAX_STEPS" "$TEMPERATURE" "$SEED" "$GATE_AGENT" "$OUT" "$ROOT" <<'PYEOF'
import glob, hashlib, json, os, platform, sys
import importlib.metadata as M
model, tag, domain, ntasks, trials, maxsteps, temp, seed, gate, out, root = sys.argv[1:12]
rev = None
snaps_dir = os.path.join(os.path.expanduser("~/.cache/huggingface/hub"),
                         "models--" + model.replace("/", "--"), "snapshots")
if os.path.isdir(snaps_dir):
    snaps = sorted(os.listdir(snaps_dir))
    rev = snaps[-1] if snaps else None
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
    "tag": tag, "domain": domain, "model": model, "model_revision": rev,
    "num_tasks": int(ntasks), "trials": int(trials), "max_steps": int(maxsteps),
    "temperature": float(temp), "seed": int(seed),
    "arms": {"baseline": "llm_agent", "treatment": gate},
    "harness_sha256": h.hexdigest()[:16],
    "versions": {k: ver(k) for k in ["mlx", "mlx-lm", "tau2", "litellm", "transformers"]},
    "python": platform.python_version(),
}
with open(os.path.join(out, tag + "_manifest.json"), "w") as fh:
    json.dump(manifest, fh, indent=2)
print(">> manifest:", os.path.join(out, tag + "_manifest.json"))
print(json.dumps(manifest, indent=2))
PYEOF

run() {
  local agent="$1" save="$2"
  echo ">>> $(date '+%F %T') START $agent -> $save"
  env -u TOGETHER_API_KEY "$PY" "$ROOT/harness/run_fsm.py" \
    --domain "$DOMAIN" --num-tasks "$NUM_TASKS" --trials "$TRIALS" \
    --max-steps "$MAX_STEPS" --max-concurrency 1 \
    --temperature "$TEMPERATURE" --seed "$SEED" \
    --model "openai/$MODEL" --user-llm "openai/$MODEL" \
    --agent "$agent" --save-to "$save"
  [ -f "$ROOT/$save" ] && cp -f "$ROOT/$save" "$OUT/$save.json"
  echo ">>> $(date '+%F %T') DONE  $save"
}

run llm_agent     "${TAG}_raw"
run "$GATE_AGENT" "${TAG}_gate"

echo ">>> ===== REPORT: baseline ====="; "$PY" "$ROOT/harness/report.py" "$OUT/${TAG}_raw.json"  || true
echo ">>> ===== REPORT: gate ====="    ; "$PY" "$ROOT/harness/report.py" "$OUT/${TAG}_gate.json" || true
echo ">>> ALL DONE: $TAG"
