# Smoke plan

The goal is a clean preliminary signal before any large run: confirm the
plumbing, then check whether the tau2 baseline fails in the way the FSM-gating
hypothesis predicts. Cheapest-first. No FSM is built until Stage 1 says go.

## Setup (done, free)

- tau2-bench pinned as a submodule at **v0.2.0** (tau-squared), in
  `vendor/tau2-bench`. v0.2.0 matches the arXiv spec and the published telecom
  numbers, and predates the tau-cubed (v1.0.0) voice code, which is irrelevant
  here and imports `audioop` (removed from Python 3.13).
- Python 3.13 venv (`.venv`), tau2 installed editable.
- Domain: `telecom`, task set `telecom_small` (20 tasks). `telecom-workflow`
  exists as a separate domain (step-by-step policy), a ready FSM seed for later.

Keys are managed with `envchain` (macOS Keychain), namespace `ai`; no `.env`
on disk. Prefix runs with `envchain ai`. The agent model and task counts are
not secrets, so set them as ordinary env vars in front of `envchain`:

```bash
AGENT_LLM=... NUM_TASKS=n NUM_TRIALS=k envchain ai ./scripts/smoke_baseline.sh
```

The user simulator defaults to `gpt-4.1`, so `OPENAI_API_KEY` must be in the
`ai` namespace (`envchain --set ai OPENAI_API_KEY`). If you would rather not
use OpenAI, set `USER_LLM` to a model on a provider you have a key for (e.g.
a Together model), with the caveat that it deviates from tau2's standard
gpt-4.1 user simulator and weakens comparability to the published numbers.

## Stage 0: plumbing (~$1)

Run a handful of baseline tasks, one trial, confirm it completes and saves
results.

```bash
AGENT_LLM=together_ai/moonshotai/Kimi-K2.6 NUM_TASKS=3 NUM_TRIALS=1 \
  envchain ai ./scripts/smoke_baseline.sh
```

## Stage 1: failure-mode analysis (~$5-15, the go/no-go, still no FSM)

Run more tasks with enough trials to see pass^k, then read the classified
failures.

```bash
AGENT_LLM=together_ai/moonshotai/Kimi-K2.6 NUM_TASKS=20 NUM_TRIALS=4 \
  envchain ai ./scripts/smoke_baseline.sh
```

`scripts/smoke_baseline.sh` runs stock `tau2 run` (agent `llm_agent`, no
Theodosia) and then `harness/analyze_baseline.py`, which reports:

- **pass^k decay** (`pass^1 - pass^k`): the headline metric. If it does not
  decay, the consistency story needs the weak-model arm or a harder domain.
- **termination reasons**: `MAX_STEPS` / `TOO_MANY_ERRORS` are the trail-off
  failures the FSM gate addresses.
- **failure shape**: `fail_procedure` (out of steps, errored, or never
  delivered a user-facing answer) vs `fail_content` (answered, but wrong),
  with the procedure-shaped share of failures and example task IDs.

### Go/no-go

- **High procedure-shaped share** => failures are the kind an FSM gate catches
  (matches the Phoebe signal: agent trails off without concluding). Build the
  FSM (Stage 2).
- **Low procedure-shaped share** => failures are content/reasoning. An FSM will
  not help; pick a different domain or rethink the mechanism before spending
  more.

The classification is a heuristic; confirm by reading the example transcripts
it prints.

### Model choice

Use a **mid-tier** agent model for Stage 1, not the strongest frontier model.
Frontier models may already follow the procedure well enough that there are too
few failures to analyze. The signal lives where the model is weak enough to
skip steps under pressure (this is also the eventual weak-model study arm).

## Stage 2: the A/B pilot (only if Stage 1 says go)

Build a minimal Burr FSM for one telecom intent (e.g. overdue bill payment:
check overdue -> send request -> confirm -> pay -> verify PAID), wrap the tau2
agent so out-of-procedure tool calls are refused, and run condition A vs B on
just the tasks for that intent. That A/B contrast on a few tasks is the
preliminary result for the funding conversation.
