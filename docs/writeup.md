# Does enforcing a procedure make an agent more reliable?

A small, fair A/B test on SRE incident diagnosis, with the deterministic scoring and
the per-step traces to back it up.

## The question

Long-horizon agent tasks have a procedure: look at the symptoms, map them to the
system, form a hypothesis, gather evidence, conclude. A capable model knows this
procedure. The open question is whether *enforcing* it, rather than describing it in a
prompt, changes how reliably the model follows it.

We test one variable. Both arms get the same model, the same tools, and the same task
prompt. The only difference is the gate:

- **Arm A (raw):** the tools are exposed directly. The model calls them in any order
  and decides when to stop.
- **Arm B (gated):** the tools live behind a finite-state machine, mounted as an MCP
  server by [Theodosia](https://github.com/msradam/theodosia). The model sees one
  `step` tool. At each point only some actions are reachable, and an out-of-order call
  comes back refused with the set of valid actions.

The procedure is the SRE diagnosis loop, taken from ITBench's own shipped agent prompt:
context, symptoms, hypothesis, an evidence loop that validates or refutes the
hypothesis, then a conclusion. The gate is a faithful graph of that procedure.

## The setup

The benchmark is [ITBench](https://github.com/itbench-hub/ITBench) SRE, IBM Research's
suite of injected-fault incidents on the OpenTelemetry Demo running on Kubernetes. We
score the diagnosis task: given a firing alert, name the root-cause entities and the
fault propagation chain.

Three choices keep it honest:

- **Offline snapshots.** The live Kubernetes stack does not fit a 16 GB machine, so we
  use ITBench's own ITBench-Lite snapshots (real captured metrics, traces, logs,
  alerts, and K8s state). The agent investigates the same data either way; the only
  thing the gate changes is the order it can act in.
- **Deterministic scoring, no LLM judge.** Root-cause identification is scored by
  matching the agent's named entities against the ground truth's alias groups, and the
  propagation chain by longest-common-subsequence of the group-contracted paths. These
  reproduce ITBench's published metric definitions in code. No model grades another
  model anywhere.
- **The tool surface is locked.** Both arms can only reach the snapshot through the
  provided tools. The agent cannot read the ground-truth file.

## The result

`claude-haiku-4-5`, 5 scenarios, 3 trials per arm. `rc_hit` is "named the true root
cause"; `pass^k` is the fraction of scenarios solved on all three trials (consistency).

| | rc pass@1 | rc pass^k | rc F1 | propagation F1 | refusals | submitted |
|---|---|---|---|---|---|---|
| A (raw) | 0.80 | 0.60 | 0.78 | 0.13 | n/a | 15/15 |
| **B (gated)** | **0.93** | **0.80** | **0.89** | **0.31** | **0** | 15/15 |

The gated agent wins on every metric. It matches the raw agent on the config-flag
faults and pulls ahead on the harder chaos faults, which is what lifts consistency from
3 of 5 scenarios to 4 of 5. It does this with zero invalid transitions and a 100%
completion rate.

One detail decided the outcome. There are two surfaces, and conflating them is easy:

- The **tool-call surface** is a single `step` tool with the action names as an enum.
- The **MCP server prompt** is the server's own `instructions`, which describe the
  phases and their gates, for example `submit_diagnosis (when: evidence)`.

When Arm B used a hand-written prompt instead of the server's real instructions, it only
tied Arm A (pass@1 0.80, pass^k 0.40). Surfacing Theodosia's actual server prompt, which
tells the agent when the terminal action becomes available, raised it to 0.93 / 0.80.
The phase description belongs in the server prompt, separate from the tool surface, and
a real MCP client reads it for free.

## How it works: an enforced refute-revise loop

The shipped procedure makes Phase 4 an evidence loop: validate or refute each
hypothesis, and revise if the evidence refutes it. The gate keeps `record_hypothesis`
reachable throughout, so the agent can replace a wrong guess. In 12 of 15 gated runs the
agent recorded more than one hypothesis, and the revision moved from the loudest
downstream alert to the upstream cause. Verbatim from the run logs:

```
S2:  [frontend-proxy, ad, recommendation, ...]  ->  otel-demo/ConfigMap/flagd-config
S17: [recommendation, product-reviews]          ->  chaos-mesh/NetworkChaos/...product-catalog
```

The raw agent reaches the same answers often enough to tie on the easy faults, but its
chains are weaker (propagation F1 0.13 vs 0.31) because it does not consistently
reconstruct the cause-to-victim path.

## Where it helps, and where it does not

The benefit is not "smaller models always win." It tracks model capability, and it has
a floor and a ceiling.

- **Too weak.** `Qwen2.5-7B` (local, 4-bit) drives the machine cleanly: it calls valid
  actions, recovers from refusals, never makes an invalid move under the bare enum. But
  it never concludes. Across four surfacing conditions, including the full faithful
  server prompt that lists `submit_diagnosis (when: evidence)`, it loops and never calls
  submit. The gate enforces ordering; it cannot supply the judgment to stop.
- **Mid, deployable.** Haiku is the band where enforcement pays: capable enough to
  operate the machine, not reliable enough to self-structure. This is the result above.
- **Distracted by noise.** `gemini-2.5-flash` (via the Gemini CLI on account quota)
  concludes, but on these scenarios it blamed the `kube-system` control-plane noise
  alerts that fire in every snapshot, rather than the injected app-level fault. The gate
  enforces the procedure; it does not filter what the model attends to.

The honest framing is a band: enforcement buys the most reliability for models cheap
enough to deploy at scale but not reliable enough on their own. Below a capability floor
it cannot help, and a frontier model that already self-structures has less to gain.

## The second axis: a trace you can audit

The reliability number is contingent. The other benefit is not.

A raw ReAct agent's record is prose. To know what it did you parse forty turns of
free text and trust it. A gated run is a typed transition log: each step is an action,
its inputs, the set of actions that were valid at that point, whether it was refused,
and the resulting state change. "Did the agent follow the procedure" is checkable rather
than inferred, and a skipped required step is impossible by construction rather than
unlikely.

Every run in `results/` already carries this: the ordered step list, the recorded
hypotheses, and the refusal events. Theodosia can go further with a hash-chained ledger,
which makes the trace tamper-evident. For an SRE setting this is the part that matters in
production: incident postmortems, runbook-compliance, and per-step attribution when
something goes wrong.

So the gate has two value axes. The reliability gain is real but depends on the model's
capability. The audit trail is structural and holds at every tier, including the ones
where the accuracy delta is zero.

## What we can and cannot claim

Can claim, on this preliminary run:

- On a mid-tier model with the gate surfaced faithfully, the gated agent beat the raw
  agent on root-cause pass@1 (0.93 vs 0.80), consistency (0.80 vs 0.60), and propagation
  chain (0.31 vs 0.13), with zero invalid transitions.
- The gain is largest on consistency and procedure quality, not peak accuracy, which
  matches the hypothesis that enforcement helps reliability more than capability.
- A skipped or out-of-order action is structurally impossible, and the run produces a
  machine-checkable decision trace.

Cannot claim:

- Significance. Five scenarios, three trials. The gaps are directional. The next step is
  the full 35 scenarios at higher k across two or three models.
- That it helps weak models. It does not rescue a model that lacks the judgment to
  terminate.
- End-to-end repair, or scoring by ITBench's hosted judge. This is diagnosis only,
  offline, with our deterministic re-implementation of the metric.

## Reproduce

```
source .venv-itbench/bin/activate
python -m itbench.run_pilot --scenarios 2,5,12,17,21 --trials 3 \
  --backend claude --machinery faithful        # -> results/pilot.json
```

The same runner drives a local MLX model (`--backend mlx --model ...`) and the Gemini
CLI on account quota (`--backend gemini --model gemini-2.5-flash`). Per-run detail,
every step, every refusal, every hypothesis, the diagnosis, the score, and token usage,
lands in the results JSON. Design and metric notes are in `ITBENCH_INTROSPECTION.md`,
the gate in `ITBENCH_FSM.md`, the full numbers in `RESULTS.md`.

## Methodology notes

Three things we got wrong first, because they are easy to get wrong:

1. **Surface the real server prompt, not a paraphrase.** The phase and gating
   description has to come from the MCP server's own instructions. A hand-written
   approximation left the gate's benefit on the table.
2. **Do not do the model's work for it.** An early version silently wrapped direct
   action calls into `step` calls and hinted the exact submit format. That inflates the
   gate by hiding the very failure it is supposed to prevent. In production the agent
   must learn to drive the machine, so we reverted it and reported the honest failures.
3. **The gate enforces order, not judgment.** Every place the gate did not help traces
   back to a capability the model lacked (termination, noise filtering), not to the
   enforcement. Keeping that line clear is what makes the claim defensible.
