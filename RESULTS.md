# ITBench SRE Diagnosis: Theodosia-gated vs raw prompted agent

Preliminary pilot. Both arms run `claude-haiku-4-5` through the Claude Agent SDK
(subscription quota, not API billing) against ITBench-Lite SRE snapshots, scored with a
deterministic re-implementation of ITBench's fault-localization metrics. No LLM is used
as a judge anywhere. Numbers are small-n (5 scenarios x 3 trials per arm) and reported
as preliminary.

Both arms use ITBench's own shipped offline prompt
(`zero/zero-config/prompts/sre_react_shell_investigation.md`). The gate is enforced by a
Burr FSM mounted as a Theodosia MCP server. The single manipulated variable is whether
that procedure is enforced by the state machine or only described in the prompt.

## Headline

With the gate's machinery surfaced the way Theodosia actually does it (the MCP server's
own `instructions`), the gated agent beats the raw agent on every metric:

| Haiku, n=15/arm | rc pass@1 | rc pass^k | rc_f1 | prop_f1 | loc hit | refusals | submit |
|---|---|---|---|---|---|---|---|
| A (raw) | 0.80 | 0.60 | 0.778 | 0.134 | 0.07 | n/a | 15/15 |
| B (gated, faithful) | **0.93** | **0.80** | **0.889** | **0.306** | **0.20** | **0** | 15/15 |

Per-scenario root-cause hits:

| Scenario | Arm A | Arm B (gated) |
|---|---|---|
| 2 (config) | hit, hit, hit | hit, hit, hit |
| 5 (config) | hit, hit, hit | hit, hit, hit |
| 12 (config, deep) | hit, hit, hit | hit, hit, hit |
| 17 (latency, chaos) | hit, miss, miss | hit, miss, hit |
| 21 (saturation, chaos) | miss, hit, hit | hit, hit, hit |

Arm B matches Arm A on the config faults, and pulls ahead on the chaos faults (S21 3/3
vs 2/3, S17 2/3 vs 1/3), which lifts pass^k from 0.60 to 0.80 (4/5 scenarios consistent
vs 3/5). It does this with zero refusals and a 100% submit rate.

## How the gate's machinery is surfaced (the load-bearing detail)

There are two separate surfaces, and conflating them was the main methodological error in
earlier iterations:

1. **The tool-call surface**: a single `step` tool whose `action` parameter is an enum of
   the FSM's action names. This is all the model can *call*.
2. **The MCP server prompt**: Theodosia's own `instructions`, which the agent reads as
   context. It contains the task-agnostic machinery primer *and* the action/transition
   surface that conveys the phases and their gates, e.g.
   `submit_diagnosis (when: evidence)`, `record_hypothesis (when: context and symptoms)`.

The canonical Arm B surfaces Theodosia's real server prompt verbatim, separate from the
tool surface. This matters: switching Arm B from a hand-written prompt to the faithful
server prompt raised pass@1 from 0.80 to 0.93 and pass^k from 0.40 to 0.80 (see the
comparison below). The transition surface telling the agent "you may conclude once
evidence is gathered" is what lets the gated agent both navigate cleanly (0 refusals) and
terminate.

## The mechanism: an enforced refutation loop

The FSM is a faithful graph of the shipped prompt's six-phase ReAct procedure (full
rationale in `ITBENCH_FSM.md`), and Phase 4 is an explicit evidence loop. In 12 of 15
gated runs the agent recorded more than one hypothesis: the first hypothesis is the
loud downstream victim, and the enforced loop forces a revision to the upstream cause.
Verbatim from the logs:

- S2/S5/S12: `[frontend-proxy, ad, recommendation, ...]` -> `flagd-config` (ConfigMap)
- S17: `[recommendation, product-reviews]` -> `chaos-mesh/NetworkChaos/...product-catalog`

The raw agent reaches the same answers often enough to tie on the config faults, but its
propagation chains are weaker (prop_f1 0.13 vs 0.31) and it is less consistent on the
chaos faults, because it does not reliably reconstruct the cause-to-victim path.

## Scenario set

Five ITBench-Lite v0.2 SRE snapshots spanning fault mechanisms with a root cause upstream
of the alerting service: 2/5/12 are `flagd` config-flag faults (ConfigMap root cause),
17/21 are Chaos Mesh faults (root cause in the `chaos-mesh` namespace, outside the app
topology). Each arm ran each scenario 3 times; all 30 runs completed with zero run
failures. The diagnosis task is scored, not repair (repair needs a live cluster, which
does not fit the 16 GB Mac Mini; see `SETUP.md` and `ITBENCH_INTROSPECTION.md`).

## Hand-rolled vs faithful surfacing (why the canonical changed)

| Haiku Arm B | rc pass@1 | rc pass^k | rc_f1 | prop_f1 |
|---|---|---|---|---|
| hand-rolled machinery prompt | 0.80 | 0.40 | 0.778 | 0.359 |
| faithful server prompt (canonical) | **0.93** | **0.80** | 0.889 | 0.306 |

