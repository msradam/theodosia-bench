# theodosia-bench

Empirical benchmarks testing whether enforcing an agent's **procedure** with a state
machine makes it more reliable, without restricting its tools.

The agent still chooses freely within what the procedure allows. The procedure is
encoded as a [Burr](https://burr.dagworks.io/) finite-state machine and mounted as an
MCP server by [Theodosia](https://github.com/msradam/theodosia): each transition gates
which action is reachable next. One manipulated variable, the gate. Same model, same
tools, same prompt.

## Headline result

ITBench SRE incident diagnosis, `claude-haiku-4-5`, 5 scenarios x 3 trials per arm.
`pass^k` is the fraction of scenarios solved on all three trials (consistency).

| | root-cause pass@1 | pass^k | propagation F1 | invalid transitions |
|---|---|---|---|---|
| A: raw prompted agent | 0.80 | 0.60 | 0.13 | n/a |
| **B: same agent, procedure gated** | **0.93** | **0.80** | **0.31** | **0** |

The gated agent wins on every metric, with a 100% completion rate and zero out-of-order
calls. Full numbers and caveats in [RESULTS.md](RESULTS.md); the narrative writeup with
examples is in [docs/writeup.md](docs/writeup.md).

## What is here

Two benchmark suites, same question, different domains:

- **ITBench SRE** (`itbench/`): root-cause diagnosis on injected-fault incidents
  (OpenTelemetry Demo on Kubernetes), scored by a deterministic re-implementation of
  ITBench's metrics. No LLM judge. This is the active suite.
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
action set, every recorded hypothesis, the diagnosis, the deterministic score, and token
usage.

## Findings so far

- **Procedure enforcement raises consistency and chain quality** more than peak accuracy,
  on a mid-tier model, with the gate surfaced through Theodosia's real server prompt.
- **The benefit tracks model capability.** A 7B drives the machine but never concludes;
  a mid model gains the most; a model that already self-structures gains less. The gate
  enforces ordering, not the judgment to stop.
- **Surface the phases in the MCP server prompt, not a paraphrase.** The hand-written
  version left the gain on the table; the server's own `instructions` (which state when
  the terminal action becomes reachable) unlocked it.
- **The audit trail holds at every tier.** A gated run is a typed, machine-checkable
  transition log, and a skipped required step is impossible by construction. This is true
  even where the accuracy gain is zero, so it does not depend on the model being good.

## Layout

```
itbench/    ITBench SRE harness: FSM, both arms, deterministic scorer, runner
fsm/        per-domain policy-as-FSM Burr graphs (tau2)
harness/    tau2 agent adapter routing tool selection through Theodosia
results/    run outputs (pilot.json is the canonical ITBench A/B)
docs/       writeup, repro steps, scoping and design notes
RESULTS.md  ITBench A/B numbers and limitations
ITBENCH_FSM.md / ITBENCH_INTROSPECTION.md / SETUP.md
```

## Honest scope

Preliminary. Five scenarios, three trials: the gaps are directional, not
significance-tested. Diagnosis only, offline snapshots, deterministic scorer (not
ITBench's hosted judge). See [RESULTS.md](RESULTS.md) for the full limitations.

## Related

- Theodosia: https://github.com/msradam/theodosia
- ITBench (IBM Research): https://github.com/itbench-hub/ITBench
- tau2-bench (Sierra Research): https://github.com/sierra-research/tau2-bench
- Burr (DAGWorks): https://burr.dagworks.io/

## License

No license is set yet. Add one before publishing.
