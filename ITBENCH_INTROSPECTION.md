# ITBench Introspection

Findings from reading [itbench-hub/ITBench](https://github.com/itbench-hub/ITBench),
the reference agent [ITBench-CISO-SRE-FinOps-Agent](https://github.com/itbench-hub/ITBench-CISO-SRE-FinOps-Agent),
the [ITBench-Evaluations](https://github.com/itbench-hub/ITBench-Evaluations) library,
and the [ITBench-Lite](https://huggingface.co/datasets/ibm-research/ITBench-Lite) snapshot dataset.
Clones are under `vendor/ITBench` and `vendor/ITBench-Agent`. One snapshot is under
`.itbench-data/` for format inspection.

This document answers the Step 1 questions and records the one decision that shapes
everything downstream: the live Kubernetes environment does not fit the target hardware,
and ITBench ships an officially supported offline path that makes it unnecessary for the
diagnosis task.

## TL;DR

- SRE scenarios are incident-diagnosis tasks on a single application (the OpenTelemetry
  Demo "Astronomy Shop") running on Kubernetes. A fault is injected; the agent must name
  the root-cause entities and the fault propagation chain.
- The scored agent output is a small JSON: a list of `entities`
  (`namespace/Kind/name` + `contributing_factor: bool`) and a `propagation_chain` (edges).
- The headline metric is **diagnosis quality**: root-cause entity precision/recall/F1
  (NTAM fault localization) and propagation-chain F1. Repair (`% Resolved`) is separate and
  needs a live cluster. Diagnosis is graph-overlap partial credit, not binary.
- The hosted leaderboard scores diagnosis on a backend API. The open-source local evaluator
  (`itbench_evaluations`) reproduces it with an **LLM-as-a-Judge**. The judge's only real job
  is fuzzy entity normalization, and the ground truth ships **explicit alias groups**, so the
  same metric is reproducible **deterministically**. We score deterministically and use no LLM
  judge anywhere.
- The full live stack needs 8 CPU / 16 GB / 50 GB and a 16 GB Podman VM. The Mac Mini is an
  M4 with 16 GB total RAM, so the live stack does not fit. ITBench-Lite snapshots (real
  captured metrics/traces/logs/alerts/k8s-state per scenario) replace the cluster for
  diagnosis. This is the documented workaround, not a shortcut.

## 1. SRE scenario types

One application under test: the **OpenTelemetry Demo / Astronomy Shop** in namespace
`otel-demo` (microservices: frontend, frontend-proxy, cart, checkout, payment, shipping,
currency, product-catalog, recommendation, ad, quote, email, accounting, fraud-detection,
plus kafka, valkey, postgresql, flagd, load-generator).

A scenario injects one or more faults and captures the resulting observability data. Faults
are tagged with one of six **categories** (from `LEADERBOARD_SRE.md` and per-scenario ground
truth `category` fields):

| Category | Example mechanism |
|---|---|
| Change | image/spec change, rollout of a broken container command |
| Configuration Setting | `flagd` feature-flag flip (e.g. `cartFailure` on), bad env var, wrong service selector |
| Resource Saturation | CPU/memory stress, valkey out-of-memory, API-server request surge |
| Resource Unavailable | scaled-to-zero workload, deleted service, unschedulable pod, missing image |
| Latency | injected network/JVM latency via Chaos Mesh |
| Other | catch-all (mixed mechanisms) |

The fault library has ~30 mechanism definitions
(`vendor/ITBench/schemas/json/faults/*.json` and `scenarios/sre/library/indexes/faults/*.json`),
many implemented through Chaos Mesh experiments or `flagd` config. The README advertises
"6 SRE scenarios and 21 mechanisms"; the current library is larger.

**ITBench-Lite** (the offline snapshot dataset we use) currently publishes **35 SRE
scenarios** for `v0.2` (`Scenario-1 .. Scenario-105`, non-contiguous). Each snapshot directory
contains:

```
Scenario-N/
  ground_truth.yaml          # fault, root-cause groups, propagations, recommended actions
  k8s_objects_raw.tsv        # every K8s object + spec at capture time
  k8s_events_raw.tsv         # K8s events
  otel_traces_raw.tsv        # distributed traces
  otel_logs_raw.tsv          # logs
  metrics/<svc|pod>_*.tsv     # per-entity metric time series
  alerts/alerts_at_*.json     # Prometheus alert snapshots over time
```

One snapshot is ~600-700 MB.

## 2. Tool surface

In the live benchmark the agent gets a kubeconfig and a Prometheus URL and queries
Kubernetes, Prometheus, Jaeger (traces), and ClickHouse (logs) directly. The observability
stack is Prometheus + OpenTelemetry collectors + Jaeger + ClickHouse, with Istio and Chaos
Mesh for mesh/fault injection.

The reference agent (`vendor/ITBench-Agent/sre_tools`) wraps all of this behind an MCP server,
`offline_incident_analysis`, that reads the **snapshot files** rather than a live cluster.
This is the tool surface we adopt for both arms. Its tools:

| Tool | Purpose |
|---|---|
| `build_topology` | build operational topology graph from app architecture + K8s objects |
| `topology_analysis` | dependencies / service call graph / K8s infra hierarchy |
| `alert_summary` / `alert_analysis` | which alerts fired, on what entity, for how long |
| `metric_analysis` / `get_metric_anomalies` | per-entity metric series and anomalies |
| `get_trace_error_tree` | error tree + latency percentiles from traces |
| `event_analysis` | K8s events filtered/grouped |
| `k8s_spec_change_analysis` / `get_k8_spec` | config drift and raw specs |
| `get_context_contract` | aggregate everything known about one entity |

Entity identifiers everywhere use `namespace/Kind/name` (e.g. `otel-demo/Service/cart`).

These tools are pure functions over snapshot data, which is exactly what Step 4 of the brief
wants: the observability connections live in the action bodies, and the model never touches
Prometheus/Jaeger/ClickHouse directly.

## 3. Evaluation metric

The agent writes `agent_output.json`:

```json
{
  "entities": [
    {"name": "otel-demo/ConfigMap/flagd-config", "contributing_factor": true,
     "reasoning": "..."}
  ],
  "propagation_chain": [
    {"from": "otel-demo/ConfigMap/flagd-config", "to": "otel-demo/Service/cart",
     "reasoning": "..."}
  ]
}
```

Ground truth (`ground_truth.yaml`) provides:

- `fault[]`: the injected fault(s), with entity, `category`, `fault_mechanism`.
- `groups[]`: the entities in play; the root cause carries `root_cause: true`. Non-root groups
  carry `filter` regexes that define an entity's aliases (e.g. a `cart` Service, Pod, and
  Deployment are one logical group).
- `propagations[]`: the causal DAG, `source -> target` with `condition`/`effect`.
- `recommended_actions[]`: repair solutions (used by the live repair task only).

The metrics (`ITBench-Evaluations/itbench_evaluations/prompts/`):

1. **Root-cause entity identification** (precision/recall/F1). Predicted
   `contributing_factor: true` entities vs GT `root_cause: true` entities, crediting any alias
   in the same group. This is the primary fault-localization signal.
2. **Propagation-chain accuracy** (F1, partial credit). Longest-common-subsequence of the
   agent's chain against the GT chain, after contracting each entity to its semantic group.
3. **Fault-localization component** (binary 1/0). Did the agent's chain include the first
   component to show a real failure symptom (keyword rule over GT propagation `effect`s)?
4. **Reasoning correctness** (LLM-only, excluded here; see below).
5. **Repair `% Resolved`** (live cluster only; out of scope here).

Scoring type: **partial credit via graph/set overlap** for diagnosis (floats in [0,1], matching
the leaderboard's `0.33 ± 0.08` style numbers), plus a binary localization flag. Not a single
pass/fail.

### Why we can score deterministically and skip the LLM judge

`itbench_evaluations` runs an LLM-as-a-Judge (`DESIGN.md`). Reading the prompts
(`entity_correctness.py`, `propagation_chain.py`, `main.py`), the judge's substantive work is
**normalizing predicted entity strings to ground-truth entities**, and the rule it is told to
follow is explicit: an entity matches if it equals a GT root-cause entity *or any alias in that
entity's group*. The ground truth ships those alias groups. So the match is a set-membership
test, not a judgment call. Metrics 1-3 are therefore reproducible with deterministic string
normalization + set/LCS math, which is what we implement. Only metric 4 (free-text reasoning
quality) genuinely needs an LLM, and we drop it. This honors the brief's "no LLM as judge
anywhere" while using ITBench's own metric definitions and ground truth.

The hosted NTAM backend that produces the public leaderboard is not in any repo
(`update_benchmark_helper.py` just POSTs to `ITBENCH_API`). Our deterministic scorer is a
faithful local re-implementation of the published metric definitions, not a call to that
service. This is stated as a limitation in RESULTS.

## 4. Baseline agent

The reference agent (`vendor/ITBench-Agent`) is "Zero": a thin wrapper around the OpenAI Codex
CLI that runs a ReAct loop with the `offline_incident_analysis` MCP tools and a long natural-
language SRE prompt (`zero/zero-config/prompts/sre_react_online_base.md`), then writes
`agent_output.json`. The older public leaderboard used a CrewAI multi-agent SRE agent with
GPT-4o / Llama-3.3-70B / Granite, scoring NTAM fault localization around 0.14-0.36. There is no
enforced procedure: the prompt *describes* the workflow (collect alerts, metrics, traces, k8s
state, then diagnose) and the model follows it freely. That free-following baseline is exactly
our Arm A.

## 5. Minimum scenarios for a meaningful A/B signal

The unit of signal is one scenario scored deterministically per arm. With per-scenario root-
cause F1 plus a binary "root cause hit", a directional A/B needs roughly **10-15 distinct
scenarios**; a paired sign test over ~15 scenarios can reach significance if the gate helps on
several. Because this study's thesis (from the existing tau2 work) is about **consistency**, the
stronger design is **pass^k**: run each scenario `k` times per arm and compare how often each arm
*consistently* localizes the root cause. The pilot uses **5 scenarios per arm** to prove the loop
end to end; the scale-up target is the full 35 scenarios at `k = 3-5`.

## 6. Cleanest FSM fit

The scenario class that best fits an enforced state machine is **faults with a multi-hop
propagation chain whose root cause is upstream of the loudest alert**, that is, Configuration
Setting and Resource Unavailable faults like the `flagd` `cartFailure` case
(`flagd-config -> cart -> frontend -> frontend-proxy`).

These are the cleanest fit because the correct procedure is inherently ordered: observe which
alerts fired, correlate them onto the topology, walk the propagation backwards to the source,
and only then name a root cause. The characteristic raw-prompt failure is **skipping**: the
model sees the frontend/proxy error alerts (the symptom) and names the most-alerting downstream
service as the root cause without tracing back through the chain. An FSM that refuses to enter
REPORT until an upstream-correlation step has run is precisely the lever that should convert
those near-misses into hits, and it should help consistency (pass^k) more than peak capability
(pass@1), matching the repo's existing hypothesis.

Latency (Chaos Mesh) faults are a good secondary fit; single-entity Resource Saturation faults
with no propagation are the weakest fit (one hop, little ordering to enforce) and are useful as
a control that the gate should *not* help much on.

## Hardware reality and the offline pivot

ITBench's documented local minimum is **8 CPU / 16 GB / 50 GB**, and the kind path runs inside
a Podman VM provisioned at `--cpus 8 -m 16384` (16 GB). The target Mac Mini is an Apple **M4
with 16 GB total RAM**; giving the VM 16 GB leaves nothing for the host, and the full stack
(OTel Demo + Istio + Chaos Mesh + Prometheus + Jaeger + ClickHouse + OpenSearch across ~8
namespaces) is at the documented ceiling even on a correctly sized machine. Many images are
amd64-first, adding emulation overhead on arm64. Conclusion: the **live SRE environment does not
fit this hardware**.

The workaround is ITBench's own **ITBench-Lite** snapshot dataset plus the
`offline_incident_analysis` tools. The snapshots are real captured observability data, the
ground truth is identical to the live scenarios, and the reference agent is *designed* to run
against them offline. This lets us run the diagnosis benchmark faithfully with no cluster.

**Scope consequence:** offline snapshots support the **diagnosis** task (fault localization +
propagation), which is the headline SRE metric. They do not support **repair** (`% Resolved`),
which requires mutating and re-observing a live cluster. The benchmark therefore scopes to
diagnosis. This is stated up front as a limitation, not discovered later.

This `RECEIVE -> OBSERVE -> CORRELATE -> HYPOTHESIZE -> VERIFY -> REPORT` diagnosis loop is the
FSM designed in `ITBENCH_FSM.md`.
