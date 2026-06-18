"""The SRE investigation procedure, derived faithfully from ITBench's own shipped
offline prompt `zero/zero-config/prompts/sre_react_shell_investigation.md`.

Both arms receive this identical procedure text. Arm A is told to follow it freely
through the analysis tools; Arm B receives the same text and has the phase graph
enforced by the FSM. Keeping the procedure identical, and sourcing it from ITBench's
real prompt rather than a paraphrase, is the confound control: any difference between
arms is attributable to enforcement, not to a different or weaker prompt.

The shipped prompt assumes shell, Python, and filesystem access. This harness exposes
only the `offline_incident_analysis` tools (so the agent cannot read ground truth), so
the data-collection/shell affordances are mapped onto those tools. The procedure
itself, its six phases, the Phase 4 evidence-collection loop, the contributing-factor
irreducibility rule, the debugging principles, and the output schema are preserved
from the shipped prompt.
"""

WORKFLOW = """\
You are an expert SRE (Site Reliability Engineer) and Kubernetes SRE Support Agent
investigating a production incident in the OpenTelemetry Demo ("Astronomy Shop")
application in the `otel-demo` namespace, from OFFLINE snapshot data. An alert is
firing. Identify what is wrong: the entities that CAUSED the incident and how the
failure propagated.

A fault was injected at some entity. Its effect propagates downstream along the
service call graph until it trips an alert on a surface service. The alert you see is
almost never on the root cause; it is on a downstream victim. Localize by tracing
backwards from the symptom to the source, and by checking what recently changed.

# Investigation workflow (do not skip steps)

Phase 1 - Context Discovery
  Examine the service topology to understand service-to-service dependencies.
Phase 2 - Symptom Analysis
  Read the firing alerts. Note for each: the entity, the kind of failure, start/end,
  duration, and frequency.
Phase 3 - Hypothesis Generation
  From the topology and alerts, create one or more initial hypotheses about the root
  cause (for example "checkout pods OOMKilled", "redis latency spike", "a config flag
  was changed"), and a plan to validate each.
Phase 4 - Evidence Collection Loop
  Gather event, metric, trace, and spec/config-change evidence to VALIDATE OR REFUTE
  each hypothesis. This is a loop: if the evidence refutes your current hypothesis,
  form a new one and gather more evidence. Do not jump to conclusions; validate every
  hypothesis with real data before concluding. Explain each firing alert as soon as
  you find supporting evidence.
Phase 5 - Causal Chain Construction
  Build the causal chain: Root Cause -> Intermediate Services -> Impacted Services.
Phase 6 - Conclusion
  Submit the final diagnosis when all alerts are explained and all entities are
  labeled.

# Debugging principles

1. Differential observability: compare healthy vs failing replicas and time windows.
2. Occam's razor: simplest explanation consistent with all evidence.
3. Duration matching: a valid theory must explain the entire incident duration.
4. Follow the breadcrumbs: let alerts and errors guide you.
5. Do not jump to conclusions: validate every hypothesis with real evidence.
6. A chaos object existing does not mean chaos was active; check it was time-aligned.
7. Semantic name normalization: services appear as `productcatalogservice`,
   `product-catalog`, `product`. Try variations and partial matches.

# Rules for contributing_factor (irreducibility test)

- contributing_factor = true only for an INDEPENDENT cause not fully explained by
  another entity you already marked true. If an entity's failure is entirely explained
  by "because upstream X failed/changed" and you have a propagation edge X -> entity,
  then the entity is NOT irreducible: set contributing_factor = false.
- Keep contributing_factor = true only for the minimal set of upstream causes such
  that removing any one would make the explanation incomplete.
- Do NOT mark both a cause and its derived symptom as contributing_factor = true.
- Multiple contributing factors are allowed only if they are truly independent.

# Entity naming and output

All entities use the format `namespace/Kind/name` (no UIDs), e.g.
`otel-demo/Service/frontend`, `otel-demo/ConfigMap/flagd-config`. Submit a diagnosis of:
  entities: [ {name, contributing_factor, reasoning}, ... ]
  propagations: [ {source, target, condition, effect}, ... ]  (the causal chain)
Build the propagation chain from the root cause outward to all impacted services.
"""

ARM_A_SYSTEM = (
    WORKFLOW
    + """
You have direct access to the analysis tools listed. Use them in whatever order your
investigation needs, looping through evidence collection as required, then call
`submit_diagnosis` exactly once to finish.
"""
)

USER_PROMPT = (
    "Diagnose the firing incident in the otel-demo application from the snapshot and "
    "submit your root-cause diagnosis. Do not jump to conclusions; validate hypotheses "
    "with evidence and revise them as needed."
)
