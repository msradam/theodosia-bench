"""Stdio MCP server entrypoint for driving an arm with an external MCP client.

The Gemini CLI (using the user's OAuth account quota, not API billing) launches this as
a stdio MCP server and drives it. It exposes the same tool surface as the in-process
arms, but over stdio. Arm, scenario, workspace, and output path come from env vars; the
diagnosis and step log are persisted to ITBENCH_OUT after every tool call so the driver
can read the result once the CLI exits.

Arm B serves a single `step` tool and sets the served server's `instructions` to
Theodosia's own server prompt (the faithful phase/gating surface, e.g.
`submit_diagnosis (when: evidence)`), so a real MCP client receives it natively. Arm A
serves the open observability tools plus `submit_diagnosis`.

The driver restricts the CLI to this server's tools only (builtin file/shell tools are
excluded), so the agent cannot read `ground_truth.yaml`.
"""

from __future__ import annotations

import json
import os
from functools import partial

from fastmcp import Client, FastMCP
from theodosia import mount

from .fsm_sre import build_sre_app
from .machinery import format_step_result
from .sre_mcp import make_sre_server
from .tools import normalize_entities

_holder: dict = {"arm": None, "diagnosis": None, "refusals": [], "steps": []}
_OUT: str | None = None


def _persist() -> None:
    if _OUT:
        with open(_OUT, "w") as f:
            json.dump(_holder, f, default=str)


def build_arm_b() -> FastMCP:
    scen = os.environ["ITBENCH_SCENARIO_DIR"]
    ws = os.environ["ITBENCH_WORKSPACE"]
    proc = os.environ.get("ITBENCH_PROCEDURE", "faithful")
    upstream = make_sre_server(scen, ws)
    fsm_server = mount(
        partial(build_sre_app, procedure=proc),
        name="sre_fsm",
        upstream={"sre": upstream},
    )
    server = FastMCP("sre", instructions=getattr(fsm_server, "instructions", "") or "")
    state: dict = {"client": None}

    step_desc = (
        "Take one transition of the investigation state machine. `action` is the action "
        "name; `inputs` is its arguments object. Each result lists the actions reachable "
        "next with their input fields; call only those. Unreachable actions return an "
        "invalid_transition error listing the actions valid now."
    )

    @server.tool(description=step_desc)
    async def step(action: str, inputs: dict | None = None) -> str:
        if state["client"] is None:
            client = Client(fsm_server)
            await client.__aenter__()
            state["client"] = client
        r = await state["client"].call_tool(
            "step", {"action": action, "inputs": inputs or {}}
        )
        data = r.data
        _holder["steps"].append(
            {"action": action, "error": getattr(data, "error", None)}
        )
        if getattr(data, "error", None) == "invalid_transition":
            _holder["refusals"].append(
                {
                    "action": action,
                    "valid_next_actions": getattr(data, "valid_next_actions", None),
                }
            )
        elif action == "submit_diagnosis":
            st = getattr(data, "state", None)
            diag = st.get("diagnosis") if isinstance(st, dict) else None
            if not diag:
                inp = inputs or {}
                diag = {
                    "entities": normalize_entities(inp.get("entities")),
                    "propagations": inp.get("propagations")
                    or inp.get("propagation_chain")
                    or [],
                }
            _holder["diagnosis"] = diag
        _persist()
        return format_step_result(data, False)

    return server


def build_arm_a() -> FastMCP:
    scen = os.environ["ITBENCH_SCENARIO_DIR"]
    ws = os.environ["ITBENCH_WORKSPACE"]
    server = make_sre_server(scen, ws)

    @server.tool
    async def submit_diagnosis(entities: list, propagations: list | None = None) -> str:
        """Submit the final diagnosis. Call once when done. propagations is the causal
        chain as objects with source and target."""
        _holder["diagnosis"] = {
            "entities": normalize_entities(entities),
            "propagations": propagations or [],
        }
        _persist()
        return "Diagnosis recorded. Investigation complete."

    return server


def main() -> None:
    global _OUT
    _OUT = os.environ["ITBENCH_OUT"]
    arm = os.environ["ITBENCH_ARM"]
    _holder["arm"] = arm
    _persist()
    srv = build_arm_b() if arm == "B" else build_arm_a()
    srv.run()


if __name__ == "__main__":
    main()
