# Stage 2 result: parity on easy tasks; the pass^k "uplift" was a metric artifact

Date 2026-05-29. tau2 telecom, 6 single-issue account tasks x 8 trials = 48
sims/arm. Qwen3.5-9B. Arms: raw / B1 (gate) / B3 (gate + per-phase prompts).

## What the headline pass^k suggested (and why it was misleading)

pass^k by arm looked like a big consistency win (raw pass^8 0.17 vs FSM 0.50,
decay halved). It is NOT a real uplift. pass^8 contributes 1 only if a task
passed ALL 8 trials. With ~90% per-trial success, whether a task lands on 7/8
or 8/8 is mostly binomial luck, and 7/8 scores pass^8 = 0 (same as 0/8). The
dramatic decaying curve is the metric exponentially punishing one unlucky trial
per task, not real unreliability.

## Per-task ground truth (successes out of 8)

| task | raw | B1 | B3 |
|---|---|---|---|
| data_usage_exceeded | 7 | 8 | 7 |
| roaming_disabled_off | 7 | 7 | 8 |
| roaming_disabled_on | 7 | 7 | 8 |
| contract_end_suspension | 7 | 8 | 6 |
| lock_sim_card_pin | 7 | 8 | 7 |
| overdue_bill_suspension | 8 | 5 | 8 |
| total | 43 | 43 | 44 |

Raw is 7/8 or 8/8 on every task (already consistent). Totals 43/43/44,
avg_reward 0.896/0.896/0.917. This is parity. B1 even regressed one task
(overdue_bill 8->5) while improving others; gains and losses cancel.

## Mechanism check

Required assistant actions are taken correctly in ~7/7 or 8/8 of trials in
EVERY arm including raw. These single-issue tasks are easy enough (pass^1 ~0.90)
that raw already follows the procedure; there is no procedure-failure for the
gate to fix, so it is neutral (and occasionally perturbs a task).

## Honest conclusion

- On easy, near-ceiling tasks the FSM is capability-NEUTRAL (parity). Supports
  the modest claim that enforcement is free of capability cost (so governance is
  free), NOT a consistency uplift.
- Phoebe remains the one genuine uplift (raw actually fails procedurally there).
- A real consistency uplift needs tasks where raw is genuinely flaky
  (pass^1 ~0.5-0.7 with real trial-to-trial procedure variance), not
  near-ceiling. tau2 telecom lacks that band (singles too easy, compounds
  below the capability floor). Next: retail/airline, harder personas, or a
  weaker model.

## Methodological lesson

Always read per-task success counts before trusting a pass^k curve. Near the
ceiling with few trials, pass^k amplifies binomial noise into apparent signal.
