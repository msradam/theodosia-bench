# theodosia-bench

Empirical benchmarks testing whether enforcing an agent's **procedure** with a state
machine makes it more reliable, without restricting its tools.

The agent still chooses freely within what the procedure allows. The procedure is
encoded as a [Burr](https://burr.dagworks.io/) finite-state machine and mounted as an
MCP server by [Theodosia](https://github.com/msradam/theodosia): each transition gates
which action is reachable next. One manipulated variable, the gate. Same model, same
tools, same prompt.

## Headline result

ITBench SRE incident diagnosis, `claude-haiku-4-5`, 5 scenarios x 3 trials per arm,
scored by ITBench's **own** LLM judge (`itbench_evaluations`, unmodified). `pass^k` is the
fraction of scenarios solved on all three trials (consistency).

| | root-cause pass@1 | pass^k | entity F1 | propagation | reasoning |
|---|---|---|---|---|---|
| **A: raw prompted agent** | **0.93** | **0.80** | **0.978** | **0.776** | **0.867** |
| B: same agent, procedure gated | 0.80 | 0.60 | 0.889 | 0.697 | 0.633 |

On this set, enforcing the procedure did not improve diagnosis quality; the raw agent is
slightly ahead. An earlier version of this README claimed the opposite (gated wins every
metric); that was an artifact of a custom scorer that enforced entity `kind` labels, and
it is retracted. What holds independent of the score is the audit trail: a gated run is a
typed, machine-checkable transition log, and a skipped required step is impossible by
construction. Full numbers, the retraction, and the per-trial judge output are in
[RESULTS.md](RESULTS.md); the narrative writeup is in [docs/writeup.md](docs/writeup.md).

## What is here

Two benchmark suites, same question, different domains:

- **ITBench SRE** (`itbench/`): root-cause diagnosis on injected-fault incidents
  (OpenTelemetry Demo on Kubernetes), scored by ITBench's own `itbench_evaluations` judge.
  This is the active suite.
- **tau2 procedures** (`harness/`, `fsm/`): the retail and telecom customer-service
  policies from [tau2-bench](https://github.com/sierra-research/tau2-bench) as enforced
  FSMs. The retail study found a real pass^1 uplift from enforcement
  (`results/stage2_retail_uplift.md`).

## Install (ITBench suite)

```bash
uv venv --python 3.12 .venv-itbench
source .venv-itbench/bin/activate
uv pip install theodosia claude-agent-sdk anthropic "pandas>=2" numpy scipy \
  drain3 "mcp>=1.0" opentelemetry-proto pyyaml burr fastmcp huggingface_hub
```

Then fetch the ITBench tools and snapshots (pinned commits and the exact download
commands are in [docs/itbench-repro.md](docs/itbench-repro.md)).

## Quickstart

```bash
source .venv-itbench/bin/activate
python -m itbench.run_pilot --scenarios 2,5,12,17,21 --trials 3 \
  --backend claude --machinery faithful
# -> results/pilot.json
```

The same runner drives other backends:

```bash
# local model on Apple Silicon (in-process mlx_lm, per-trial seeded)
python -m itbench.run_pilot --backend mlx --model mlx-community/Qwen2.5-7B-Instruct-4bit

# Gemini via the Gemini CLI on account quota (no API key)
python -m itbench.run_pilot --backend gemini --model gemini-2.5-flash
```

Each run records the full decision trace: every step, every refusal with the valid
action set, every recorded hypothesis, the diagnosis, and token usage. Scoring is a
separate step that runs ITBench's own evaluator over the recorded diagnoses.

## Findings so far

- **On this pilot, procedure enforcement did not improve diagnosis quality.** Under
  ITBench's own judge the gated agent is slightly behind the raw agent on every metric.
  The regression traces to two judgment failures the gate cannot fix: over-listing
  contributing factors (precision cost) and blaming control-plane noise instead of the
  injected fault (attention cost). The gate enforces ordering, not judgment.
- **A custom scorer manufactured the opposite result.** Enforcing entity `kind` labels in
  a local re-implementation flipped the sign. Only the benchmark's authoritative scorer is
  trustworthy. This is the central methodological lesson of the pilot.
- **The audit trail holds regardless of the score.** A gated run is a typed,
  machine-checkable transition log, and a skipped required step is impossible by
  construction. This does not depend on the gated arm scoring higher, and here it does not.
- **The gate teaches traversal, not termination.** A 7B drives the machine cleanly but
  never concludes; the gate enforces ordering, it cannot supply the judgment to stop.

## Layout

```
itbench/    ITBench SRE harness: FSM, both arms, runner, ITBench-judge aggregator
fsm/        per-domain policy-as-FSM Burr graphs (tau2)
harness/    tau2 agent adapter routing tool selection through Theodosia
results/    run outputs (pilot.json is the canonical ITBench A/B)
docs/       writeup, repro steps, scoping and design notes
RESULTS.md  ITBench A/B numbers and limitations
ITBENCH_FSM.md / ITBENCH_INTROSPECTION.md / SETUP.md
```

## Honest scope

Preliminary. Five scenarios, three trials: the gaps are directional, not
significance-tested, and on this set they favor the raw agent. Diagnosis only, offline
snapshots, scored by ITBench's own LLM judge. The next step is the full 35 scenarios at
higher k. See [RESULTS.md](RESULTS.md) for the full limitations and the scoring retraction.

## Related

- Theodosia: https://github.com/msradam/theodosia
- ITBench (IBM Research): https://github.com/itbench-hub/ITBench
- tau2-bench (Sierra Research): https://github.com/sierra-research/tau2-bench
- Burr (DAGWorks): https://burr.dagworks.io/

## License

No license is set yet. Add one before publishing.
