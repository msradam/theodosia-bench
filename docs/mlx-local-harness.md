# Local MLX harness

Running the tau2 A/B on local Apple-Silicon models via MLX, for fully
reproducible runs with no API keys or rate limits. This documents the setup,
the reproducibility guarantees, the memory limits on a 16 GB box, and the
findings that shaped the model choice.

## Box

Headless Mac Mini, Apple M4 (base, 10-core GPU), 16 GB unified memory, macOS
26. Generation is memory-bandwidth bound (~120 GB/s), so token rate scales
inversely with model size: Qwen2.5-7B-4bit ~24 tok/s, 14B-4bit ~12.5 tok/s.

Environment: `uv` venv on Python 3.13, tau2 installed editable from
`vendor/tau2-bench` (v0.2.0), plus `mlx-lm`. The repo lives at
`~/theodosia-bench`.

## Why in-process MLX, not the server

`mlx_lm.server` (0.31.3) ignores the per-request `seed`: two requests differing
only in `seed` return byte-identical output, verified up to temperature 2.0.
tau2 varies that seed per trial to make the k trials of a task independent, so a
seed-blind server collapses pass^k to pass^1 by construction. The `mlx_lm`
*library* honors `mx.random.seed`, so the harness drives it in-process instead
of over HTTP.

`harness/mlx_backend.py` replaces `tau2.utils.llm_utils.completion`. tau2's
`generate()` looks up that module global at call time, so both the agent and the
user simulator route through it (and it composes with `robust.py`, which wraps
`generate`). Models that are not local MLX (e.g. a hosted user-simulator) fall
through to the original litellm `completion`, so a local-agent / cloud-sim split
still works. The backend is activated automatically by `run_fsm.py` for any
model id containing `mlx-community` or prefixed `mlx/`.

Validated properties: tool calls parse correctly (`<tool_call>{json}</tool_call>`
for the Qwen/Hermes/Granite-3 family), different seeds give different output,
the same seed reproduces exactly.

## Reproducibility

- **Seed.** `run_fsm.py --seed` (default 300) is the base seed; tau2 derives a
  distinct per-trial seed from it. Same seed plus same everything reproduces the
  run bit for bit.
- **Temperature.** `run_fsm.py --temperature` (default 0.7) is set explicitly
  and threaded into tau2's `llm_args` so it is recorded in the saved run config.
  It must be > 0, or the per-trial seeds are greedy-identical.
- **Manifest.** `scripts/retail_ab_mlx.sh` writes `<tag>_manifest.json` next to
  the results: model id and resolved Hugging Face snapshot revision, package
  versions (mlx, mlx-lm, tau2, litellm, transformers), Python version, all run
  parameters, and a SHA-256 fingerprint of the harness `.py` files.
- **Resume.** tau2 resumes a run when its `save_to` file already exists, so a
  crash can be restarted with the same tag and continues from the last completed
  episode.

## Memory on 16 GB

KV cache reuse is mandatory. Without it, each turn re-prefills the whole growing
conversation (O(n^2)); one 40-step retail episode took 1370 s versus 326 s with
caching. The backend uses `mlx_lm.models.cache.LRUPromptCache`, which matches the
longest cached prefix so interleaved agent / simulator / task conversations each
stay warm. Cache size is bounded by `MLX_CACHE_MAX_BYTES` and
`MLX_CACHE_MAX_SIZE` (env).

Model footprints (4-bit): 7B ~4.4 GB, 14B ~8.4 GB. The 7B runs with comfortable
headroom. The 14B is marginal: its weights plus the transient Metal attention
buffer for a long-context prefill exceed the default GPU wired limit, so long
episodes OOM (`[METAL] Insufficient Memory`). Mitigations, in order of leverage:

1. Raise the GPU wired limit: `sudo sysctl iogpu.wired_limit_mb=13000` (~80 % of
   RAM; a ceiling, not a reservation; resets on reboot).
2. Cap context length with a lower `--max-steps` (a real retail resolution fits
   in ~15 steps; 40 only lets failing episodes balloon).
3. Shrink the cache: `MLX_CACHE_MAX_BYTES=512000000 MLX_CACHE_MAX_SIZE=2`.

## Running an A/B

```bash
ssh msradam@<mini>
cd ~/theodosia-bench
MODEL=mlx-community/Qwen2.5-14B-Instruct-4bit \
NUM_TASKS=12 TRIALS=4 MAX_STEPS=20 TEMPERATURE=0.7 SEED=300 \
MLX_CACHE_MAX_BYTES=512000000 MLX_CACHE_MAX_SIZE=2 \
  scripts/retail_ab_mlx.sh
```

This runs the baseline arm (`llm_agent`) then the gate arm (`retail_gate`),
writes the manifest, and prints a per-task / pass^k report for each arm. Both
arms use the identical model for agent and user simulator, held constant so the
simulator is not a between-arm confound.

## Model selection (in progress)

The gate enforces procedure (authenticate, then inspect, then act); it only
helps when failures are procedure-shaped *and* the model is capable enough to
recover from a refusal.

- **Qwen2.5-7B-4bit, retail:** below the floor. 0/12 baseline, 0/12 gate.
  Failures are 100 % procedure-shaped (it skips `get_product_details` /
  `get_order_details` and hallucinates the IDs those calls would return), but the
  model cannot recover from the gate's refusals, so enforcement does not rescue
  it. Pins the lower edge of where enforcement can work.
- **Qwen2.5-14B-4bit, retail:** more capable (skips far less, ~50 % vs ~77 %
  tool-error), failures still 100 % procedure-shaped. The most promising target,
  pending a memory-stable full probe with the mitigations above.
