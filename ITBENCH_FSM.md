# ITBench SRE Investigation FSM

A faithful graph of ITBench's own shipped offline agent prompt,
`vendor/ITBench-Agent/zero/zero-config/prompts/sre_react_shell_investigation.md`,
encoded as a Burr finite-state machine and mounted as a Theodosia MCP server.
Implemented in `itbench/fsm_sre.py`; the observability tools it calls are in
`itbench/sre_mcp.py` over `itbench/tools.py`.

The design rule: the FSM is a graph of the *real* shipped procedure, not a paraphrase
and not a linear pipeline. The shipped prompt is a six-phase ReAct procedure with an
evidence-collection loop, so the FSM is a cyclic graph that encodes those phases and
that loop, and nothing more.

## The shipped procedure

From the prompt's "INVESTIGATION WORKFLOW (DO NOT SKIP STEPS)":

1. **Context Discovery** — examine the service topology / dependencies.
2. **Symptom Analysis** — read the firing alerts; note entity, kind, start/end,
   duration, frequency.
3. **Hypothesis Generation** — from topology and alerts, "create initial hypotheses"
   and a validation plan.
4. **Evidence Collection Loop** — gather event/metric/trace/spec evidence to "validate
   or refute each hypothesis"; "do not jump to conclusions". If evidence refutes the
   hypothesis, form a new one and gather more. This is a loop.
5. **Causal Chain Construction** — build Root Cause -> Intermediate -> Impacted.
6. **Conclusion** — output the diagnosis.

## The graph

```
            ┌─ Phase 1 CONTEXT ─ build_topology, topology_analysis ─┐
   start ──▶┤                                                       ├─▶ Phase 3        ─▶ Phase 4 EVIDENCE ─▶ Phase 6
            └─ Phase 2 SYMPTOMS ─ alert_summary, alert_analysis ────┘   record_hypothesis   get_metric_anomalies   submit_
                                                                          ▲                  get_trace_error_tree    diagnosis
                                                                          │                  event_analysis
                                                                          │                  get_k8_spec
                                                                          └── refute/revise ─ k8s_spec_change_analysis
                                                                             (loop)           get_context_contract
```

Phases 1 and 2 are both discovery and are always reachable. Phase 3 unlocks once both
have run. Phase 4 unlocks once a hypothesis exists. Phase 6 unlocks once evidence has
been gathered. The loop is the edge from Phase 4 back to Phase 3.

## The gates, as conditions on real observed state

Every gate is a predicate over flags set only when a tool has actually executed.
Theodosia reports an action reachable exactly when its precondition holds and returns a
structured `invalid_transition` (with `valid_next_actions`) otherwise.

| Phase action | Precondition | Sets |
|---|---|---|
| `alert_summary`, `alert_analysis` (Phase 2) | always | `symptoms` |
| `build_topology` (prep), `topology_analysis` (Phase 1) | always | `context` (topology_analysis) |
| `record_hypothesis` (Phase 3) | `context and symptoms` | `hypothesized` |
| Phase 4 evidence tools (6) | `hypothesized` | `evidence` |
| `submit_diagnosis` (Phase 6) | `evidence` | `reported` (terminal) |

- **Hypothesis requires context and symptoms.** Faithful to Phases 1-2 preceding Phase
  3: you cannot name a candidate before you have examined the topology and read the
  alerts.
- **Evidence requires a hypothesis.** Faithful to Phase 4 following Phase 3: the
  evidence-collection step in the shipped prompt is explicitly about validating or
  refuting a stated hypothesis.
- **Report requires evidence.** Faithful to Phase 6 following Phase 4: "do not jump to
  conclusions; validate every hypothesis with real evidence."
- **The loop.** `record_hypothesis` is gated on `context and symptoms`, which stay true
  through Phase 4, so it remains reachable while gathering evidence. The agent records a
  hypothesis, gathers evidence, and, if refuted, records a revised hypothesis. This
  cyclic edge is the load-bearing part of the design.

## Why the loop matters (and why a linear chain does not)

An earlier linear version of this FSM gated the same phases but did not surface the
refutation loop, and it regressed against the prompted baseline: the agent committed to
its first hypothesis (the downstream victim that the loudest alert points at) and could
not escape it. The shipped prompt is explicit that hypotheses are plural and disposable
("validate or refute each hypothesis"). Encoding that as a real cycle is what lets the
agent revise from the victim to the upstream cause. In the pilot (`RESULTS.md`), 10 of 15
gated runs recorded more than one hypothesis, and the revision consistently moved from a
downstream service to the true root cause (a changed ConfigMap, or a Chaos Mesh entity).

## What the FSM deliberately does not enforce

- It does not check that a hypothesis is correct or that evidence supports it.
  `evidence` means an evidence tool ran, not that the data confirmed anything.
- It does not cap or require a number of tools per phase, or a number of loop iterations.
- It does not constrain the content of the final entity list or chain beyond requiring
  the procedure to have been followed.

This keeps the A/B fair: both arms get ITBench's identical shipped prompt and the
identical tool implementations; Arm B's only addition is that the six-phase procedure,
including the loop, is enforced rather than merely described.

## Validation

The FSM mounts cleanly via `theodosia.mount`. Against the real Scenario-2 snapshot: a
premature `record_hypothesis` (before context+symptoms), a premature evidence tool
(before a hypothesis), and a premature `submit_diagnosis` (before evidence) all return
`invalid_transition` with the correct valid set; the happy path is accepted in order;
and `record_hypothesis` is reachable again after evidence has been gathered, confirming
the loop. The gate structure is verified end to end before any agent is attached.
