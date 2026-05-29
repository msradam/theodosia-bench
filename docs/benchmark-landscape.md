# Agent benchmark landscape and model matrix

Researched 2026-05-29. Grounds the benchmark choice and the model selection
for the study.

## Why tau2 is the right anchor (stronger than first thought)

The **Artificial Analysis Agentic Index**, the most-watched composite
agentic ranking, is built from exactly two benchmarks:

1. **GDPval-AA** (real-world tasks across 44 occupations, shell + browse)
2. **tau2-Bench Telecom** (the conversational policy-adherence domain)

So tau2 telecom is half of AA's headline agentic metric. Studying it puts
our intervention on the same surface AA uses to rank frontier models. The
current Agentic Index leader is Claude Opus 4.8 (Adaptive Reasoning, Max
Effort) at 78.

### Benchmark gameability (must-cite, and it favors us)

A 2026 Berkeley RDI study showed eight major agent benchmarks could be
driven to near-perfect scores without solving any task: SWE-bench Verified,
Terminal-Bench, WebArena, OSWorld, GAIA, FieldWorkArena, and others. Failure
modes: leaked reference answers, unsanitized `eval()`, prompt-injectable LLM
judges, scoring that skips correctness. tau2 was not in that set; its scoring
is DB-state checks plus assertion functions on final world state, which is
harder to game. This both justifies our anchor and warns us to keep our own
A/B harness from introducing a gameable seam.

## The rest of the landscape (for related work)

| Benchmark | What it measures | Fit for our thesis |
|---|---|---|
| tau2-Bench | tool + user + policy adherence, pass^k | anchor (procedure adherence is the thesis) |
| GAIA | general assistant tasks | capability, no enforceable procedure |
| SWE-bench Verified | real GitHub bug fixes | capability; gameable per Berkeley |
| OSWorld | desktop computer-use | capability; SOTA high-30s |
| WebArena | multi-step browser tasks | capability; gameable per Berkeley |
| Terminal-Bench (Hard) | terminal tasks | capability; AA runs a Hard variant |
| AgentBench (THUDM) | 8 envs, breadth | capability, dated (ICLR'24), saturating |
| METR HCAST / Time Horizons | longest task at 50% success | orthogonal (horizon, not procedure) |
| ITBench-AA | enterprise IT / SRE | see below; strong follow-up |

## ITBench-AA (the SRE follow-up)

Built by IBM Software Innovation Lab + Artificial Analysis. K8s incident
response: 59 SRE tasks (40 public + 19 held-out), diagnose live systems,
submit root-cause entities. Metric: Average Precision at Full Recall, 100-turn
cap, 3 repeats. All frontier models score below 50% (Claude Opus 4.7 47%,
GPT-5.5 46%), making it one of the least-saturated agentic benchmarks. Open
"Stirrup" harness; arXiv 2502.05352; github.com/itbench-hub/ITBench.

This is the natural second study: the SRE-FSM angle (see the o11y-fsm repo)
maps onto a benchmark where there is huge headroom and an explicit
diagnose-then-report procedure to enforce. Not v1, but it makes the
generalization arc obvious: "procedure-gating helps on customer-service
policy (tau2) AND on SRE diagnosis (ITBench)."

## Model matrix for the study

This is an intervention study (does FSM-gating help), not a model ranking.
We need enough models that the effect is not model-specific, and a spread of
capability so we can test whether gating helps weaker models more.

Recommended matrix (May 2026 frontier):

| Model | Role in the study |
|---|---|
| Claude Opus 4.8 | current Agentic Index leader; strongest-baseline arm |
| GPT-5.5 | OpenAI frontier (Apr 2026); cross-lab generality |
| Gemini 3.5 Flash | cheap/fast frontier-adjacent; the "weak model" arm |
| DeepSeek V4 or GLM-5.1 | open-weight; cost-efficiency story (optional) |

Rationale:
- One frontier model per major lab (Claude, OpenAI, Google) shows the
  FSM-gating effect is not an artifact of one model's quirks.
- A deliberately weaker/cheaper model (Gemini 3.5 Flash) tests the sharper
  sub-hypothesis: procedure-gating should help weaker models MORE, because
  they are the ones that fail to self-enforce the procedure. If a cheap model
  under gating matches a frontier model's pass^k, that is the cost headline.
- An open-weight arm is optional breadth, droppable for v1 to control cost.

The user simulator stays fixed (tau2 default, gpt-4.1, temperature 0) so the
agent model is the only varied counterpart. Varying both would confound.

Minimum credible v1: Claude Opus 4.8 + GPT-5.5 + Gemini 3.5 Flash, one
domain, conditions A and B, 5 trials. Add the open-weight arm and more
domains for camera-ready.
