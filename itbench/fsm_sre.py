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

Faithfulness means the structure encodes the verbatim phases as a circuit, gating on real
preconditions rather than the typographic order of the paragraphs:

  - Phase 1/2 (Context Discovery, Symptom Analysis): observe the system (alerts, topology,
    events) is always reachable. `k8s_spec_change_analysis` ("what changed") is an opening
    move on the verbatim authority of Debugging Principle 6 ("verify a chaos experiment was
    running AND time-aligned"), a mandatory cross-cutting principle, not a late step.
  - Phase 3 (Hypothesis Generation): `record_hypothesis` reachable once you have observed
    the system; stays reachable (the Phase 4 refutation loop, "validate or refute each").
  - Phase 4 (Evidence Collection Loop): the entity-drill tools (metrics, traces, spec,
    context) gather evidence to validate or refute a hypothesis, so they follow one.
  - Phase 6 (Conclusion): `submit_diagnosis` is the one terminal gate, a hypothesis
    validated by evidence.

The observability tools live in the action bodies and reach the snapshot through
`call_upstream`; the model sees only Theodosia's `step` interface. Gates are conditions
on real observed state (which tools have executed), not on model belief.
"""

from __future__ import annotations

from burr.core import ApplicationBuilder, Condition, State, action

from theodosia import call_upstream

from .tools import MAX_CHARS, normalize_entities

OBSERVE = "sre"  # upstream server name bound to ScenarioTools


def _trunc(value: object, limit: int = MAX_CHARS) -> str:
    # The upstream tools already cap output at MAX_CHARS. Match that here so the gated
    # agent sees exactly what the raw agent sees; an earlier 4000-char cap silently
    # discarded a third of every observation, including injected-fault evidence that
    # lives past the 4000 mark on the deep-context tools.
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "...[truncated]"


def _ev(state: State, r: object, action: str, target: str) -> dict:
    """Update dict for an evidence action: set the transient observation and append a
    compact finding to the accumulating evidence log (the machine's working memory)."""
    snippet = " ".join(str(r)[:240].split())
    entry = {"action": action, "target": target, "finding": snippet}
    return {
        "observation": _trunc(r),
        "evidence": True,
        "evidence_log": [*(state.get("evidence_log") or []), entry],
    }


# Phase 2 - Symptom Analysis: read firing alerts
@action(reads=["evidence_log"], writes=["observation", "symptoms", "evidence_log"])
async def alert_summary(state: State) -> State:
    r = await call_upstream(OBSERVE, "alert_summary", {})
    return state.update(symptoms=True, **_ev(state, r, "alert_summary", ""))


@action(reads=["evidence_log"], writes=["observation", "symptoms", "evidence_log"])
async def alert_analysis(state: State, group_by: str = "", limit: int = 50) -> State:
    args: dict[str, object] = {"limit": limit}
    if group_by:
        args["group_by"] = group_by
    r = await call_upstream(OBSERVE, "alert_analysis", args)
    return state.update(symptoms=True, **_ev(state, r, "alert_analysis", group_by))


# Phase 1 - Context Discovery: examine topology / service dependencies
@action(reads=["evidence_log"], writes=["observation", "evidence_log"])
async def build_topology(state: State) -> State:
    r = await call_upstream(OBSERVE, "build_topology", {})
    return state.update(**_ev(state, r, "build_topology", ""))


@action(reads=["evidence_log"], writes=["observation", "context", "evidence_log"])
async def topology_analysis(
    state: State, entity: str = "", mode: str = "service_context", hops: int = 2
) -> State:
    args: dict[str, object] = {"mode": mode, "hops": hops}
    if entity:
        args["entity"] = entity
    r = await call_upstream(OBSERVE, "topology_analysis", args)
    return state.update(context=True, **_ev(state, r, "topology_analysis", entity))


# Phase 3 - Hypothesis Generation (re-callable: this is the refutation loop)
@action(
    reads=["hypotheses"],
    writes=["observation", "hypothesized", "candidates", "hypotheses"],
)
async def record_hypothesis(
    state: State, entities: list | None = None, rationale: str = ""
) -> State:
    candidates = entities or []
    hyp = {"entities": candidates, "rationale": rationale}
    return state.update(
        observation=(
            f"Hypothesis recorded: {candidates}. Now gather Phase 4 evidence "
            f"(metrics/traces/events/spec/changes) to validate or refute it. If the "
            f"evidence refutes it, call record_hypothesis again with a revised candidate."
        ),
        hypothesized=True,
        candidates=candidates,
        hypotheses=[*(state.get("hypotheses") or []), hyp],
    )


# Phase 4 - Evidence Collection Loop
@action(reads=["evidence_log"], writes=["observation", "evidence", "evidence_log"])
async def get_metric_anomalies(state: State, k8_object_name: str = "") -> State:
    r = await call_upstream(
        OBSERVE, "get_metric_anomalies", {"k8_object_name": k8_object_name}
    )
    return state.update(**_ev(state, r, "get_metric_anomalies", k8_object_name))


@action(reads=["evidence_log"], writes=["observation", "evidence", "evidence_log"])
async def get_trace_error_tree(state: State, service: str = "") -> State:
    args = {"service": service} if service else {}
    r = await call_upstream(OBSERVE, "get_trace_error_tree", args)
    return state.update(**_ev(state, r, "get_trace_error_tree", service))


@action(reads=["evidence_log"], writes=["observation", "evidence", "evidence_log"])
async def event_analysis(state: State, limit: int = 50) -> State:
    r = await call_upstream(OBSERVE, "event_analysis", {"limit": limit})
    return state.update(**_ev(state, r, "event_analysis", ""))


@action(reads=["evidence_log"], writes=["observation", "evidence", "evidence_log"])
async def get_k8_spec(state: State, k8_object_name: str = "") -> State:
    r = await call_upstream(OBSERVE, "get_k8_spec", {"k8_object_name": k8_object_name})
    return state.update(**_ev(state, r, "get_k8_spec", k8_object_name))


@action(reads=["evidence_log"], writes=["observation", "evidence", "evidence_log"])
async def k8s_spec_change_analysis(state: State) -> State:
    r = await call_upstream(OBSERVE, "k8s_spec_change_analysis", {})
    return state.update(**_ev(state, r, "k8s_spec_change_analysis", ""))


@action(reads=["evidence_log"], writes=["observation", "evidence", "evidence_log"])
async def get_context_contract(state: State, k8_object: str = "") -> State:
    r = await call_upstream(OBSERVE, "get_context_contract", {"k8_object": k8_object})
    return state.update(**_ev(state, r, "get_context_contract", k8_object))


# Phase 6 - Conclusion
@action(reads=[], writes=["observation", "diagnosis", "reported"])
async def submit_diagnosis(
    state: State,
    entities: list | None = None,
    propagations: list | None = None,
    propagation_chain: list | None = None,
) -> State:
    chain = propagations or propagation_chain or []
    diagnosis = {"entities": normalize_entities(entities), "propagations": chain}
    return state.update(
        observation="Diagnosis submitted.", diagnosis=diagnosis, reported=True
    )


# Precondition per action, as a Burr state predicate over real observed state. Each gate
# encodes a genuine precondition (what must be true to sensibly take the action), not the
# narrative order of the prose phases. The workflow is a circuit, not a linear pipeline:
# everything that makes sense to do is reachable, and only real preconditions gate.
ALWAYS = "True"
OBSERVED = "context or symptoms"  # Phase 1/2 done: you have looked at the system
PRECONDITION = {
    # Phase 1 Context Discovery + Phase 2 Symptom Analysis: observe the system. Always
    # reachable. k8s_spec_change_analysis ("what changed") is an opening move too, on the
    # verbatim authority of Debugging Principle 6 ("verify a chaos experiment was running
    # AND time-aligned"), a MANDATORY cross-cutting principle, not a late evidence step.
    "alert_summary": ALWAYS,
    "alert_analysis": ALWAYS,
    "build_topology": ALWAYS,
    "topology_analysis": ALWAYS,
    "k8s_spec_change_analysis": ALWAYS,
    "event_analysis": ALWAYS,
    # Phase 3 Hypothesis Generation: form hypotheses once you have observed the system.
    # Re-callable: this is the Phase 4 refutation loop ("validate or refute each").
    "record_hypothesis": OBSERVED,
    # Phase 4 Evidence Collection Loop: gather entity evidence to validate or refute the
    # hypothesis. Per the verbatim phase ordering, this drilling follows a hypothesis.
    "get_metric_anomalies": "hypothesized",
    "get_trace_error_tree": "hypothesized",
    "get_k8_spec": "hypothesized",
    "get_context_contract": "hypothesized",
    # Phase 6 Conclusion: the one genuine terminal gate, a hypothesis validated by
    # evidence.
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
        evidence_log=[],
        hypotheses=[],
    ).with_entrypoint("start")
    if partition_key is not None or app_id is not None:
        app = app.with_identifiers(partition_key=partition_key, app_id=app_id)
    return app.build()