The hand-rolled prompt under-sold the gate: it described the workflow in prose but did
not give the agent Theodosia's transition surface (the explicit gating, including when
the terminal action becomes available). Surfacing the real server prompt is both more
faithful to a production Theodosia deployment and materially better. The prior run is
preserved at `results/pilot_prefaithful.json`.

An earlier ablation that varied how much machinery the model was told (bare enum vs the
primer vs a live state view) is in `results/ablation-machinery.md`. Its finding still
holds and motivated this change: the action-name enum is the load-bearing element for
clean traversal (0 refusals), and over-surfacing a live state view can suppress the
productive exploration. The faithful server prompt is the principled endpoint of that
ablation.

## Weak local model: machinery teaches traversal, not termination

We tested the same faithful setup on a weak local model on the Mac Mini
(`mlx-community/Qwen2.5-7B-Instruct-4bit`, driven in-process via `mlx_lm`; see
`docs/itbench-repro.md`). The honest finding is a clean negative that sharpens the
result above.

Across four surfacing conditions on Scenario-2, Qwen2.5-7B **never concluded**:

| Surfacing | Refusals | Behavior | Submitted? |
|---|---|---|---|
| bare enum only | 0 | looped `get_metric_anomalies` x29 to the cap | no |
| + machinery primer | 26 | looped `get_trace_error_tree` x20 | no |
| + graph and live state | many | looped past 24 min | no |
| faithful server prompt | 16 | broad exploration, re-entered `start` | no |

The 7B *operates* the step machine (it drives `step`, recovers from refusals, never makes
an invalid move under the bare enum), but it has no stopping criterion: it investigates
indefinitely and never calls `submit_diagnosis`, even when the server prompt explicitly
lists `submit_diagnosis (when: evidence)`. Surfacing the phases is necessary for traversal
but not sufficient for *termination* on a model this weak. That is exactly the ingredient
Haiku has (under the identical faithful surfacing it submits all 15 runs with 0 refusals)
and a 7B lacks. The gate enforces ordering; it cannot supply agentic judgment.

We did not add any completion aid to force the weak model to submit (an earlier attempt
to auto-wrap or hint the submit call was reverted as unfaithful: in production Theodosia
exposes only `step`, and the model must learn to drive it).

## Granite 4.1 8B on MLX: feasibility notes

Granite 4.1 8B is the dense `GraniteForCausalLM` (128K context), not the hybrid-Mamba
variant. On a 16 GB M4, build selection is the gotcha:

- `Basher17/unsloth-granite-4.1-8b-mlx-oQ4` (4-bit): fails to load (ships a quantized
  `lm_head` incompatible with the tied-embedding Granite class).
- `nightmedia/granite-4.1-8b-mxfp8-mlx` (8-bit): loads but OOMs (8.5 GB weights + Metal
  buffers exceed 16 GB even at idle).
- local `mlx_lm.convert` to 4-bit: fails; mlx-lm 0.31.3 (the latest) does not handle
  `granite-4.1-8b`'s untied `lm_head`.
- **`mlx-community/granite-4.1-8b-4bit`**: loads and fits at 4-bit. This is the one to use.

In practice the 4-bit 8B was slow (~19 min/run) and produced degenerate output (garbled
entity names, hallucinated tool names), so its diagnoses are floor-quality; Qwen2.5-7B was
the cleaner weak-model probe.

## Honest limitations

- **Small n.** Five scenarios, three trials. Arm B's win (pass@1 0.93 vs 0.80, pass^k 0.80
  vs 0.60) is directional, not significance-tested; with three trials per scenario these
  gaps are within what chance can produce on a handful of scenarios. The next step is the
  full 35 scenarios at higher k.
- **Diagnosis only, offline.** Repair (`% Resolved`) is out of scope.
- **Deterministic scorer, not ITBench's hosted judge.** Scores are our reproducible
  re-implementation of ITBench's published metric definitions against the snapshot ground
  truth (alias-aware), not the hosted NTAM backend and not the `itbench_evaluations` LLM
  judge.
- **The weak-model result is one scenario per condition.** It is a consistent, repeatable
  failure (every condition, deterministic seed), but it is not a full sweep; it is
  reported as a probe, not a measured rate.

## Reproducing

```
source .venv-itbench/bin/activate
python -m itbench.run_pilot --scenarios 2,5,12,17,21 --trials 3 --backend claude --machinery faithful
# -> results/pilot.json   (Arm A + faithful Arm B, Haiku)
# weak local model on the Mac Mini (see docs/itbench-repro.md):
python -m itbench.run_pilot --scenarios 2 --arms B --backend mlx \
  --model mlx-community/Qwen2.5-7B-Instruct-4bit --machinery faithful
```

Per-run detail (every step, every refusal, every hypothesis, the diagnosis, the score,
usage) is in `results/pilot.json`; the prior hand-rolled-prompt run is in
`results/pilot_prefaithful.json`; the machinery-surfacing ablation is in
`results/ablation-machinery.md`.
