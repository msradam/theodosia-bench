# Hosted suite, 2026-06-12

First pass^k suite run on hosted models, and a worked example of why the result
does not survive introspection in the form it first appears.

## Setup

- Domain: retail. 20 tasks (first 20 of tau2 retail), k=4 trials, raw vs gate.
- Agent models via Together (serverless tier): Qwen2.5-7B-Instruct-Turbo,
  Llama-3.3-70B-Instruct-Turbo, Qwen3-235B-A22B-Instruct-2507-tput.
- User simulator pinned to anthropic/claude-haiku-4-5 across both arms, so it is
  not a between-arm confound.
- Scoring: tau2 programmatic reward (final database state vs annotated goal),
  binary (success requires reward 1.0). Not LLM-judged.
- Gate: `retail_gate` (B1, enforcement only, no phase prompts). Refuses a write
  whose precondition is unmet (authenticate before any write, inspect the order
  with get_order_details before an order write), re-prompting within the turn so
  the orchestrator only ever executes legal calls.
- Temperature 0.7, base seed 300 (tau2 derives per-trial seeds). n=80 per
  arm per model.

## Raw numbers

| model | base pass^1 | gate pass^1 | d pass^1 | base pass^4 | gate pass^4 | d pass^4 | tool-err |
|---|---|---|---|---|---|---|---|
| Qwen2.5-7B-Turbo | 0.125 | 0.138 | +0.013 | 0.050 | 0.050 | +0.000 | 41 -> 35% |
| Llama-3.3-70B-Turbo | 0.312 | 0.475 | +0.162 | 0.050 | 0.350 | +0.300 | 33 -> 28% |
| Qwen3-235B-tput | 0.562 | 0.688 | +0.125 | 0.200 | 0.500 | +0.300 | 3% |

At face value this looks like the hypothesis confirmed: a large consistency
(pass^4) gain for the two capable models. It is not, and the introspection below
is the reason.

## What introspection confirmed is sound

- Numbers reproduce from the raw transcripts independently of the report.
- Grading is strict and programmatic: rewards are exactly 0.0 or 1.0, success is
  reward 1.0, computed from final database state. No partial credit, no judge.
- The simulator is anthropic/claude-haiku-4-5 in all six arms. Not a confound.
- The gate mechanically enforces: gate arms have zero precondition violations in
  the final transcript (every write preceded by the required auth and order
  inspection), versus raw which has violations.

## What introspection refuted

The gate's opportunity to act scales inversely with capability. Precondition
violations in the raw arm, which are the only thing the gate can correct:

- 7B raw: 72 violations across 17 of 80 episodes.
- 70B raw: 5 violations across 3 of 80 episodes.
- 235B raw: 0 violations.

Instrumenting the gate to count refusals directly (8 tasks x 2 trials) confirms
the firing rate:

- 7B: 7 refusals in 16 episodes.
- 70B: 8 refusals in 16 episodes.
- 235B: 0 refusals in 16 episodes.

The 235B gate never fires. With the same seed, the same pinned simulator, and the
same base system prompt, its gate arm is a mechanical no-op, so the +0.125 pass^1
and +0.300 pass^4 it shows are entirely run-to-run non-determinism (Together is
non-deterministic across calls even at fixed seed). The 235B therefore doubles as
a noise-floor measurement: two effectively identical configurations differ by
+0.125 pass^1 and +0.300 pass^4 at n=80. That floor is large enough to account
for the 70B deltas as well.

## Conclusion

The instrument is validated (reproducible, real pass^k via independent trials,
programmatic grading, gate enforcement verified). The capability-dependent
"uplift" is not: capable models rarely attempt the violations the gate guards,
so the aggregate deltas are not separable from non-determinism. The one solid
finding is a negative: the 7B triggers the gate often but cannot convert the
enforced ordering into success, pinning a lower capability floor (consistent with
the local Qwen2.5-7B-4bit result, which floored on retail at 0/12).

A real test of the gate needs (1) a raw-vs-raw replicate to quantify the noise
floor, (2) a model that both triggers the gate often and is capable enough to
benefit (the 70B is the only candidate in the serverless panel), and (3) enough n
to push the effect above the floor, analyzed per-task where the gate actually
fired rather than on aggregate pass rates.

## Reproduce

```bash
# on the bench host, with .env holding TOGETHER_API_KEY and ANTHROPIC_API_KEY
NUM_TASKS=20 TRIALS=4 MAX_STEPS=40 MAX_CONC=6 scripts/run_suite.sh
python harness/suite_report.py results/runs retail
```

litellm, tau2 v0.2.0, transformers versions recorded per run in
`results/runs/<tag>_manifest.json`.
