# Machinery-visibility ablation: does teaching the model the state machine help?

Arm B only, faithful FSM, `claude-haiku-4-5`, 5 scenarios x 3 trials per condition.
The task prompt is held identical to Arm A. The only thing varied is how much the model
is told about the *machinery* of the state machine (kept strictly task-agnostic):

- **C0** bare: the `step` tool with its action-name **enum**, and the structured results
  (observation, and on refusal the valid action set). No protocol prose.
- **C1** Theodosia's default: C0 plus Theodosia's own `DEFAULT_INSTRUCTIONS` primer
  surfaced verbatim ("use only `step`, recover from refusals via `valid_next_actions`,
  stop at terminal").
- **C2** over-surfaced: C1 plus live positional awareness, the machine's structure once
  and its current state flags + reachable set appended to every step result.

## Results

| cond | ok/fail | pass@1 | pass^k | rc_f1 | prop_f1 | refusals | mean steps | runs that looped |
|---|---|---|---|---|---|---|---|---|
| C0 (enum only) | 14/1\* | 0.857 | 0.60 | 0.743 | 0.343 | 0 | 20.4 | 12/14 |
| C1 (+ primer) | 15/0 | 0.867 | 0.60 | 0.844 | 0.352 | 0 | 19.8 | 15/15 |
| C2 (+ live state) | 15/0 | 0.80 | 0.40 | 0.733 | 0.347 | 0 | 16.6 | 1/15 |

Arm A reference (no state machine): pass@1 0.80, pass^k 0.60, rc_f1 0.744, prop_f1 0.175.

\* C0's one non-ok run was a 420s timeout, not a wrong answer.

## Findings

**1. The action enum is the load-bearing machinery element, and it is sufficient.**
All three conditions carry the enum, and all three had **zero refusals** across 15 runs.
A strong model does not trip the gates once the legal moves are enumerated in the tool
schema. For contrast, the earlier Arm B that wrapped `step` in a bespoke tool *without*
the enum produced ~18 refusals over 15 runs. The thing the model actually needed taught
was the structural "here are the legal moves," not prose. (This matters less for weak
models: Theodosia's own floor test took qwen3:0.6b from 0/10 to 10/10 by adding the
primer, so the prose primer's value scales inversely with model capability.)

**2. Theodosia's prose primer (C1) is the best-rounded and the right default.**
C1 had no failed runs, the best pass@1 (0.867) and rc_f1 (0.844), and every single run
used the refutation loop (2-3 hypotheses each). The primer teaches recovery and the
hypothesize-validate-refute discipline without over-constraining.

**3. More machinery is not better: live-state injection (C2) backfired.**
Showing the agent its live state flags and reachable set made traversal more efficient
(16.6 vs ~20 steps) but **collapsed the refutation loop**: only 1 of 15 C2 runs recorded
more than one hypothesis, versus 15/15 under C1. Seeing "hypothesized=true, evidence=true,
reachable: [submit_diagnosis]" nudged the agent to submit as soon as it *could*, skipping
the revise step. Since the loop is the gate's quality mechanism (it moves the answer from
the loud downstream victim to the upstream cause), pass^k fell 0.60 -> 0.40 and rc_f1
0.844 -> 0.733.

## Takeaway

Teaching the machinery helps, but the useful part is structural, not verbose. The enum
(legal moves) is necessary and, for a capable model, sufficient to eliminate invalid
transitions. Theodosia's task-agnostic primer (C1) is the sweet spot: it adds robustness
and preserves productive exploration. Over-surfacing the live machine state (C2) makes the
agent efficient at the cost of the exploration that produced the quality, a real
"more hand-holding, worse outcome" effect.

The chain-quality advantage of the gate over the raw agent (prop_f1 ~0.35 vs 0.175) holds
across all three machinery conditions, confirming it comes from the FSM's enforced
structure, not from how the machinery is described.

Small-n caveat: 15 runs per condition; pass@1 differences are within trial noise. The
robust, repeated signals are the zero-refusal result (all conditions) and the C2 loop
collapse (1/15 vs 15/15).

Per-run detail: `results/ablation_C0.json`, `ablation_C1.json`, `ablation_C2.json`.
