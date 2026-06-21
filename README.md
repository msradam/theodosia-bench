# theodosia-bench

Empirical benchmarks testing whether enforcing an agent's **procedure** with a state
machine makes it more reliable, without restricting its tools.

The agent still chooses freely within what the procedure allows. The procedure is
encoded as a [Burr](https://burr.dagworks.io/) finite-state machine and mounted as an
MCP server by [Theodosia](https://github.com/msradam/theodosia): each transition gates
which action is reachable next. One manipulated variable, the gate. Same model, same
tools, same prompt.

## Headline result

ITBench SRE incident diagnosis, `claude-haiku-4-5` on both arms, all 35 ITBench-Lite SRE
scenarios x 3 trials, scored by ITBench's **own** `itbench_evaluations` LLM judge
(`claude-sonnet-4-6`), run unmodified.

| metric (ITBench judge, n=35) | Tier 1: raw | Tier 2: gated FSM | delta |
|---|---|---|---|
| root-cause entity F1 | 0.408 | **0.561** | **+0.152** |
| propagation chain | 0.558 | **0.591** | +0.032 |
| root-cause reasoning | 0.464 | **0.559** | +0.095 |
| fault localization | 0.829 | **0.848** | +0.019 |

Mounting the procedure as a gated state machine improves every metric ITBench scores. The
root-cause entity gain is significant under a paired test (Wilcoxon p=0.0097, paired t
p=0.0038, n=35) and robust (it survives dropping the largest scenario; bootstrap 95% CI on
the delta is [+0.06, +0.25]). The robust driver is precision: the gate suppresses
control-plane noise in the conclusion, marking `kube-system` entities as a cause in 31% of
runs versus 48% for the raw agent. (The recall side adds to the win under ITBench's semantic
judge but ties under strict name matching, so it is not claimed on its own.)

This result survived seven measurement confounds that each flipped the sign until the
comparison was made fair (custom scorer, missing data, untyped tool surface, observation
truncation, phase-order gating, paraphrased prompt, reasoning extraction). The full report,
with the FSM diagram, the fairness analysis, the validity controls, and reproduction, is in
[RESULTS.md](RESULTS.md).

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
# Tier 1 (raw) + Tier 2 (gated FSM), both Haiku, over the scenario set
python -m itbench.run_pilot --scenarios 2,5,12,17,21 --trials 3 \
  --backend claude --machinery faithful        # -> results/pilot.json
# Tier 3 (state machine as harness): same gate, plus accumulated case file
python -m itbench.run_pilot --scenarios 2,5,12,17,21 --trials 3 --arms B \
  --backend claude --machinery stateful
```

Score the recorded diagnoses with ITBench's own evaluator:

```bash
JUDGE_BASE_URL=https://api.anthropic.com/v1/ JUDGE_MODEL=claude-sonnet-4-6 \
JUDGE_API_KEY=$ANTHROPIC_API_KEY \
  python -m itbench.judge_score --runs results/pilot.json --out results/judge_pilot
```

Each run records the full decision trace: every step, every refusal with the valid action
set, every recorded hypothesis, the diagnosis, and token usage. A local MLX backend
(`--backend mlx`) also exists for weak-model probes.

## Findings

- **The bare gate improves diagnosis quality.** On all 35 scenarios, scored by ITBench's
  own judge, the gated agent beats the raw agent on every metric (root-cause entity F1
  0.561 vs 0.408, paired p<0.01), holding model, prompt, tools, and data fixed.
- **The robust driver is precision, not localization.** Both arms name the same number of
  contributing factors, but the gate suppresses control-plane noise: it marks `kube-system`
  entities as a cause in 31% of runs versus 48% for the raw agent. The recall side adds to
  the win under ITBench's semantic judge but ties under strict name matching.
- **The result is conservative.** The single-`step` interface is harder for the model than
  native tool calls, so the measured gain is a lower bound on the enforcement effect.
- **Using the state, not just the gate, is implemented but not yet shown to help.** Tier 3
  (the machine maintains an accumulated case file and surfaces it) runs cleanly, but a
  judge-free check does not yet show it beating the bare gate. The judged comparison is an
  open next step.
- **Most of the work was making the comparison fair.** Seven measurement confounds each
  flipped the sign before being controlled; the methodology and the controls are in
  [RESULTS.md](RESULTS.md).

## Layout

```
itbench/    ITBench SRE harness: FSM, both arms, runner, ITBench-judge aggregator
fsm/        per-domain policy-as-FSM Burr graphs (tau2)
harness/    tau2 agent adapter routing tool selection through Theodosia
results/    run outputs (full35_faithful.json is the canonical Tier 1/Tier 2 run)
docs/       writeup, repro steps, scoping and design notes
RESULTS.md  ITBench A/B numbers and limitations
ITBENCH_FSM.md / ITBENCH_INTROSPECTION.md / SETUP.md
```

## Honest scope

Preliminary. One agent model (`claude-haiku-4-5`), one judge (`claude-sonnet-4-6`), 35
scenarios (the full ITBench-Lite SRE set), 3 trials. The entity result is paired-significant;
the smaller deltas are directional. Diagnosis only, offline snapshots. Cross-model and
cross-judge replication are the next steps. See [RESULTS.md](RESULTS.md) for the full
limitations and the validity controls.

## Related

- Theodosia: https://github.com/msradam/theodosia
- ITBench (IBM Research): https://github.com/itbench-hub/ITBench
- tau2-bench (Sierra Research): https://github.com/sierra-research/tau2-bench
- Burr (DAGWorks): https://burr.dagworks.io/

## License

No license is set yet. Add one before publishing.
