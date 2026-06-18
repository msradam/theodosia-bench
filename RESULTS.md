# ITBench SRE Diagnosis: Theodosia-gated vs raw prompted agent

Preliminary pilot. Both arms run `claude-haiku-4-5` through the Claude Agent SDK
(subscription quota, not API billing) against ITBench-Lite SRE snapshots. Both arms use
ITBench's own shipped offline prompt
(`zero/zero-config/prompts/sre_react_shell_investigation.md`). The gate is a Burr FSM
mounted as a Theodosia MCP server. The single manipulated variable is whether the
procedure is enforced by the state machine (Arm B) or only described in the prompt
(Arm A). Same model, same tools, same task.

Scoring is ITBench's own evaluator (`itbench_evaluations`, the LLM-as-judge it ships),
run unmodified through its CLI. We do not score with a custom metric. See the retraction
below for why.

## Headline

On 5 scenarios x 3 trials per arm, scored by ITBench's own judge, **enforcing the
procedure did not improve diagnosis quality.** The raw agent is slightly ahead on every
metric.

| Haiku, n=15/arm, ITBench judge | rc pass@1 | rc pass^k | rc entity F1 | propagation | reasoning | fault loc |
|---|---|---|---|---|---|---|
| A (raw) | **0.93** | **0.80** | **0.978** | **0.776** | **0.867** | **0.933** |
| B (gated, faithful) | 0.80 | 0.60 | 0.889 | 0.697 | 0.633 | 0.733 |

`rc pass@1` is the fraction of trials with root-cause entity F1 = 1.0; `rc pass^k` is the
fraction of scenarios where all three trials hit. Judge: `claude-sonnet-4-6` via the
Anthropic OpenAI-compatible endpoint, ITBench's unmodified CLI, one criterion per run.
Raw per-trial judgements and the aggregation are in `results/itbench_judge/`.

Per-scenario root-cause entity F1 per trial:

| Scenario | Arm A | Arm B (gated) |
|---|---|---|
| 2 (config) | 0.67, 1.0, 1.0 | 1.0, 1.0, 1.0 |
| 5 (config) | 1.0, 1.0, 1.0 | 1.0, 1.0, 1.0 |
| 12 (config, deep) | 1.0, 1.0, 1.0 | 1.0, 1.0, 1.0 |
| 17 (latency, chaos) | 1.0, 1.0, 1.0 | 1.0, 0.0, 0.67 |
| 21 (saturation, chaos) | 1.0, 1.0, 1.0 | 1.0, 1.0, 0.67 |

The two arms tie on the config faults. The raw agent pulls ahead on the chaos faults
(17, 21), which is the opposite of what an earlier custom scorer reported.

## Retraction: the earlier "gated wins every metric" result was a scoring artifact

An earlier version of this file claimed Arm B beat Arm A on every metric (pass@1 0.93 vs
0.80, pass^k 0.80 vs 0.60). That came from a custom deterministic scorer in this repo
that enforced the entity `kind` label when matching a predicted entity to the ground
truth. Arm A tended to label entities as `Deployment` or `Schedule`; the ground truth
uses `Service` for victim entities and `NetworkChaos`/`StressChaos` for chaos faults. The
scorer counted Arm A's correct-but-differently-typed entities as misses, which suppressed
Arm A and inflated the gap.

ITBench's own judge matches by semantic intent, not by exact `kind` string. Under it the
gap reverses: the same agent outputs that scored 0.93/0.80 for Arm B and 0.80/0.60 for
Arm A under the custom scorer score 0.80/0.60 for Arm B and 0.93/0.80 for Arm A under the
judge. The custom scorer is retired as an authority. It remains in the tree
(`itbench/scorer.py`) only as the thing that produced the artifact.

## Why the gated agent regresses here

The regression is two judgement failures the gate cannot prevent:

- **Over-listing.** Arm B often marks more than one entity as a contributing factor (for
  example, on Scenario-17 trial 3 it adds `otel-demo/Deployment/product-catalog` alongside
  the correct `NetworkChaos`), which costs precision. The gate enforces the order of the
  phases; it does not constrain how many entities the model asserts in the final step.
- **Noise-blaming.** On Scenario-17 trial 2, Arm B concludes on the `kube-system`
  control-plane components (`kube-scheduler`, `kube-controller-manager`) that fire in every
  snapshot, rather than the injected `NetworkChaos` fault. That is an attention failure,
  not an ordering failure.

