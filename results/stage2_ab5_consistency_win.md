# Stage 2 result: FSM enforcement improves pass^k consistency

Date 2026-05-29. tau2 telecom, 6 single-issue account tasks x 8 trials = 48
sims/arm. Agent + user simulator: Qwen3.5-9B via Together (openai-compat).
Three arms: raw (llm_agent) / B1 (fsm_telecom, gate only, terse) / B3
(fsm_stateflow, gate + per-phase prompts). Empty-injection counts equal across
arms (37/37/39), so the robustness layer is neutral.

## pass^k

| k | raw | B1 | B3 |
|---|-----|----|----|
| 1 | 0.90 | 0.90 | 0.92 |
| 2 | 0.79 | 0.81 | 0.84 |
| 3 | 0.69 | 0.74 | 0.77 |
| 4 | 0.58 | 0.68 | 0.70 |
| 5 | 0.48 | 0.63 | 0.64 |
| 6 | 0.38 | 0.58 | 0.59 |
| 7 | 0.27 | 0.54 | 0.54 |
| 8 | 0.17 | 0.50 | 0.50 |
| decay 1->8 | +0.73 | +0.40 | +0.42 |
| avg_reward | 0.896 | 0.896 | 0.917 |
| success | 43/48 | 43/48 | 44/48 |

## Read

- pass^1 unchanged (0.90 -> 0.90/0.92): enforcement is capability-neutral on a
  single attempt.
- pass^8: FSM 0.50 vs raw 0.17 (~3x); decay halved (0.40 vs 0.73). The FSM
  curve dominates raw at every k>=3 and the gap widens monotonically, the
  robust evidence is the curve shape, not the endpoint.
- The gate (B1) drives almost the entire gain; per-phase prompting (B3) adds a
  sliver (one success, slightly higher low-k), weakly dominating B1. Pure
  enforcement, identical prompt, open toolset, is the lever. This isolates
  enforcement from the prompting bundle that the literature could not separate.

## Claim

FSM procedure enforcement is capability-neutral on single attempts and
substantially improves multi-attempt reliability (pass^k), while providing
audit/replay/fork/artifact for free. Pairs with Phoebe (FSM rescues capability
when failures are procedure-shaped: 0.15 -> 1.0). Combined: neutral on peak,
positive on consistency and on procedure-failure regimes.

## Caveats / to harden

- n=6 tasks (all single-issue account tasks tau2 telecom has). pass^8 is 1 vs 3
  rock-solid tasks; cite the curve, not the point.
- One model (Qwen3.5-9B), one domain (telecom). Replicate on tau2 retail/airline
  (more account tasks -> real n) and a second model to move from strong signal
  to established result.
- Compound multi-issue tasks (telecom_full with '|') are below the capability
  floor (raw 0/48); single-issue tasks are the informative regime here.
