"""Arm A and Arm B wired for the local MLX driver.

Mirrors `arm_a.py` / `arm_b.py` (the Claude Agent SDK arms) but exposes each arm as
an OpenAI-style tool-spec list plus an async dispatch function, which the MLX driver
consumes. The task prompt, the FSM, the Theodosia gate, the machinery-visibility
conditions (C0/C1/C2), and the deterministic scorer are all shared unchanged; only the
model transport differs.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Any

from fastmcp import Client
from theodosia import mount

from .driver_mlx import run_mlx_agent
from .fsm_sre import build_sre_app
from .machinery import ACTION_NAMES, format_step_result, machinery_block
from .prompt import ARM_A_SYSTEM, USER_PROMPT, WORKFLOW
from .sre_mcp import make_sre_server
from .tools import ScenarioTools


def _spec(
    name: str, description: str, properties: dict, required: list[str] | None = None
) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


# (name, description, json-schema properties, how to call the ScenarioTools method)
_A_TOOLS = [
    (
        "alert_summary",
        "High-level summary of firing alerts: type, entity, duration.",
        {},
        lambda t, a: t.alert_summary(),
    ),
    (
        "alert_analysis",
        "Filter/group firing alerts.",
        {"group_by": {"type": "string"}, "limit": {"type": "integer"}},
        lambda t, a: t.alert_analysis(
            **{k: a[k] for k in ("group_by", "limit") if a.get(k)}
        ),
    ),
    (
        "build_topology",
        "Build the operational topology graph.",
        {},
        lambda t, a: t.build_topology(),
    ),
    (
        "topology_analysis",
        "Analyze topology. mode: dependencies|service_context|infra_context.",
        {
            "entity": {"type": "string"},
            "mode": {"type": "string"},
            "hops": {"type": "integer"},
        },
        lambda t, a: t.topology_analysis(
            entity=a.get("entity", ""),
            mode=a.get("mode", "service_context"),
            hops=a.get("hops", 2),
        ),
    ),
    (
        "get_metric_anomalies",
        "Metric anomaly detection for one entity (namespace/Kind/name).",
        {"k8_object_name": {"type": "string"}},
        lambda t, a: t.get_metric_anomalies(k8_object_name=a.get("k8_object_name", "")),
    ),
    (
        "get_trace_error_tree",
        "Trace error tree with latency percentiles.",
        {"service": {"type": "string"}},
        lambda t, a: t.get_trace_error_tree(
            **({"service": a["service"]} if a.get("service") else {})
        ),
    ),
    (
        "event_analysis",
        "Analyze K8s events.",
        {"limit": {"type": "integer"}},
        lambda t, a: t.event_analysis(
            **({"limit": a["limit"]} if a.get("limit") else {})
        ),
    ),
    (
        "get_k8_spec",
        "Retrieve the K8s spec for a resource (namespace/Kind/name).",
        {"k8_object_name": {"type": "string"}},
        lambda t, a: t.get_k8_spec(k8_object_name=a.get("k8_object_name", "")),
    ),
    (
        "k8s_spec_change_analysis",
        "Track K8s spec changes over time (config drift).",
        {},
        lambda t, a: t.k8s_spec_change_analysis(),
    ),
    (
        "get_context_contract",
        "Full aggregated context for an entity (namespace/Kind/name).",
        {"k8_object": {"type": "string"}},
        lambda t, a: t.get_context_contract(k8_object=a.get("k8_object", "")),
    ),
]


async def run_arm_a_mlx(
    scenario_dir: str | Path,
    workspace: str | Path,
    model_id: str,
    max_turns: int = 40,
    seed: int = 0,
) -> dict[str, Any]:
    tools = ScenarioTools(scenario_dir, workspace)
    holder: dict[str, Any] = {"diagnosis": None}
    callers = {name: fn for name, _d, _p, fn in _A_TOOLS}
    specs = [_spec(n, d, p) for n, d, p, _fn in _A_TOOLS]
    specs.append(
        _spec(
            "submit_diagnosis",
            "Submit the final diagnosis. Call once when done. propagations is the causal chain "
            "as objects with source and target.",
            {"entities": {"type": "array"}, "propagations": {"type": "array"}},
            ["entities"],
        )
    )

    async def dispatch(name: str, args: dict) -> str:
        if name == "submit_diagnosis":
            holder["diagnosis"] = {
                "entities": args.get("entities") or [],
                "propagations": args.get("propagations")
                or args.get("propagation_chain")
                or [],
            }
            return "Diagnosis recorded. Investigation complete."
        fn = callers.get(name)
        if fn is None:
            return f"unknown tool: {name}"
        try:
            return str(await fn(tools, args))
        except Exception as e:  # noqa: BLE001
            return f"[tool error: {type(e).__name__}: {e}]"

    transcript = await run_mlx_agent(
        model_id=model_id,
        tool_specs=specs,
        dispatch=dispatch,
        system_prompt=ARM_A_SYSTEM,
        user_prompt=USER_PROMPT,
        terminal=lambda name, args: name == "submit_diagnosis",
        max_turns=max_turns,
        seed=seed,
    )
    return {
        "arm": "A",
        "backend": "mlx",
        "diagnosis": holder["diagnosis"],
        "submitted": holder["diagnosis"] is not None,
        "tool_calls": transcript["tool_calls"],
        "n_tool_calls": len(transcript["tool_calls"]),
        "texts": transcript["texts"],
        "result": transcript["result"],
    }


async def run_arm_b_mlx(
    scenario_dir: str | Path,
    workspace: str | Path,
    model_id: str,
    max_turns: int = 40,
    seed: int = 0,
    procedure: str = "faithful",
    machinery: str = "faithful",
) -> dict[str, Any]:
    upstream = make_sre_server(scenario_dir, workspace)
    factory = partial(build_sre_app, procedure=procedure)
    fsm_server = mount(factory, name="sre_fsm", upstream={"sre": upstream})
    holder: dict[str, Any] = {"diagnosis": None, "refusals": [], "steps": []}
    show_state = machinery == "C2"

    step_spec = _spec(
        "step",
        "Take one transition of the state machine. An unreachable action returns "
        "invalid_transition with the valid action set.",
        {
            "action": {"type": "string", "enum": ACTION_NAMES},
            "inputs": {"type": "object"},
        },
        ["action"],
    )

    async with Client(fsm_server) as fsm_client:

        async def dispatch(name: str, args: dict) -> str:
            # Production-faithful: the only tool is `step`. The model must learn to
            # operate the machine itself; calling an action by name directly is a real
            # failure to drive the machine and is reported as such (not silently
            # wrapped). Whether the model recovers is what the machinery surfacing
            # (C0/C1/C2) is meant to influence.
            if name != "step":
                return f"There is no tool named '{name}'. The only tool is 'step'."
            action = args.get("action", "")
            inputs = args.get("inputs") or {}
            r = await fsm_client.call_tool("step", {"action": action, "inputs": inputs})
            data = r.data
            holder["steps"].append(
                {
                    "action": action,
                    "inputs": inputs,
                    "error": getattr(data, "error", None),
                }
            )
            if getattr(data, "error", None) == "invalid_transition":
                holder["refusals"].append(
                    {
                        "action": action,
                        "valid_next_actions": getattr(data, "valid_next_actions", None),
                    }
                )
            elif action == "submit_diagnosis":
                state = getattr(data, "state", None)
                diagnosis = state.get("diagnosis") if isinstance(state, dict) else None
                if not diagnosis:
                    diagnosis = {
                        "entities": inputs.get("entities") or [],
                        "propagations": inputs.get("propagations")
                        or inputs.get("propagation_chain")
                        or [],
                    }
                holder["diagnosis"] = diagnosis
            return format_step_result(data, show_state)

        if machinery == "faithful":
            # Surface Theodosia's own MCP server prompt verbatim: the machinery primer
            # plus the action/transition surface that conveys the phases and gating
            # (e.g. "submit_diagnosis (when: evidence)"). This is what an agent reading
            # the server's `instructions` field receives in production, and is separate
            # from the step tool-call surface.
            server_prompt = getattr(fsm_server, "instructions", "") or ""
            system_prompt = (
                WORKFLOW
                + "\n\n# The investigation machine (from the MCP server)\n"
                + server_prompt
            )
        else:
            system_prompt = (
                WORKFLOW + "\n\n# Driving the workflow\n" + machinery_block(machinery)
            )
        transcript = await run_mlx_agent(
            model_id=model_id,
            tool_specs=[step_spec],
            dispatch=dispatch,
            system_prompt=system_prompt,
            user_prompt=USER_PROMPT,
            terminal=lambda name, args: (
                name == "step" and args.get("action") == "submit_diagnosis"
            ),
            max_turns=max_turns,
            seed=seed,
        )

    return {
        "arm": "B",
        "backend": "mlx",
        "procedure": procedure,
        "machinery": machinery,
        "diagnosis": holder["diagnosis"],
        "submitted": holder["diagnosis"] is not None,
        "tool_calls": transcript["tool_calls"],
        "n_tool_calls": len(transcript["tool_calls"]),
        "steps": holder["steps"],
        "n_steps": len(holder["steps"]),
        "refusals": holder["refusals"],
        "n_refusals": len(holder["refusals"]),
        "texts": transcript["texts"],
        "result": transcript["result"],
    }
