# Does enforcing a procedure with a state machine make an LLM agent more reliable?

Preliminary benchmark on SRE incident diagnosis. Take a fixed agent, mount its procedure as
a gated finite-state machine, change nothing else: does it diagnose incidents more reliably?
Here, yes, on the benchmark's own judge, with significance on the primary metric.

## Headline

ITBench SRE incident diagnosis, `claude-haiku-4-5` on both arms, 35 scenarios (the full
ITBench-Lite SRE set), 3 trials per arm, scored by ITBench's own `itbench_evaluations`
LLM judge (`claude-sonnet-4-6`), run through its unmodified CLI.

| metric (ITBench judge, n=35) | Tier 1: raw | Tier 2: gated FSM | delta |
|---|---|---|---|
| root-cause entity F1 | 0.408 | **0.561** | **+0.152** |
| propagation chain | 0.558 | **0.591** | +0.032 |
| root-cause reasoning | 0.464 | **0.559** | +0.095 |
| fault localization | 0.829 | **0.848** | +0.019 |
| entity pass^k (3/3 trials correct) | 4/35 | **7/35** | +3 |

The gated agent wins on every metric. The root-cause entity gain is significant under a
paired test (Wilcoxon p=0.0097, paired t p=0.0038; the gated arm is better on 15 scenarios,
worse on 8, tied on 12). Both arms completed all 105 runs; the gated arm refused 5 invalid
transitions and recovered from each.

The win splits into both precision (0.369 to 0.525, p=0.014) and recall (0.514 to 0.648,
p=0.006). The precision half is the robust, format-independent driver: the gated agent
marks control-plane noise (`kube-system`, `cluster-wide`) as a contributing factor in 31%
of runs versus 48% for the raw agent. The recall half is partly a naming effect: the judge
credits the gated agent's loosely-formatted entity names, and a strict deterministic matcher
that requires the full `namespace/Kind/name` ties the two arms on root-cause hit. So the
robust claim is improved precision through noise suppression; the recall edge holds under the
benchmark's own semantic scoring but not under strict string matching.

## The three tiers

Three tiers isolate what the state machine contributes.

- **Tier 1: Raw.** The agent gets the tools directly and the procedure as prose. It
  calls tools in any order and decides when to stop. This is the baseline.
