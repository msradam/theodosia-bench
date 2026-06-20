"""Arm B: Theodosia-gated agent, with a configurable machinery-visibility surface.

Same model and same tool implementations as Arm A, but the agent acts only through
Theodosia's `step` interface into the FSM (`itbench/fsm_sre.py`). The task prompt is
identical to Arm A's; the only thing Arm B adds is a description of the *machinery* of
the state machine, kept strictly task-agnostic.

The machinery condition controls how much the model is told about the stepping machine:

- C0: bare. The `step` tool with its action-name enum, and the structured results
  (observation, and on refusal the valid action set). No protocol prose.
- C1: C0 plus Theodosia's own `DEFAULT_INSTRUCTIONS` primer, surfaced verbatim. This is
  the task-agnostic text Theodosia ships to teach an agent to drive a step machine
  (use only `step`, recover from refusals via `valid_next_actions`, stop at terminal).
- C2: C1 plus live positional awareness, the machine's structure once and its current
  state flags and reachable set appended to every step result.

C1 is what Theodosia is designed to surface (and what the earlier Arm B failed to: it
wrapped `step` in a bespoke tool with no enum and a hand-written, task-entangled
protocol). The C0/C1/C2 sweep isolates the value of teaching the machinery.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool
from fastmcp import Client
from theodosia import mount

from .driver import run_query
from .fsm_sre import build_sre_app
from .machinery import ACTION_NAMES, format_step_result, machinery_block
from .tools import normalize_entities
from .prompt import USER_PROMPT, WORKFLOW
from .sre_mcp import make_sre_server

# Backwards-compatible aliases (the public helpers now live in machinery.py).
_machinery_block = machinery_block
_format_step_result = format_step_result


async def run_arm_b(
    scenario_dir: str | Path,
    workspace: str | Path,
    max_turns: int = 40,
    procedure: str = "faithful",
    machinery: str = "faithful",
) -> dict[str, Any]:
    upstream = make_sre_server(scenario_dir, workspace)
    factory = partial(build_sre_app, procedure=procedure)
    fsm_server = mount(factory, name="sre_fsm", upstream={"sre": upstream})

    holder: dict[str, Any] = {"diagnosis": None, "refusals": [], "steps": []}
    show_state = machinery == "C2"
    show_case = machinery == "stateful"

    step_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ACTION_NAMES,
                "description": "The action to run; must be one of the listed names.",
            },
            "inputs": {
                "type": "object",
                "description": "Arguments object for the action.",
                "additionalProperties": True,
            },
        },
        "required": ["action"],
    }

    async with Client(fsm_server) as fsm_client:
        step_desc = (
            "Take one transition of the state machine. Each result lists the actions "
            "reachable next with their input fields; call only those. An unreachable "
            "action returns an invalid_transition error with the valid action set."
        )

        @tool("step", step_desc, step_schema)
        async def step(args):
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
                        "entities": normalize_entities(inputs.get("entities")),
                        "propagations": inputs.get("propagations")
                        or inputs.get("propagation_chain")
                        or [],
                    }
                holder["diagnosis"] = diagnosis
            return {
                "content": [
                    {
                        "type": "text",
                        "text": _format_step_result(data, show_state, show_case),
                    }
                ]
            }

        server = create_sdk_mcp_server("theodosia", tools=[step])
        if machinery in ("faithful", "stateful"):
            # Canonical Arm B: surface Theodosia's own MCP server prompt (machinery
            # primer + the action/transition surface conveying phases and gating, e.g.
            # "submit_diagnosis (when: evidence)"), exactly what an MCP client reads from
            # the server's `instructions`. This is separate from the step tool surface.
            server_prompt = getattr(fsm_server, "instructions", "") or ""
            system_prompt = (
                WORKFLOW
                + "\n\n# The investigation machine (from the MCP server)\n"
                + server_prompt
            )
            if machinery == "stateful":
                # Tier 3: the machine keeps a running case file (hypotheses recorded and
                # evidence gathered), shown after every step. Use it to assemble a complete
                # diagnosis at the end, every entity you found, with its reasoning, rather
                # than reconstructing from memory.
                system_prompt += (
                    "\n\nThe machine maintains a case file of your accumulated findings "
                    "(hypotheses and evidence), shown after each step. When you submit, use "
                    "it to list every entity you found involved, each with its reasoning."
                )
        else:
            system_prompt = (
                WORKFLOW + "\n\n# Driving the workflow\n" + _machinery_block(machinery)
            )
        transcript = await run_query(
            mcp_server=server,
            server_key="theodosia",
            allowed_tools=["mcp__theodosia__step"],
            system_prompt=system_prompt,
            user_prompt=USER_PROMPT,
            max_turns=max_turns,
        )

    return {
        "arm": "B",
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
