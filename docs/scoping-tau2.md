# tau2-bench scoping notes

Verified 2026-05-29 against `sierra-research/tau2-bench` source and arXiv
2506.07982. Facts below are from primary sources, not memory.

## Repo has drifted past the paper (pin a version)

The paper is tau-squared (3 domains: retail, airline, telecom). Current
`main` has moved to tau-cubed framing: 5 domains (adds `mock`,
`banking_knowledge` RAG), plus voice / LiveKit / Realtime-API work and
"75+ task fixes" to airline and retail.

Decision required: target the paper spec or current `main`. Recommendation:
pin to a tau-squared release tag (v0.1.3 or v0.2.0) for reproducibility and
because the paper's published pass^1 numbers are our comparison baseline.
Targeting a moving `main` makes the study un-reproducible and the baseline
ambiguous.

Install: `uv`, Python >=3.12,<3.14. Run shape:
`tau2 run --domain airline --agent-llm <m> --user-llm <m> --num-trials N --num-tasks M`.
All LLM calls route through `litellm`, so swapping in Claude as the agent
model is straightforward.

## The agent seam (the load-bearing finding)

Base classes in `src/tau2/agent/base_agent.py`. For text evals subclass the
half-duplex agent and implement two methods (signatures from `llm_agent.py`):

```python
def get_init_state(self, message_history) -> StateType
def generate_next_message(self, message, state) -> tuple[AssistantMessage, StateType]
```

`generate_next_message` is a single turn: receive the latest message
(`UserMessage` / `ToolMessage` / `MultiToolMessage`), return one
`AssistantMessage` that is either free text or carries tool calls.

The orchestrator runs the loop and executes tools, not the agent. From
`orchestrator.py`: when a message flows to the environment it runs
`tool_results = self._execute_tool_calls(...)` which calls
`self.environment.get_response(tool_call)` per call and feeds results back
as the next `ToolMessage`. The agent never executes tools.

Registration via factory in `registry.py`:

```python
def create_agent(tools, domain_policy, **kwargs)   # kwargs: llm, llm_args, task
registry.register_agent_factory(create_my_agent, "my_agent")  # name becomes a CLI arg
```

The factory receives the domain `tools` (schemas) and `domain_policy` text
at construction. Useful models to copy: `LLMAgent` (standard), `LLMSoloAgent`
(no-user, tool-calls only), `LLMGTAgent` (ground-truth replay).

No native MCP support anywhere in the repo, README, commits, or issues. We
build the bridge inside a custom agent class.

## Scoring constraint (shapes the experiment)

tau2 computes reward against the final DB state produced by its own domain
tools. The `AssistantMessage` we return must name tau2's real domain tools
with valid args. We cannot substitute external tools for the scored tools
without breaking evaluation. Our procedure layer constrains *which* tau2
tool is allowed next; it does not replace the tools.

## Tools

Per-domain `ToolKitBase` subclass (e.g. `AirlineTools`); each method
decorated `@is_tool(READ|WRITE|GENERIC)`. JSON schemas auto-generated from
type hints + docstrings, presented in OpenAI function-calling format. Tools
read/mutate the domain DB via `self.db`.

## Policies (the FSM-authoring cost)

One `policy.md` per domain at `data/tau2/domains/<name>/policy.md`. Airline
is ~250 lines / ~2,000 words: conditional, interdependent rules across
membership tier, cabin, trip status, insurance, 24-hour windows. Dense
multi-branch decision trees, very amenable to an FSM but with many guard
conditions to encode. Telecom is procedural troubleshooting and maps even
more naturally onto an FSM; the paper also ships an alternate workflow-based
telecom policy (Appendix D.2.2/D.2.3) that is a useful FSM seed. Note: that
workflow policy helped Default/No-User but hurt Oracle-Plan in their runs.

## Domains and task counts (paper, tau-squared)

- retail: 115 tasks (inherited from tau-bench)
- airline: 50 tasks (inherited from tau-bench)
- telecom: 114 tasks, dual-control (user simulator has its own 15w/15r tools)

## Metric: pass^k

`src/tau2/metrics/agent_metrics.py`:

```python
def pass_hat_k(num_trials, success_count, k):
    return math.comb(success_count, k) / math.comb(num_trials, k)
```

Fraction of k independent runs that succeed, computed per task then averaged
across tasks, for k = 1..max_k. Paper runs 5 trials per task, plots k=1..4.
Per-task success: reward function in [0,1]; success iff reward == 1.0.
Success checks: DB-state, status assertions, NL assertions, comms-info,
action matching (telecom uses assertion functions only). Paper pass^1 for
gpt-4.1: retail 74%, airline 56%, telecom 34%.

## User simulator

Separate LLM agent, gpt-4.1, temperature 0, function-calling. In telecom it
has its own device-DB tools (dual-control). Passed via `--user-llm`. Every
task consumes API calls for both the agent under test and the user simulator.

## Cost

From the paper: gpt-4.1 agent + gpt-4.1 user simulator average
$0.086 / $0.059 per task (agent/user). One trial across all domains is
about $40. Five trials across all domains is order ~$200 at gpt-4.1 prices,
plus our agent model's cost. No per-task call count or wall-clock stated.

## Recent changes

v0.1.2 (Jul 2025: `TAU2_DATA_DIR`, `tau2 check-data`), v0.1.3 (Aug 2025:
LLM arg fixes, removed default NL-assertion checks), v0.2.0 (Oct 2025: web
leaderboard), v0.2.1 (Nov 2025: Gymnasium RL, `tau2 play`, optional protocol
enforcement). Apr-May 2026: voice work, `banking_knowledge`, a hallucinated
tool-call handling fix (Apr 29), task fixes (May 19). No MCP mentions.

## Not verified

- Literal abstract `def` lines in the generic parent (`HalfDuplexParticipant`).
- `banking_knowledge` task count.
- Whether `--num-trials` defaults to 5 on current `main`.
- Per-task LLM-call count and wall-clock runtime.
- Whether airline/retail counts changed after the "75+ task fixes".

## Key files for the build

- `src/tau2/agent/base_agent.py`, `src/tau2/agent/llm_agent.py`
- `src/tau2/orchestrator/orchestrator.py` (tool-execution seam)
- `src/tau2/registry.py` (registration)
- `src/tau2/metrics/agent_metrics.py` (pass^k)
- `data/tau2/domains/<name>/policy.md` (FSM source material)

Sources: [repo](https://github.com/sierra-research/tau2-bench),
[agent guide](https://github.com/sierra-research/tau2-bench/blob/main/src/tau2/agent/README.md),
[arXiv 2506.07982](https://arxiv.org/abs/2506.07982).