- **Tier 2: Raw encoded as a gated FSM.** The same procedure, compiled into a finite-state
  machine and mounted as an MCP server by [Theodosia](https://github.com/msradam/theodosia).
  The agent acts through a single `step` tool; at each point only some actions are
  reachable, and an out-of-order call is refused with the set of valid actions. This is the
  bare minimum gate: enforce the procedure, change nothing else.
- **Tier 3: State machine as an agent harness.** Identical to Tier 2 except the machine
  also maintains state: it accumulates the hypotheses recorded and the evidence gathered
  into a case file and surfaces that back to the agent, so the diagnosis is assembled from
  accumulated structured state rather than reconstructed from the context window.

The headline above is Tier 1 versus Tier 2: the bare gate. Tier 3 is reported separately
below as a preliminary architectural result.

## Architecture

All three tiers drive the identical tool implementations (`ScenarioTools`) over the same
offline snapshot. The only thing that changes across tiers is the access pattern.

```mermaid
flowchart TB
    GT["ScenarioTools<br/>11 tool implementations<br/>over one offline ITBench-Lite snapshot"]
    subgraph TIER1["Tier 1: Raw"]
      direction LR
      A1["Haiku agent"] -->|"native calls, any order"| N1["11 MCP tools"]
    end
    subgraph TIER2["Tier 2: Gated FSM (bare gate)"]
      direction LR
      A2["Haiku agent"] -->|"step(action, inputs)"| S2["single step tool"]
      S2 --> B2["Burr FSM · reachability gate"]
    end
    subgraph TIER3["Tier 3: State machine as harness"]
      direction LR
      A3["Haiku agent"] -->|"step(action, inputs)"| S3["single step tool"]
      S3 --> B3["Burr FSM · gate + accumulated case file"]
    end
    N1 --> GT
    B2 -->|call_upstream| GT
    B3 -->|call_upstream| GT
```

Because the upstream tools are byte-identical, Tier 1 versus Tier 2 holds the model, the
prompt, the tools, and the data fixed. The single manipulated variable is whether the
procedure is enforced by the state machine. The `step` interface is the enforcement
mechanism, not a separate confound: Theodosia gates precisely by routing every call
through `step` where only reachable actions succeed. If anything, the single-`step` surface
is harder for the model than native tool calls, so the measured gain is a conservative
lower bound.

## The procedure as a state machine

The FSM is a faithful encoding of ITBench's own shipped SRE agent prompt
(`sre_react_shell_investigation.md`). Faithfulness here means the reachable set at each
point matches what genuinely makes sense to do given the verbatim phases, not the
typographic order of the paragraphs. Gates encode real preconditions; everything else
stays reachable. The gates are generated directly from the code (`itbench/fsm_sre.py`):

```mermaid
flowchart TD
    start(["start"])
    subgraph OBS["Phase 1-2 · Observe the system (always reachable)"]
      direction LR
      o1["alert_summary"]
      o2["alert_analysis"]
      o3["build_topology"]
      o4["topology_analysis"]
      o5["k8s_spec_change_analysis"]
      o6["event_analysis"]
    end
    start --> OBS
    OBS -->|"gate: context OR symptoms"| HYP["Phase 3 · record_hypothesis"]
    HYP -->|"gate: hypothesized"| EV
    subgraph EV["Phase 4 · Drill a specific entity"]
      direction LR
      e1["get_metric_anomalies"]
      e2["get_trace_error_tree"]
      e3["get_k8_spec"]
      e4["get_context_contract"]
    end
    EV -->|"refute and revise (loop)"| HYP
    EV -->|"gate: hypothesized AND evidence"| SUB["Phase 6 · submit_diagnosis"]
    SUB --> done(["done"])
```

The key design choice: observing the system (alerts, topology, events, and what recently
changed) is always reachable, because the verbatim prompt's Debugging Principle 6 ("verify
a chaos experiment was running AND time-aligned") makes checking what changed a
cross-cutting move, not a late evidence step. Drilling a specific entity is Phase-4
hypothesis validation, so it follows a hypothesis. Concluding requires both a hypothesis
and gathered evidence. This is the one gate that encodes a genuine precondition: do not
conclude without investigating.

## Why the gated agent wins, and why the grading is fair

The robust driver is precision, not verbosity. From the judge's own per-entity match labels:

| from the judge's match data (per trial) | Tier 1: raw | Tier 2: gated |
|---|---|---|
| contributing entities listed | 1.78 | 1.75 |
| correctly matched ground truth (true positive) | 0.52 | **0.68** |
| wrong (false positive) | 1.26 | **1.08** |
| precision | 0.369 | **0.525** |

Both arms list the same number of contributing factors, so the difference is not
over-listing in the count. It is composition: the raw agent's contributing factors are
noisier. The clearest, format-independent measure is control-plane noise: the raw agent
marks a `kube-system` or `cluster-wide` entity as a contributing factor in 48% of runs (95
entities total), the gated agent in 31% (60). Forcing a hypothesis and evidence before
concluding stops the agent from blaming things it never investigated.

The recall side (the gated agent matching more ground-truth root causes) is real under the
judge but partly a naming effect: the judge applies ITBench's published rubric with
alias-aware, kind-relaxed semantic matching (it accepts, for example, a `Schedule` resource
for a ground-truth `StressChaos`), and it forgives the gated agent's loosely-formatted
names. A strict deterministic matcher that requires the full `namespace/Kind/name` ties the
two arms on root-cause hit (43% vs 42%). So the robust, format-independent part of the win
is precision through noise suppression; the recall edge holds under semantic scoring, which
is ITBench's own scoring, but not under strict string matching. The headline entity number
does not use the reasoning field and was computed before any name-key normalization.

## Validity controls

On this task, naive benchmarking produces a result that flips sign with the measurement
choices. Seven confounds, each found and controlled before the result above could be
trusted, are documented in the git history with the before and after.

1. **Custom scorer.** A local deterministic scorer that enforced the entity `kind` label
   manufactured the opposite result. Retired in favor of ITBench's own LLM judge.
2. **Missing data.** Only 5 of 35 scenario snapshots were present; the rest had ground
   truth but no metrics or logs, so the raw agent honestly refused while the gated agent
   hallucinated. All 35 snapshots downloaded.
3. **Untyped tool surface.** The single `step` tool exposed an untyped `inputs` object, so
   the gated agent guessed arguments (32% correct). Per-action input schemas surfaced with
   `valid_next_actions` (now native in Theodosia 0.5.0); argument-correctness rose to 99%.
4. **Observation truncation.** The FSM truncated tool output to 4000 chars while the raw
   agent saw 6000; the injected-fault evidence on chaos scenarios lived in the lost band.
   Matched to 6000.
5. **Phase-order gating.** Gating evidence tools behind a hypothesis forced symptom-first
   conclusions. Re-gated on real preconditions (the FSM above).
6. **Paraphrased prompt.** The procedure text was a paraphrase with an added hint. Replaced
   with ITBench's prompt verbatim, machinery-adapted only where the harness uses MCP tools
   instead of shell.
7. **Reasoning extraction.** The gated agent keyed per-entity explanations under synonyms
   (`rationale`, `reason`, `evidence`); the extractor read only `reasoning` and fed the
   judge blanks for 73% of entities. Synonyms folded in (coverage 27% to 99%); the
   reasoning metric flipped from a 0.098 deficit to a 0.095 lead.

The pattern is the lesson: every apparent gate effect, in either direction, traced to a
measurement or implementation flaw until the comparison was made fair. The reported result
is what survives that scrutiny.

## Tier 3: state machine as a harness (implemented, not yet demonstrated)

The bare gate (Tier 2) enforces the procedure but leaves the agent to assemble its final
diagnosis from a step-cluttered context window. Tier 3 has the machine accumulate the
investigation (hypotheses with rationale, evidence gathered) into a case file and surface it
after every step, so the diagnosis is built from accumulated structure.

Tier 3 is implemented and runs cleanly (35 scenarios, 105/105, 2 refusals). A judge-free
check does not yet show it improving on the bare gate: the two are nearly identical on
diagnosis completeness (9.5 vs 9.4 entities per diagnosis, 1.72 vs 1.69 contributing
factors), and the root-cause-hit proxy is slightly lower for Tier 3 (42% vs 52%). Whether
surfacing accumulated state helps on the judge-scored metrics, reasoning in particular, is an
open question that needs the full judged comparison. Tier 3 is reported as an implemented
architectural direction, not a measured improvement.

## Reproduction

Environment and data (pinned commits and exact download commands in
[docs/itbench-repro.md](docs/itbench-repro.md)):

```bash
uv venv --python 3.12 .venv-itbench && source .venv-itbench/bin/activate
uv pip install theodosia claude-agent-sdk anthropic "pandas>=2" numpy scipy \
  drain3 "mcp>=1.0" opentelemetry-proto pyyaml burr fastmcp huggingface_hub
# ITBench-Lite SRE snapshots (all 35 scenarios) from ibm-research/ITBench-Lite on HF
```

Generate the agent diagnoses for both tiers:

```bash
# the 35 scenario ids present in the snapshot set
SC=$(ls -d .itbench-data/ITBench-Lite/snapshots/sre/v0.2-*/Scenario-* \
     | sed 's:.*/Scenario-::' | sort -n | paste -sd, -)
python -m itbench.run_pilot --scenarios "$SC" --trials 3 --backend claude \
  --machinery faithful --out results/full35_faithful.json   # Tier 1 (A) + Tier 2 (B)
python -m itbench.run_pilot --scenarios "$SC" --trials 3 --arms B --backend claude \
  --machinery stateful --out results/full35_stateful.json   # Tier 3
```

Score with ITBench's own evaluator (unmodified CLI; the driver only invokes it and reads
its output, falling back to per-scenario when ITBench's aggregator hits its known
np.mean-over-strings bug):

