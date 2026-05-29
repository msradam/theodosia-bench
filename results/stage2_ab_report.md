# Stage 2 A/B: first FSM test on tau2 (negative, diagnosed)

Date: 2026-05-29. Telecom, 4 account-action tasks x 4 trials, same model and
seed. Condition A = stock `llm_agent`; condition B = `fsm_telecom` (validator
wrapper: out-of-procedure tool calls refused and re-prompted). Model: Llama-3.3
-70B-Instruct-Turbo (agent and user simulator), via Together.

## Result

| | success | pass^1..4 |
|---|---|---|
| A baseline | 0/16 | 0,0,0,0 |
| B fsm | 0/16 | 0,0,0,0 |

No improvement. The FSM gate did not lift the score.

## Why (diagnosed)

1. **The model is below the tool-use floor.** 48% (baseline) and 56% (fsm) of
   all tool calls ERRORED: hallucinated tool names (`get_line_details`,
   `reboot_device`), calls to user-side device tools the agent does not have,
   and bad arguments. This is a capability failure. Procedure-gating decides
   which valid action is allowed when; it cannot make a model stop emitting
   invalid tool calls. With ~half of calls erroring, neither condition can
   complete the procedure.

2. **A passive validator has little leverage in tau2's loop.** The gate only
   refuses calls the agent makes; it cannot force an omitted resolving action.
   The agent "makes progress" by talking to the user, so it can fail by never
   attempting the required action, which the gate never sees. (Phoebe's FSM had
   teeth because progress REQUIRED calling gated FSM actions like advance_phase
   and conclude; tau2's loop has no such forced step.)

3. **Internal refusals are not observable in the saved results.** The agent's
   refuse-and-retry happens inside its turn; only the final returned message is
   logged. So we cannot yet measure how often the gate fired. Needs
   instrumentation (log refusals to a file).

4. **Task selection was hard.** The 4 chosen tasks were the ones baseline
   scored 0/4 on. Gating had to take a task from total failure to success.
   Tasks where baseline is partial (1-3/4) would be a fairer place to detect a
   lift.

## What this does and does not mean

- It does NOT refute the thesis. It refutes THIS setup: a too-weak model whose
  failures are tool-use chaos, plus a passive gate with no forced step.
- Phoebe remains the positive signal (strong model, active FSM with forced
  gated actions).

## Corrected next experiment

1. Use a model that uses tools cleanly but is weak on procedure discipline
   (the sweet spot for the thesis): a frontier model at low effort, or Kimi
   with the empty-message shim, or Claude Haiku. The Anthropic key is available.
2. Move from the passive validator to the active design: the agent steps an
   explicit Burr FSM (served by Theodosia) where concluding/resolving is a
   gated action it must call, so the gate can force the resolution step.
3. Include partial-baseline tasks, not only 0/4 tasks.
4. Instrument gate firing.
