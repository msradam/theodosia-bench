# Retail result: a real pass^1 uplift from FSM enforcement

Date 2026-05-29. tau2 retail, 12 tasks x 4 trials = 48 sims/arm. Qwen3.5-9B via
Together. Arms: raw (llm_agent) / retail_gate (B1, gate only) / retail_stateflow
(B3, gate + per-phase prompts). Regime confirmed beforehand: raw pass^1 = 0.56
with wide per-task variance (genuinely flaky, procedure-shaped, 1% tool error).

## Headline (pass^1 = raw success rate, unfakeable)

| arm | success | pass^1 |
|---|---|---|
| raw | 27/48 | 0.56 |
| retail_gate (B1) | 34/48 | 0.71 (+15 pts) |
| retail_stateflow (B3) | 32/48 | 0.67 (+11 pts) |

A genuine +15-point single-attempt uplift from the gate, on a failing baseline.
Same kind/magnitude as the literature (StateFlow +13, Flow-of-Action +28.5pts).

## Per-task verification (the check ab5 failed)

Gate vs raw, per task (out of 4): improved 7 tasks (incl. 1->3, 2->4, 0->1),
unchanged 3, regressed 2 (task1 2->1, task2 2->1). The gain is DISTRIBUTED
across many tasks, not one lucky ceiling task, so it is a real procedure fix,
not pass^k luck. Honest texture: the gate is a strong net win (+7 trials), not a
free lunch; it broke 2 tasks.

## Structural finding (repeated)

B1 (gate, 0.71) BEATS B3 (gate + per-phase prompts, 0.67). For the second time
(telecom showed the same), pure enforcement is the active ingredient and the
per-state-prompt bundle adds nothing (here slightly hurt). This isolates
enforcement, which no FSM paper in the survey does (they all bundle).

## Claim

On a genuinely-failing, procedure-shaped baseline, FSM enforcement (identical
prompt, open toolset) raises single-attempt success ~15 points. Combined with
Phoebe (procedure-failure rescue 0.15->1.0) and the telecom parity (neutral when
the model already succeeds), the unified picture: FSM enforcement is
capability-neutral where the model is competent and a real uplift where it fails
procedurally, plus free audit/replay/fork.

## Cross-family probe: Claude Haiku on retail (8 tasks x 2 trials)

Second model (different family, Anthropic). Clean substrate: 0% tool-error, no
empties, no rate-limit death at concurrency 2. But Haiku is DETERMINISTIC, not
flaky: per task it scores 2/2 or 0/2 (pass^1 = pass^2 = 0.62), no trial variance.
raw 10/16 (0.62) vs retail_gate 11/16 (0.69): the gate moved 2 of the 3
consistently-failed tasks off zero (0/2 -> 1/2) but regressed one it had aced
(2/2 -> 1/2). Net +1 on 16 sims = within noise. Not a replication.

Interpretation (coherent with everything): the gate's refuse-retry perturbs a
strong model's deterministic behavior, sometimes helping, sometimes hurting,
because a strong model rarely slips procedurally so there is little to fix. The
gate's benefit scales with the baseline's procedure-failure rate.

Unified picture across all runs: Phoebe (Kimi SRE, procedure-collapse) big
uplift 0.15->1.0; retail (Qwen, flaky) +15 pts real; retail (Haiku, strong) noise;
telecom (Qwen, near-ceiling) parity. Thesis: FSM enforcement helps in proportion
to the baseline's procedure-failure rate, neutral otherwise.

## To harden (next)

- Scale to ~40-60 of retail's 114 tasks (n=12 is ~2 SE; real but not bulletproof).
- Second model (kill the Qwen-quirk objection) and the airline domain.
- Report pass^1 + per-task counts (not pass^k point estimates).
- Diagnose the 2 gate regressions (where did the gate wrongly block/derail?).
