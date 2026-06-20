"""Machinery-visibility helpers shared by both backends.

Kept free of any Claude-SDK or MLX import so it loads on a host that has only one
backend's dependencies (the Mac Mini MLX host has no claude-agent-sdk). Defines the
task-agnostic state-machine surfacing used by Arm B: the action-name enum, Theodosia's
own primer (C1), the compact graph map and live-state view (C2), and the step-result
formatter.
"""

from __future__ import annotations

import inspect
from typing import Any

from theodosia.adapter import DEFAULT_INSTRUCTIONS

from .fsm_sre import ACTIONS, PRECONDITION, start

ACTION_NAMES = ["start", *PRECONDITION]
STATE_FLAGS = ["context", "symptoms", "hypothesized", "evidence", "reported"]


def _params(fn: Any) -> list[tuple[str, str]]:
    f = getattr(fn, "__wrapped__", fn)
    out = []
    for name, p in inspect.signature(f).parameters.items():
        if name == "state":
            continue
        ann = getattr(p.annotation, "__name__", str(p.annotation))
        ann = ann.replace(" | None", "").strip() or "any"
        out.append((name, ann))
    return out


def _action_sig(name: str) -> str:
    """`name(field: type, ...)` for one action, the same argument information Arm A's
    typed tool schemas carry."""
    fn = {"start": start, **ACTIONS}.get(name)
    if fn is None:
        return name
    ps = [(n, t) for n, t in _params(fn) if n != "propagation_chain"]
    return f"{name}({', '.join(f'{n}: {t}' for n, t in ps)})"


def render_reachable(valid: list[str]) -> str:
    """Annotate each reachable action with its input fields. This rides along with
    `valid_next_actions` on every step result and every refusal, so the agent learns
    how to call an action exactly when the action becomes reachable, with no upfront
    catalog dump."""
    return "\n".join(f"  - {_action_sig(a)}" for a in valid)


def graph_map() -> str:
    """A compact, machine-structural view derived from the FSM's gates."""
    by_gate: dict[str, list[str]] = {}
    for action_name, precond in PRECONDITION.items():
        by_gate.setdefault(precond, []).append(action_name)
    lines = [
        "This is a state machine. Each step may unlock new actions. Actions become reachable when:"
    ]
    for precond, actions in by_gate.items():
        when = "always" if precond == "True" else f"once `{precond}` holds"
        lines.append(f"  - {', '.join(actions)}: {when}")
    lines.append("  - start: the entry action, run it first")
    return "\n".join(lines)


def machinery_block(condition: str) -> str:
    base = (
        "You carry out the investigation by taking one step at a time through a single "
        "`step` tool. Call `step(action, inputs)` where `action` is one of the listed "
        "action names and `inputs` is that action's arguments object."
    )
    if condition == "C0":
        return base
    if condition == "C1":
        return base + "\n\n" + DEFAULT_INSTRUCTIONS
    if condition == "C2":
        return (
            base
            + "\n\n"
            + DEFAULT_INSTRUCTIONS
            + "\n\n"
            + graph_map()
            + "\n\nAfter each step you are shown the machine's current state flags and the "
            "actions reachable next, so you always know where you are in the machine."
        )
    raise ValueError(f"unknown machinery condition: {condition!r}")


def _state_line(data: Any) -> str:
    state = getattr(data, "state", None)
    if not isinstance(state, dict):
        return ""
    flags = " ".join(f"{k}={state.get(k)}" for k in STATE_FLAGS)
    return f"\nMachine state: {flags}"


def _observation_from(data: Any) -> str:
    state = getattr(data, "state", None)
    if isinstance(state, dict) and state.get("observation"):
        return str(state["observation"])
    result = getattr(data, "result", None)
    if isinstance(result, str) and result:
        return result
    return "(ok)"


def case_file(data: Any) -> str:
    """Render the machine's accumulated working memory: the hypotheses recorded and the
    evidence gathered so far. This is the agent's own investigation, consolidated by the
    state machine, so at conclusion it assembles a complete diagnosis from accumulated
    structured state instead of reconstructing it from a cluttered context window."""
    state = getattr(data, "state", None)
    if not isinstance(state, dict):
        return ""
    hyps = state.get("hypotheses") or []
    ev = state.get("evidence_log") or []
    if not hyps and not ev:
        return ""
    lines = ["", "--- Case file so far (your accumulated findings) ---"]
    if hyps:
        lines.append("Hypotheses recorded:")
        for i, h in enumerate(hyps, 1):
            why = " ".join(str(h.get("rationale", "")).split())[:200]
            lines.append(f"  {i}. {h.get('entities')} :: {why}")
    if ev:
        lines.append("Evidence gathered:")
        for e in ev:
            tgt = f"({e['target']})" if e.get("target") else ""
            lines.append(f"  - {e['action']}{tgt}: {e.get('finding', '')[:140]}")
    return "\n".join(lines)


def format_step_result(data: Any, show_state: bool, show_case: bool = False) -> str:
    valid = getattr(data, "valid_next_actions", None) or []
    reachable = render_reachable(valid)
    if getattr(data, "error", None):
        # Surface Theodosia's own structured refusal verbatim; the reachable set is the
        # machine telling the agent what it may do and how, not a task hint.
        msg = (
            getattr(data, "message", None)
            or getattr(data, "error_message", None)
            or data.error
        )
        out = f"{data.error}: {msg}\nvalid_next_actions:\n{reachable}"
    else:
        out = _observation_from(data)
        if valid:
            out += f"\n\nReachable next actions (with input fields):\n{reachable}"
        hint = getattr(data, "next_hint", None) or ""
        if hint:
            out += f"\nHint: {hint}"
    if show_case:
        out += case_file(data)
    if show_state:
        out += _state_line(data)
    return out
