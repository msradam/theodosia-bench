# theodosia-tau2

An empirical study of procedure enforcement for LLM agents, run on
[tau2-bench](https://github.com/sierra-research/tau2-bench).

## Question

Agents are unreliable at following multi-step policies. The common response
is to restrict the agent's **tools**. This study tests a different axis:
restrict the agent's **procedure** (which actions are reachable from the
current state, phase ordering, termination) while leaving the tool surface
open.

The instrument is [Theodosia](https://github.com/msradam/theodosia), which
mounts a [Burr](https://burr.dagworks.io/) finite-state machine as an MCP
server. Each FSM transition gates which action the agent may take next; the
agent still chooses freely within what the procedure allows.

## Hypothesis

Procedure enforcement improves consistency more than it improves peak
capability. Concretely:

> Encoding a domain policy as an enforced FSM raises pass^k (success across
> k independent trials of the same task) more than it raises pass@1.

A raw-tool agent can follow the policy *sometimes* (acceptable pass@1) but
does so inconsistently, so pass^k decays as k grows. Enforcing the procedure
flattens that decay.

## Design

One manipulated variable: whether the procedure is enforced by a state
machine or only described in the prompt.

| | Tools | Policy text in prompt | Procedure enforcement |
|---|---|---|---|
| **A (baseline)** | open (tau2 native) | yes | none |
| **B (treatment)** | open (tau2 native) | yes, identical to A | FSM via Theodosia |

Held constant across A and B: model, tool set, tool execution (tau2's
environment runs the tools), policy text, user simulator, task set, seeds.

### Confounds controlled

1. **Policy restatement.** B must not re-explain the procedure in its prompt.
   Both arms get the identical policy document. B's only addition is
   enforcement, so any gain is attributable to structure, not repetition.
2. **Tool-surface restriction.** Theodosia's STEP mode exposes one `step`
   tool over an open action namespace. This is an open capability surface
   with a gated procedure, not a narrowed tool set. The narrow-surface arm
   (prior internal observation: a narrow surface matches raw tools but does
   not beat them) is out of scope here and noted as future ablation.

## Metric

Primary: **pass^k** per domain, reported across k trials, with the pass@1 vs
pass^k gap as the headline figure. Secondary: pass@1 per domain. Success
determined by tau2's own evaluation (see scoping notes).

## Status

Smoke harness built. tau2-bench is pinned as a submodule at v0.2.0
(tau-squared); a Python 3.13 venv has it installed editable. `scripts/`
and `harness/` run the stock baseline on `telecom_small` and classify the
failures (pass^k decay, termination reasons, procedure-shaped vs
content-shaped). See `docs/smoke-plan.md`. The baseline run needs API keys
and costs a few dollars; everything up to the API call is verified. Next:
run Stage 0/1 to decide whether the failures are FSM-addressable before
building any FSM.

## Layout

```
docs/        study plan, scoping notes, design decisions
harness/     tau2 agent adapter routing tool selection through Theodosia
fsm/         per-domain policy-as-FSM Burr graphs
results/     run outputs, figures
```

## Related

- Theodosia: https://github.com/msradam/theodosia
- tau2-bench (Sierra Research)
- Burr (DAGWorks)