```bash
JUDGE_BASE_URL=https://api.anthropic.com/v1/ JUDGE_MODEL=claude-sonnet-4-6 \
JUDGE_API_KEY=$ANTHROPIC_API_KEY \
  python -m itbench.judge_score --runs results/full35_faithful.json \
    --out results/judge_full35_faithful
```

Per-run agent detail (every step, every refusal, every recorded hypothesis, the diagnosis,
token usage) is in the run JSON. The judge's per-trial scores are in the judge output
directory. The deterministic proxy is `itbench/rc_hit.py`.

## Scope

- **One agent model.** Both arms are `claude-haiku-4-5`, a mid-tier deployable model.
- **One judge.** The primary judge is `claude-sonnet-4-6`. A strict deterministic check
  corroborates the precision side but ties on recall, so cross-judge replication matters.
- **n=35, k=3.** The full ITBench-Lite SRE scenario set. The entity result is
  paired-significant; the smaller deltas (propagation, fault localization) are directional.
- **Diagnosis only, offline.** Scored on root-cause diagnosis over offline snapshots, not
  end-to-end repair on a live cluster.

## Next steps

Each of these is a planned experiment with the harness already in place, and together they
turn this preliminary result into a properly powered study.

- **Score Tier 3 at scale.** Run the stateful harness across all 35 scenarios under
  ITBench's judge and test whether using the state measurably beats the bare gate.
- **Cross-judge replication.** Re-score with a second judge, ideally cross-vendor (ITBench's
  intended `gemini-2.5-pro`, or an open model), to confirm the ranking is not judge-specific.
  `judge_score` already accepts any `JUDGE_MODEL`.
- **Cross-model replication.** Repeat Tier 1 vs Tier 2 on a second agent model and scale to
  confirm the effect is not specific to one model.
- **End-to-end repair.** Extend from diagnosis to the full ITBench repair task on a live
  cluster.

## What can be claimed

On a mid-tier model, holding model, prompt, tools, and data fixed, mounting ITBench's own
SRE procedure as a Theodosia-gated state machine significantly improves root-cause entity F1
over the raw prompted agent (0.561 vs 0.408, paired p<0.01) and improves every other metric
ITBench scores, with a 100% completion rate and a machine-checkable decision trace. The
robust, format-independent driver is precision: the gate suppresses control-plane noise in
the conclusion (it blames `kube-system` in 31% of runs versus 48%). The recall side adds to
the F1 win under ITBench's semantic scoring but ties under strict name matching, so it is not
claimed independently. The result is conservative (the gated interface is the harder one) and
fair (the benchmark's own judge, the same rubric to both arms). It is preliminary in scope
(one model, one judge, 35 scenarios) and is presented as a basis for a properly powered
study.
