# Related work: FSM / state-driven control of LLM agents

Verified survey (deep-research, adversarially fact-checked, 2026-05-29). Numbers
are author-reported unless noted. Use for the paper's related-work section.

## Central finding

No surveyed system isolates pure transition-enforcement as the cause of uplift.
Every one bundles enforcement with decomposition + per-state prompting (and
sometimes per-state tool-reduction). "State machines beat prompting" is a
bundle result. This study's contribution is to run the control the field omits:
enforcement with fixed prompt and open toolset.

## Two camps

Soft-transition + per-state-prompting (uplift driven by per-state prompts):
- **StateFlow** (arXiv 2403.11322, COLM 2024): FSM where a state = process
  status; transitions are heuristic or LLM-decided (soft, not gated); entering a
  state issues a state-specific prompt T_i plus tool use. +13% InterCode-SQL,
  +28% ALFWorld vs ReAct (SQL absolute 60.83 vs 50.68, GPT-3.5). Bundle =
  decomposition + per-state prompting + soft transitions.
- **StateAct** (arXiv 2410.02810): prompting-only; self-prompting + chain-of-
  states (in-context state tracking). No enforcement, no tool-reduction. +10%
  ALFWorld, +30% Textcraft, +7% Webshop vs ReAct. Calling it a "state machine"
  is loose; it is in-context tracking.
- **Flow-of-Action** (arXiv 2502.08224, WWW Companion '25): SRE root-cause SOP
  flow; SOP guides at "crucial junctures" (soft, NOT hard, verified). 64.01% vs
  ReAct 35.50% RCA (+28.5 pts) on GoogleOnlineBoutique. Structurally the same
  idea as Theodosia's incident_response demo / Phoebe.

Hard-structural enforcement:
- **Formal-LLM** (arXiv 2402.00798): developer authors constraints as a CFG ->
  PDA; stack-based generation under PDA supervision limits the model to legal
  moves. >50% overall gain, but the abstract names no baseline, so the figure
  is not attributable to enforcement alone.
- **Statewright** (github.com/statewright/statewright): JSON per-state config
  (allowed_tools, instructions, max_iterations, transitions); deterministic Rust
  engine; hard hook-layer rejection ("Not a prompt. A gate."), advisory on
  Cursor. REDUCES the toolset per state. Headline SWE-bench 2/10->10/10 is a
  5-task subset, model-dependent (gemma stayed 0/10, capability-bound).
- **Stately / XState agent** (github.com/statelyai/agent): code-authored XState
  machines; getToolMap() offers only the current state's valid-transition tools
  with toolChoice:"required", so the model can only emit a legal transition.
  Also reduces the offered toolset per state. RL-style decision layer
  (observations/feedback/episodes).
- **IBM (ITBench / MAST)**: recommends "put termination + loop control outside
  the model... implement Finite State Machines"; a stricter State Machine fixes
  failure mode FM-1.5 (failing to stop). Numbers to cite carefully: 15.6%
  (prompt-engineering for memory failures) is from the NeurIPS paper
  (arXiv 2503.13657); up-to-53% (context-management incl. the State Machine) is
  from a non-peer-reviewed MAST blogpost. The clean "15.6% vs 53%" head-to-head
  does NOT appear in one source (refuted); cite separately.

## Regime verdict

Large uplift clusters where (a) baseline headroom is low AND (b) failures are
procedure-shaped (out-of-order steps, non-termination, hallucinated actions).
Parity / no movement where failures are capability-shaped (Statewright's gemma
0/10) or the baseline already scores high. Matches this study: Llama-70B =
capability-bound (tool chaos), Qwen-9B on easy account tasks = high baseline
(0.83), both parity.

## Mapping to Theodosia / Burr

| element | Theodosia mapping | clean? |
|---|---|---|
| decomposition into states | Burr phases / subgraphs | yes |
| per-state prompting | per-@action prompt templates | yes (lever not yet pulled) |
| hard "only legal moves" | step() invalid_transition + valid_next_actions | yes (different layer) |
| termination / loop control outside model | Burr terminal states + loop guards | yes (IBM-endorsed) |
| per-state tool-reduction | CONFLICTS with open-toolset-gated-procedure (v0.3) | by design, no |

## White space (the contribution)

No source benchmarks open-toolset-gated-procedure (Theodosia's stance) against
per-state tool-reduction (Statewright/Stately) and raw. That head-to-head is
untested. Proposed experiment: weak model, uplift regime (low baseline,
procedure-shaped failures), three arms: raw / Theodosia-StateFlow
(decomposition + per-state prompts + hard gates + open toolset) /
tool-reduction. Recreates the field's methodology and validates the open-toolset
design choice empirically.

Sources: arXiv 2403.11322, 2410.02810, 2402.00798, 2502.08224, 2503.13657;
github.com/statewright/statewright; github.com/statelyai/agent;
huggingface.co/blog/ibm-research/itbenchandmast.
