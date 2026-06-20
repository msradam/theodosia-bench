"""Arm A: raw prompted baseline.

claude-haiku-4-5 with the observability tools exposed directly and the SRE workflow
described in natural language. No FSM, no step indirection, no enforcement. The agent
may call any tool in any order and submit whenever it decides. This is the control:
identical model, identical tool implementations, identical workflow text as Arm B.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool

from .driver import run_query
from .prompt import ARM_A_SYSTEM, USER_PROMPT
from .tools import ScenarioTools, normalize_entities


def _build_server(tools: ScenarioTools, holder: dict[str, Any]):
    @tool(
        "alert_summary",
        "High-level summary of firing alerts: type, entity, duration.",
        {},
    )
    async def alert_summary(args):
        return {"content": [{"type": "text", "text": await tools.alert_summary()}]}

    @tool(
        "alert_analysis", "Filter/group firing alerts.", {"group_by": str, "limit": int}
    )
    async def alert_analysis(args):
        kw = {k: v for k, v in args.items() if v not in (None, "")}
        return {"content": [{"type": "text", "text": await tools.alert_analysis(**kw)}]}

    @tool("build_topology", "Build the operational topology graph.", {})
    async def build_topology(args):
        return {"content": [{"type": "text", "text": await tools.build_topology()}]}

    @tool(
        "topology_analysis",
        "Analyze topology. mode: dependencies|service_context|infra_context.",
        {"entity": str, "mode": str, "hops": int},
    )
    async def topology_analysis(args):
        return {
            "content": [
                {
                    "type": "text",
                    "text": await tools.topology_analysis(
                        entity=args.get("entity", ""),
                        mode=args.get("mode", "service_context"),
                        hops=args.get("hops", 2),
                    ),
                }
            ]
        }

    @tool(
        "get_metric_anomalies",
        "Metric anomaly detection for one entity (namespace/Kind/name).",
        {"k8_object_name": str},
    )
    async def get_metric_anomalies(args):
        return {
            "content": [
                {
                    "type": "text",
                    "text": await tools.get_metric_anomalies(
                        k8_object_name=args.get("k8_object_name", "")
                    ),
                }
            ]
        }

    @tool(
        "get_trace_error_tree",
        "Trace error tree with latency percentiles.",
        {"service": str},
    )
    async def get_trace_error_tree(args):
        kw = {"service": args["service"]} if args.get("service") else {}
        return {
            "content": [
                {"type": "text", "text": await tools.get_trace_error_tree(**kw)}
            ]
        }

    @tool("event_analysis", "Analyze K8s events.", {"limit": int})
    async def event_analysis(args):
        kw = {k: v for k, v in args.items() if v not in (None, "")}
        return {"content": [{"type": "text", "text": await tools.event_analysis(**kw)}]}

    @tool(
        "get_k8_spec",
        "Retrieve the K8s spec for one resource (namespace/Kind/name).",
        {"k8_object_name": str},
    )
    async def get_k8_spec(args):
        return {
            "content": [
                {
                    "type": "text",
                    "text": await tools.get_k8_spec(
                        k8_object_name=args.get("k8_object_name", "")
                    ),
                }
            ]
        }

    @tool(
        "k8s_spec_change_analysis",
        "Track K8s spec changes over time (config drift).",
        {},
    )
    async def k8s_spec_change_analysis(args):
        return {
            "content": [
                {"type": "text", "text": await tools.k8s_spec_change_analysis()}
            ]
        }

    @tool(
        "get_context_contract",
        "Full aggregated context for one entity (namespace/Kind/name).",
        {"k8_object": str},
    )
    async def get_context_contract(args):
        return {
            "content": [
                {
                    "type": "text",
                    "text": await tools.get_context_contract(
                        k8_object=args.get("k8_object", "")
                    ),
                }
            ]
        }

    @tool(
        "submit_diagnosis",
        "Submit the final diagnosis. Call exactly once when done. `entities` is a list of "
        "objects, each {name: 'namespace/Kind/name', contributing_factor: bool, reasoning: "
        "str}. `propagations` is the causal chain as objects with source and target.",
        {"entities": list, "propagations": list},
    )
    async def submit_diagnosis(args):
        holder["diagnosis"] = {
            "entities": normalize_entities(args.get("entities")),
            "propagations": args.get("propagations")
            or args.get("propagation_chain")
            or [],
        }
        return {
            "content": [
                {"type": "text", "text": "Diagnosis recorded. Investigation complete."}
            ]
        }

    funcs = [
        alert_summary,
        alert_analysis,
        build_topology,
        topology_analysis,
        get_metric_anomalies,
        get_trace_error_tree,
        event_analysis,
        get_k8_spec,
        k8s_spec_change_analysis,
        get_context_contract,
        submit_diagnosis,
    ]
    server = create_sdk_mcp_server("sre", tools=funcs)
    names = [f"mcp__sre__{f.name}" for f in funcs]
    return server, names


async def run_arm_a(
    scenario_dir: str | Path, workspace: str | Path, max_turns: int = 40
) -> dict[str, Any]:
    tools = ScenarioTools(scenario_dir, workspace)
    holder: dict[str, Any] = {"diagnosis": None}
    server, allowed = _build_server(tools, holder)
    transcript = await run_query(
        mcp_server=server,
        server_key="sre",
        allowed_tools=allowed,
        system_prompt=ARM_A_SYSTEM,
        user_prompt=USER_PROMPT,
        max_turns=max_turns,
    )
    return {
        "arm": "A",
        "diagnosis": holder["diagnosis"],
        "submitted": holder["diagnosis"] is not None,
        "tool_calls": transcript["tool_calls"],
        "n_tool_calls": len(transcript["tool_calls"]),
        "texts": transcript["texts"],
        "result": transcript["result"],
    }
