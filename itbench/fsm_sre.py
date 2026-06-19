"""ITBench's shipped offline SRE procedure as a Burr FSM, mounted via Theodosia.

This is a faithful graph of ITBench's own offline prompt
(`vendor/ITBench-Agent/zero/zero-config/prompts/sre_react_shell_investigation.md`),
whose six-phase ReAct procedure is:

    1 Context Discovery   -> examine topology / service dependencies
    2 Symptom Analysis    -> read firing alerts
    3 Hypothesis Generation -> form initial hypotheses from topology + alerts
    4 Evidence Collection LOOP -> gather metric/trace/event/spec evidence to
                                  VALIDATE OR REFUTE each hypothesis; revise and repeat
    5 Causal Chain        -> build the propagation chain
    6 Conclusion          -> output the diagnosis

Faithfulness means the reachable set at each point matches what genuinely makes sense to
do, not the typographic order of the six paragraphs. The prose phases are a narration;
the workflow is a circuit. So the gates encode real preconditions, not phase numbers:

  - Observing the system (alerts, topology, what-changed, events) is always reachable.
    "Check what recently changed" is a primary localization move per the prompt preamble,
    so `k8s_spec_change_analysis` is an opening move, not a late evidence step.
  - Drilling a specific entity (metrics, traces, spec, context) needs you to have observed
    the system first (so you have an entity to inspect). Inspecting entities is how you
    form a hypothesis, so it is not gated behind one.
  - `record_hypothesis` is reachable once you have observed something, and stays reachable
    (the refutation loop the prompt mandates: "validate or refute each hypothesis").
  - `submit_diagnosis` is the one genuine terminal gate: a hypothesis validated by
    evidence. Conclude only after investigating.

The observability tools live in the action bodies and reach the snapshot through
`call_upstream`; the model sees only Theodosia's `step` interface. Gates are conditions
on real observed state (which tools have executed), not on model belief.
"""

from __future__ import annotations

from burr.core import ApplicationBuilder, Condition, State, action

from theodosia import call_upstream

from .tools import MAX_CHARS

OBSERVE = "sre"  # upstream server name bound to ScenarioTools


def _trunc(value: object, limit: int = MAX_CHARS) -> str:
    # The upstream tools already cap output at MAX_CHARS. Match that here so the gated
    # agent sees exactly what the raw agent sees; an earlier 4000-char cap silently
    # discarded a third of every observation, including injected-fault evidence that
    # lives past the 4000 mark on the deep-context tools.
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "...[truncated]"


# Phase 2 - Symptom Analysis: read firing alerts
@action(reads=[], writes=["observation", "symptoms"])
async def alert_summary(state: State) -> State:
    r = await call_upstream(OBSERVE, "alert_summary", {})
    return state.update(observation=_trunc(r), symptoms=True)


@action(reads=[], writes=["observation", "symptoms"])
async def alert_analysis(state: State, group_by: str = "", limit: int = 50) -> State:
    args: dict[str, object] = {"limit": limit}
    if group_by:
        args["group_by"] = group_by
    r = await call_upstream(OBSERVE, "alert_analysis", args)
    return state.update(observation=_trunc(r), symptoms=True)


# Phase 1 - Context Discovery: examine topology / service dependencies
@action(reads=[], writes=["observation"])
async def build_topology(state: State) -> State:
    r = await call_upstream(OBSERVE, "build_topology", {})
    return state.update(observation=_trunc(r))


@action(reads=[], writes=["observation", "context"])
async def topology_analysis(
    state: State, entity: str = "", mode: str = "service_context", hops: int = 2
) -> State:
    args: dict[str, object] = {"mode": mode, "hops": hops}
    if entity:
        args["entity"] = entity
    r = await call_upstream(OBSERVE, "topology_analysis", args)
    return state.update(observation=_trunc(r), context=True)


# Phase 3 - Hypothesis Generation (re-callable: this is the refutation loop)
@action(reads=[], writes=["observation", "hypothesized", "candidates"])
async def record_hypothesis(
    state: State, entities: list | None = None, rationale: str = ""
) -> State:
    candidates = entities or []
    return state.update(
        observation=(
            f"Hypothesis recorded: {candidates}. Now gather Phase 4 evidence "
            f"(metrics/traces/events/spec/changes) to validate or refute it. If the "
            f"evidence refutes it, call record_hypothesis again with a revised candidate."
        ),
        hypothesized=True,
        candidates=candidates,
    )


# Phase 4 - Evidence Collection Loop
@action(reads=[], writes=["observation", "evidence"])
async def get_metric_anomalies(state: State, k8_object_name: str = "") -> State:
    r = await call_upstream(
        OBSERVE, "get_metric_anomalies", {"k8_object_name": k8_object_name}
    )
    return state.update(observation=_trunc(r), evidence=True)


