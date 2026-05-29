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

## To harden (next)

- Scale to ~40-60 of retail's 114 tasks (n=12 is ~2 SE; real but not bulletproof).
- Second model (kill the Qwen-quirk objection) and the airline domain.
- Report pass^1 + per-task counts (not pass^k point estimates).
- Diagnose the 2 gate regressions (where did the gate wrongly block/derail?).