The gate enforces ordering. It cannot supply the judgment to attend to the right signal
or to stop over-listing. On this set the raw agent made those errors less often.

## What does not depend on the score: the audit trail

The reliability comparison above is the part that did not hold. The structural property
is separate and does hold. A raw ReAct run is prose: to know what it did you parse the
turns and trust them. A gated run is a typed transition log, where each step records the
action, its inputs, the set of actions that were valid at that point, whether it was
refused, and the resulting state change. "Did the agent follow the procedure" is checkable
rather than inferred, and a skipped required step is impossible by construction. Theodosia
can make that trace tamper-evident with a hash-chained ledger. This is true regardless of
which arm scores higher, so it is the claim that survives this pilot.

## Weak local model: machinery teaches traversal, not termination

We tested the same faithful setup on a weak local model on the Mac Mini
(`mlx-community/Qwen2.5-7B-Instruct-4bit`, driven in-process via `mlx_lm`; see
`docs/itbench-repro.md`). This finding is about behavior (whether the model drives the
machine and whether it terminates), not about the diagnosis score, so it is unaffected by
the scoring retraction.

Across four surfacing conditions on Scenario-2, Qwen2.5-7B **never concluded**:

| Surfacing | Refusals | Behavior | Submitted? |
|---|---|---|---|
| bare enum only | 0 | looped `get_metric_anomalies` x29 to the cap | no |
| + machinery primer | 26 | looped `get_trace_error_tree` x20 | no |
| + graph and live state | many | looped past 24 min | no |
| faithful server prompt | 16 | broad exploration, re-entered `start` | no |

The 7B operates the step machine (it drives `step`, recovers from refusals, never makes an
invalid move under the bare enum), but it has no stopping criterion: it investigates
indefinitely and never calls `submit_diagnosis`, even when the server prompt explicitly
lists `submit_diagnosis (when: evidence)`. Surfacing the phases is necessary for traversal
but not sufficient for termination on a model this weak. We did not add any completion aid
to force the weak model to submit (an earlier attempt to auto-wrap or hint the submit call
was reverted as unfaithful: in production Theodosia exposes only `step`, and the model must
learn to drive it).

## Scenario set

Five ITBench-Lite v0.2 SRE snapshots spanning fault mechanisms with a root cause upstream
of the alerting service: 2/5/12 are `flagd` config-flag faults (ConfigMap root cause),
17/21 are Chaos Mesh faults (root cause in the `chaos-mesh` namespace, outside the app
topology). Each arm ran each scenario 3 times; all 30 runs completed with zero run
failures. The diagnosis task is scored, not repair (repair needs a live cluster, which
does not fit the 16 GB Mac Mini; see `SETUP.md` and `ITBENCH_INTROSPECTION.md`).

## Honest limitations

- **Small n, and the gap is the wrong sign for the original thesis.** Five scenarios,
  three trials. On this set the gate does not help and slightly hurts. Whether that is a
  real regression or noise needs the full 35 scenarios at higher k; that run is the next
  step.
- **Diagnosis only, offline.** Repair (`% Resolved`) is out of scope.
- **Judge variance.** ITBench's judge is an LLM at temperature 0, not a deterministic
  function. The per-trial judgements are saved so the scoring is inspectable, but a
  different judge model could shift absolute numbers.
- **The weak-model result is one scenario per condition.** It is a consistent, repeatable
  failure (every condition, deterministic seed), reported as a probe, not a measured rate.

## Reproducing

Generate the agent diagnoses (both arms, Haiku):

```
source .venv-itbench/bin/activate
python -m itbench.run_pilot --scenarios 2,5,12,17,21 --trials 3 --backend claude --machinery faithful
# -> results/pilot.json
```

Score them with ITBench's own evaluator (its unmodified CLI), then aggregate:

```
# write each run's diagnosis into ITBench's expected layout, then per criterion:
python -m itbench_evaluations -g <ITBench-Lite snapshots dir> -o results/eval_inputs/<A|B> \
  -r results/itbench_judge/ev_<A|B>_<CRITERION>.json -e <CRITERION>
python itbench/aggregate_itbench_eval.py
```

The judge needs `JUDGE_BASE_URL`, `JUDGE_API_KEY`, `JUDGE_MODEL` in the environment. We
used `claude-sonnet-4-6` via `https://api.anthropic.com/v1/`. Per-run detail (every step,
every refusal, every hypothesis, the diagnosis, usage) is in `results/pilot.json`; the
judge's per-trial scores are in `results/itbench_judge/`.