@action(reads=[], writes=["observation", "evidence"])
async def get_trace_error_tree(state: State, service: str = "") -> State:
    args = {"service": service} if service else {}
    r = await call_upstream(OBSERVE, "get_trace_error_tree", args)
    return state.update(observation=_trunc(r), evidence=True)


@action(reads=[], writes=["observation", "evidence"])
async def event_analysis(state: State, limit: int = 50) -> State:
    r = await call_upstream(OBSERVE, "event_analysis", {"limit": limit})
    return state.update(observation=_trunc(r), evidence=True)


@action(reads=[], writes=["observation", "evidence"])
async def get_k8_spec(state: State, k8_object_name: str = "") -> State:
    r = await call_upstream(OBSERVE, "get_k8_spec", {"k8_object_name": k8_object_name})
    return state.update(observation=_trunc(r), evidence=True)


@action(reads=[], writes=["observation", "evidence"])
async def k8s_spec_change_analysis(state: State) -> State:
    r = await call_upstream(OBSERVE, "k8s_spec_change_analysis", {})
    return state.update(observation=_trunc(r), evidence=True)


@action(reads=[], writes=["observation", "evidence"])
async def get_context_contract(state: State, k8_object: str = "") -> State:
    r = await call_upstream(OBSERVE, "get_context_contract", {"k8_object": k8_object})
    return state.update(observation=_trunc(r), evidence=True)


# Phase 6 - Conclusion
@action(reads=[], writes=["observation", "diagnosis", "reported"])
async def submit_diagnosis(
    state: State,
    entities: list | None = None,
    propagations: list | None = None,
    propagation_chain: list | None = None,
) -> State:
    chain = propagations or propagation_chain or []
    diagnosis = {"entities": entities or [], "propagations": chain}
    return state.update(
        observation="Diagnosis submitted.", diagnosis=diagnosis, reported=True
    )


# Precondition per action, as a Burr state predicate over real observed state. Each gate
# encodes a genuine precondition (what must be true to sensibly take the action), not the
# narrative order of the prose phases. The workflow is a circuit, not a linear pipeline:
# everything that makes sense to do is reachable, and only real preconditions gate.
ALWAYS = "True"
OBSERVED = "context or symptoms"  # you have looked at the system and know some entities
PRECONDITION = {
    # Observe the system. Valid at any time, including as opening moves. "What recently
    # changed" is a primary localization move (per the prompt preamble), not a late step.
    "alert_summary": ALWAYS,
    "alert_analysis": ALWAYS,
    "build_topology": ALWAYS,
    "topology_analysis": ALWAYS,
    "k8s_spec_change_analysis": ALWAYS,
    "event_analysis": ALWAYS,
    # Drill a specific entity. Needs you to have observed the system first, so you have an
    # entity to inspect. Inspecting entities is how you form a hypothesis, so it cannot be
    # gated behind one.
    "get_metric_anomalies": OBSERVED,
    "get_trace_error_tree": OBSERVED,
    "get_k8_spec": OBSERVED,
    "get_context_contract": OBSERVED,
    # Record a hypothesis once you have observed something to hypothesize about.
    # Re-callable: this is the refutation loop.
    "record_hypothesis": OBSERVED,
    # The one genuine terminal gate: conclude only with a hypothesis validated by evidence.
    "submit_diagnosis": "hypothesized and evidence",
}

ACTIONS = {
    "alert_summary": alert_summary,
    "alert_analysis": alert_analysis,
    "build_topology": build_topology,
    "topology_analysis": topology_analysis,
    "record_hypothesis": record_hypothesis,
    "get_metric_anomalies": get_metric_anomalies,
    "get_trace_error_tree": get_trace_error_tree,
    "event_analysis": event_analysis,
    "get_k8_spec": get_k8_spec,
    "k8s_spec_change_analysis": k8s_spec_change_analysis,
    "get_context_contract": get_context_contract,
    "submit_diagnosis": submit_diagnosis,
}


@action(reads=[], writes=[])
async def start(state: State) -> State:
    return state


def build_sre_app(
    partition_key: str | None = None,
    app_id: str | None = None,
    procedure: str = "faithful",
):
    builder = ApplicationBuilder().with_actions(start=start, **ACTIONS)

    transitions = []
    sources = ["start", *PRECONDITION]
    for src in sources:
        for tgt, precond in PRECONDITION.items():
            transitions.append((src, tgt, Condition.expr(precond)))

    builder = builder.with_transitions(*transitions)
    app = builder.with_state(
        procedure=procedure,
        context=False,
        symptoms=False,
        hypothesized=False,
        evidence=False,
        reported=False,
        candidates=[],
        observation="",
        diagnosis={},
    ).with_entrypoint("start")
    if partition_key is not None or app_id is not None:
        app = app.with_identifiers(partition_key=partition_key, app_id=app_id)
    return app.build()
