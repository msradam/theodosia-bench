# Does enforcing a procedure make an agent more reliable?

A small, fair A/B test on SRE incident diagnosis, scored by the benchmark's own judge.
On this pilot the answer is no, and the reason the first answer looked like yes is the
interesting part.

## The question

Long-horizon agent tasks have a procedure: look at the symptoms, map them to the system,
form a hypothesis, gather evidence, conclude. A capable model knows this procedure. The
open question is whether enforcing it, rather than describing it in a prompt, changes how
reliably the model follows it.

We test one variable. Both arms get the same model, the same tools, and the same task
prompt. The only difference is the gate:

- **Arm A (raw):** the tools are exposed directly. The model calls them in any order and
  decides when to stop.
- **Arm B (gated):** the tools live behind a finite-state machine, mounted as an MCP
  server by [Theodosia](https://github.com/msradam/theodosia). The model sees one `step`
  tool. At each point only some actions are reachable, and an out-of-order call comes back
  refused with the set of valid actions.

The procedure is the SRE diagnosis loop, taken from ITBench's own shipped agent prompt:
context, symptoms, hypothesis, an evidence loop that validates or refutes the hypothesis,
then a conclusion. The gate is a faithful graph of that procedure.

## The setup

The benchmark is [ITBench](https://github.com/itbench-hub/ITBench) SRE, IBM Research's
suite of injected-fault incidents on the OpenTelemetry Demo running on Kubernetes. We
score the diagnosis task: given a firing alert, name the root-cause entities and the
fault propagation chain.

Two choices keep it honest:

- **Offline snapshots.** The live Kubernetes stack does not fit a 16 GB machine, so we use
  ITBench's own ITBench-Lite snapshots (real captured metrics, traces, logs, alerts, and
  K8s state). The agent investigates the same data either way; the only thing the gate
  changes is the order it can act in. The tool surface is locked, so neither arm can read
  the ground-truth file.
- **The benchmark's own scorer, not ours.** This is the choice we got wrong the first time
  and then corrected. Scoring runs ITBench's own `itbench_evaluations` evaluator, the
  LLM-as-judge it ships, through its unmodified CLI. We do not grade with a custom metric.

## The result

`claude-haiku-4-5`, 5 scenarios, 3 trials per arm, scored by ITBench's judge. `rc pass@1`
is the fraction of trials with root-cause entity F1 = 1.0; `pass^k` is the fraction of
scenarios where all three trials hit.

| | rc pass@1 | rc pass^k | entity F1 | propagation | reasoning | fault loc |
|---|---|---|---|---|---|---|
| **A (raw)** | **0.93** | **0.80** | **0.978** | **0.776** | **0.867** | **0.933** |
| B (gated) | 0.80 | 0.60 | 0.889 | 0.697 | 0.633 | 0.733 |

Enforcing the procedure did not improve diagnosis quality. The two arms tie on the config
faults, and the raw agent is ahead on the chaos faults. On this set the gate is, if
anything, a small net negative.

## Why the first answer was wrong

The first version of this writeup reported the opposite: Arm B winning every metric
(pass@1 0.93 vs 0.80, pass^k 0.80 vs 0.60). Same agent outputs, different scorer. The
first scorer was a deterministic re-implementation of ITBench's metrics that we wrote in
this repo, and it enforced the entity `kind` label when matching a predicted entity to the
ground truth.

That one detail decided the outcome. Arm A tended to label entities as `Deployment` or
`Schedule`; the ground truth uses `Service` for victims and `NetworkChaos`/`StressChaos`
for chaos faults. The scorer counted Arm A's correct-but-differently-typed entities as
misses. It suppressed Arm A and inflated the gap, and the inflated gap was the entire
headline.

ITBench's own judge matches by semantic intent, not by an exact `kind` string. Under it
the numbers do not just shrink, they flip: the same outputs that scored 0.93/0.80 for B
and 0.80/0.60 for A score 0.80/0.60 for B and 0.93/0.80 for A. A custom scorer manufactured
a win. That is the methodological lesson, and it is worth more than the headline it
replaced: when you grade a benchmark with your own metric, you can produce whatever result
your metric is biased toward. Use the benchmark's scorer.

## Why the gated agent regresses

The regression is two judgment failures, and neither is something the gate is built to
prevent:

- **Over-listing.** Arm B often marks more than one entity as a contributing factor. On
  Scenario-17 trial 3 it adds the `product-catalog` Deployment alongside the correct
  `NetworkChaos`, which costs precision. The gate enforces the order of the phases; it does
  not constrain how many entities the model asserts in the final step.
- **Noise-blaming.** On Scenario-17 trial 2 it concludes on the `kube-system`
  control-plane components that fire in every snapshot, rather than the injected fault.
  That is an attention failure, not an ordering failure.

The gate enforces ordering. It cannot supply the judgment to attend to the right signal or
to stop over-listing. On this set the raw agent made those errors less often.

## The part that survives: a trace you can audit

The reliability comparison is the part that did not hold. The structural property is
separate and does hold.

A raw ReAct agent's record is prose. To know what it did you parse forty turns of free text
and trust it. A gated run is a typed transition log: each step is an action, its inputs,
the set of actions that were valid at that point, whether it was refused, and the resulting
state change. "Did the agent follow the procedure" is checkable rather than inferred, and a
skipped required step is impossible by construction rather than unlikely. Theodosia can go
further with a hash-chained ledger, which makes the trace tamper-evident.

This holds regardless of which arm scores higher, and here the gated arm scores lower. So
the honest framing is: on this pilot the gate buys you auditability, not accuracy. For an
SRE setting auditability is not nothing (incident postmortems, runbook compliance, per-step
attribution), but it is a different claim from "the gated agent is more reliable," and only
the first one is supported.

## Where the gate cannot help at all

Below a capability floor the gate does nothing for accuracy because the model cannot finish
the task. `Qwen2.5-7B` (local, 4-bit) drives the machine cleanly: it calls valid actions,
recovers from refusals, never makes an invalid move under the bare enum. But it never
concludes. Across four surfacing conditions, including the full faithful server prompt that
lists `submit_diagnosis (when: evidence)`, it loops and never calls submit. The gate
enforces ordering; it cannot supply the judgment to stop. This is a behavior finding,
independent of the diagnosis score, so the scoring retraction does not touch it.

## What we can and cannot claim

Can claim, on this preliminary run:

- Scored by ITBench's own judge, the gated agent did not beat the raw agent on any metric
  (entity F1 0.889 vs 0.978, pass^k 0.60 vs 0.80). On this set enforcement is a small net
  negative, driven by over-listing and noise-blaming that ordering does not fix.
- A custom scorer that enforced entity-kind labels produced the opposite result from the
  same outputs. The benchmark's own scorer is the only trustworthy authority.
- A skipped or out-of-order action is structurally impossible, and the run produces a
  machine-checkable decision trace. This is true regardless of the score.

Cannot claim:

- That enforcement improves diagnosis quality. On this pilot it does not.
- Significance. Five scenarios, three trials. The next step is the full 35 scenarios at
  higher k to tell a real regression from noise.
- End-to-end repair. This is diagnosis only, offline.

## Reproduce

Generate the diagnoses, then score with ITBench's own evaluator:

```
source .venv-itbench/bin/activate
python -m itbench.run_pilot --scenarios 2,5,12,17,21 --trials 3 \
  --backend claude --machinery faithful        # -> results/pilot.json

# score with ITBench's unmodified CLI (per criterion), then aggregate
python -m itbench_evaluations -g <snapshots dir> -o results/eval_inputs/<A|B> \
  -r results/itbench_judge/ev_<A|B>_<CRITERION>.json -e <CRITERION>
python itbench/aggregate_itbench_eval.py
```

The judge reads `JUDGE_BASE_URL`, `JUDGE_API_KEY`, `JUDGE_MODEL` from the environment; we
used `claude-sonnet-4-6` via `https://api.anthropic.com/v1/`. Per-run agent detail is in
`results/pilot.json`; the judge's per-trial scores are in `results/itbench_judge/`.

## Methodology notes

Three things we got wrong first, because they are easy to get wrong:

1. **Do not grade a benchmark with your own scorer.** A local re-implementation of the
   metric, with one extra constraint (entity kind), produced a clean but false win. Only
   the benchmark's own scorer caught it. This is the one that matters.
2. **Do not do the model's work for it.** An early version silently wrapped direct action
   calls into `step` calls and hinted the exact submit format. That inflates the gate by
   hiding the very failure it is supposed to prevent, so we reverted it and reported the
   honest failures.
3. **The gate enforces order, not judgment.** Every place the gate did not help traces back
   to a capability the model lacked (termination, noise filtering, knowing when to stop
   listing), not to the enforcement. Keeping that line clear is what makes any claim here
   defensible.
