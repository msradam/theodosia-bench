# Does enforcing a procedure make an LLM agent more reliable?

A preliminary benchmark on SRE incident diagnosis, and an account of how much work it took
to make the comparison fair enough to trust.

## The question

Long-horizon agent tasks have a procedure: read the symptoms, map them to the system, form
a hypothesis, gather evidence, conclude. A capable model knows this procedure. The open
question is whether *enforcing* it, rather than describing it in a prompt, changes how
reliably the model follows it and how well it does the task.

We take one fixed agent and change exactly one thing: whether its procedure is enforced by
a state machine. Same model, same prompt, same tools, same data.

## The setup

The benchmark is [ITBench](https://github.com/itbench-hub/ITBench) SRE, IBM Research's suite
of injected-fault incidents on the OpenTelemetry Demo running on Kubernetes. The task is
root-cause diagnosis: given a firing alert, name the entities that caused the incident and
the chain by which it propagated. We use ITBench's offline ITBench-Lite snapshots (real
captured metrics, traces, logs, alerts, K8s state) and score with ITBench's own
`itbench_evaluations` LLM judge, run unmodified.

The procedure is ITBench's own shipped SRE agent prompt, used verbatim. The state machine is
a faithful encoding of it, mounted as an MCP server by
[Theodosia](https://github.com/msradam/theodosia): the agent acts through one `step` tool,
and at each point only some actions are reachable.

## The result

`claude-haiku-4-5` on both arms, all 35 ITBench-Lite SRE scenarios, 3 trials each, scored by
ITBench's judge:

| metric | Tier 1: raw | Tier 2: gated FSM | delta |
|---|---|---|---|
| root-cause entity F1 | 0.408 | 0.561 | +0.152 |
| propagation chain | 0.558 | 0.591 | +0.032 |
| root-cause reasoning | 0.464 | 0.559 | +0.095 |
| fault localization | 0.829 | 0.848 | +0.019 |

The gated agent wins on every metric. The entity gain is significant across the 35 scenarios
(paired Wilcoxon p=0.0097) and robust: it survives dropping the largest scenario, and the
bootstrap 95% confidence interval on the delta is [+0.06, +0.25]. The robust driver is
precision. Both arms name the same number of contributing factors (1.78 vs 1.75 per trial),
but the gate suppresses control-plane noise: the raw agent blames a `kube-system` entity in
48% of runs, the gated agent in 31%. The recall side adds to the F1 win under ITBench's
semantic judge, but a strict deterministic matcher that requires the full name ties the two
arms on root-cause hit, so the recall edge is not claimed independently.

## The part that took the most work: making it fair

The honest story is not the table. It is that the table flipped sign five times on the way
to being trusted. On the first measurement the gate looked like it won everything. Then it
looked like it lost everything. Each time, the cause was a flaw in how the comparison was
set up, not in the gate. Seven of them, each found and controlled:

1. **A custom scorer.** A local scorer that required the entity *kind* label to match
   manufactured a win for the gate. ITBench's own judge matches semantically; switching to
   it erased the manufactured gap. Lesson: do not grade a benchmark with your own metric.
2. **Missing data.** Only 5 of 35 snapshots were actually downloaded; the other 30 had
   ground truth but no telemetry. The raw agent honestly refused to diagnose them, the gated
   agent hallucinated, and that looked like a gate win. It was a download bug.
3. **An untyped tool surface.** The single `step` tool took an untyped arguments object, so
   the gated agent guessed and supplied the right argument only 32% of the time. Surfacing
   each action's input schema (now native in Theodosia 0.5.0) fixed it to 99%.
4. **Truncated observations.** The state machine cut every tool output to 4000 characters
   while the raw agent saw 6000, and on chaos faults the injected-fault evidence lived in the
   lost band. The gated agent was reasoning correctly over an answer that had been cut off.
5. **Phase-order gating.** The first FSM gated the "what changed" tools behind a hypothesis,
   forcing the agent to guess from symptoms before it could see the injected fault. A state
   machine is a circuit, not a linear pipeline; re-gating on real preconditions fixed it.
6. **A paraphrased prompt.** The procedure text was a paraphrase with a hint that did not
   appear in ITBench's prompt. Replaced with ITBench's prompt verbatim.
7. **Dropped reasoning.** The gated agent keyed its per-entity explanations under synonyms
   (`rationale`, `reason`); the extractor read only `reasoning` and handed the judge blanks
   for 73% of entities. Folding the synonyms in flipped the reasoning metric from a deficit
   to a lead.

Only after all seven did the comparison hold the gate as the single variable. The result
above is what survives that scrutiny, which is the reason to believe it.

## Why the comparison is clean

The two arms drive byte-identical tool implementations over the same snapshot. The only
difference is that the gated agent reaches them through the `step` interface, where the FSM
decides what is reachable now. That interface *is* the enforcement, not a separate confound.
And it is the harder interface: a single meta-tool is more out-of-distribution for the model
than native tool calls (that is exactly why its argument-passing collapsed before we surfaced
schemas). So the gated agent is winning despite a handicap, which makes the measured gain a
conservative lower bound.

The grading is the benchmark's own LLM judge, applying ITBench's published precision/recall
rubric with alias-aware, kind-relaxed matching, the same rubric to both arms. We read its
justifications: it reasons the same way for both.

## Beyond the bare gate

The bare gate (Tier 2) enforces the procedure but still leaves the agent to assemble its
final answer from a step-cluttered context window. That is a state machine used as a
turnstile, not as a state machine. The natural next step (Tier 3) is to have the machine
maintain the investigation as state, accumulate the hypotheses and evidence into a case
file, and surface it, so the diagnosis is built from accumulated structure.

Tier 3 is implemented and runs cleanly, but the preliminary, judge-free signal does not yet
show it beating the bare gate: the two are nearly identical on diagnosis completeness, and
Tier 3 is slightly lower on a root-cause-hit proxy. Whether surfacing accumulated state helps
on the judge-scored metrics is an open question for the full comparison. It is reported as an
implemented direction, not a demonstrated improvement.

## What can and cannot be claimed

Can claim: on a mid-tier model, holding model, prompt, tools, and data fixed, mounting
ITBench's own procedure as a Theodosia-gated state machine significantly improves root-cause
identification over the raw agent (entity F1 0.561 vs 0.408, paired p<0.01) and improves
every metric ITBench scores, with a machine-checkable decision trace.

Cannot yet claim: that the recall side holds without semantic name matching (it ties under
strict matching, so only the precision side is format-independent); that it generalizes
across models (one model tested) or judges (one judge); or that the stateful harness (Tier
3) beats the bare gate (implemented, but the preliminary signal does not yet show an
improvement). These are the next experiments, and they are why this is preliminary.
