"""Arm A and Arm B driven by the Gemini CLI (OAuth account quota, not API billing).

The Gemini CLI is a real MCP client, so it reads the served server's `instructions`
natively. For Arm B that means it receives Theodosia's own faithful server prompt (the
phase/gating surface) with no hand-rolling. The CLI is run headless (`-p`), restricted to
the one MCP server's tools (builtin file/shell tools excluded, so it cannot read ground
truth), and its JSON output gives per-call token stats for the cost comparison. The
diagnosis is captured by the stdio MCP server (`itbench.mcp_stdio`) to a file.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from .prompt import ARM_A_SYSTEM, USER_PROMPT, WORKFLOW

REPO = Path(__file__).resolve().parent.parent

# Builtin tools the agent must not use (they could read ground_truth.yaml).
_EXCLUDE_TOOLS = [
    "run_shell_command",
    "read_file",
    "read_many_files",
    "write_file",
    "replace",
    "edit",
    "glob",
    "search_file_content",
    "web_fetch",
    "google_web_search",
    "save_memory",
]

ARM_B_PROMPT = (
    WORKFLOW
    + "\n\nYou act through the `step` tool of the `sre` MCP server. The server's "
    "instructions describe the available actions and when each becomes reachable. "
    + USER_PROMPT
)
ARM_A_PROMPT = ARM_A_SYSTEM + "\n\n" + USER_PROMPT


def _strip_to_json(text: str) -> dict:
    start = text.find("{")
    while start != -1:
        try:
            return json.loads(text[start:])
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
    return {}


def _tokens(stats: dict) -> dict:
    total_in = total_out = total = calls = 0
    for m in (stats.get("models") or {}).values():
        tk = m.get("tokens") or {}
        total_in += tk.get("prompt", 0) or tk.get("input", 0)
        total_out += tk.get("candidates", 0)
        total += tk.get("total", 0)
        calls += (m.get("api") or {}).get("totalRequests", 0)
    tools = stats.get("tools") or {}
    tool_calls = (tools.get("totalCalls") if isinstance(tools, dict) else 0) or 0
    return {
        "input_tokens": total_in,
        "output_tokens": total_out,
        "total_tokens": total,
        "model_calls": calls,
        "tool_calls": tool_calls,
    }


async def run_arm_gemini(
    scenario_dir: str | Path,
    workspace: str | Path,
    model: str,
    arm: str,
    procedure: str = "faithful",
    timeout_s: int = 600,
) -> dict[str, Any]:
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    proj = workspace / "gem_proj"
    (proj / ".gemini").mkdir(parents=True, exist_ok=True)
    out_file = workspace / "diag.json"

    server_env = {
        "ITBENCH_ARM": arm,
        "ITBENCH_SCENARIO_DIR": str(scenario_dir),
        "ITBENCH_WORKSPACE": str(workspace),
        "ITBENCH_OUT": str(out_file),
        "ITBENCH_PROCEDURE": procedure,
        "PYTHONPATH": str(REPO),
    }
    settings = {
        "security": {"auth": {"selectedType": "oauth-personal"}},
        "mcpServers": {
            "sre": {
                "command": sys.executable,
                "args": ["-m", "itbench.mcp_stdio"],
                "cwd": str(REPO),
                "env": server_env,
            }
        },
        "tools": {"exclude": _EXCLUDE_TOOLS},
    }
    (proj / ".gemini" / "settings.json").write_text(json.dumps(settings, indent=2))

    prompt = ARM_B_PROMPT if arm == "B" else ARM_A_PROMPT
    cmd = [
        "gemini",
        "-p",
        prompt,
        "-m",
        model,
        "--approval-mode",
        "yolo",
        "-o",
        "json",
        "--allowed-mcp-server-names",
        "sre",
        "--skip-trust",
    ]
    env = {**os.environ, "GEMINI_CLI_TRUST_WORKSPACE": "true"}
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(proj),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _stderr = await asyncio.wait_for(proc.communicate(), timeout_s)
    except asyncio.TimeoutError:
        proc.kill()
        return {
            "arm": arm,
            "backend": "gemini",
            "submitted": False,
            "diagnosis": None,
            "result": {"is_error": True, "reason": "timeout"},
        }

    out = _strip_to_json(stdout.decode(errors="replace"))
    usage = _tokens(out.get("stats") or {})
    captured = json.loads(out_file.read_text()) if out_file.exists() else {}
    diagnosis = captured.get("diagnosis")
    steps = captured.get("steps") or []
    refusals = captured.get("refusals") or []

    return {
        "arm": arm,
        "backend": "gemini",
        "model": model,
        "diagnosis": diagnosis,
        "submitted": diagnosis is not None,
        "tool_calls": [{"name": s.get("action", "")} for s in steps]
        if arm == "B"
        else [],
        "n_tool_calls": usage["tool_calls"],
        "steps": steps,
        "n_steps": len(steps),
        "refusals": refusals,
        "n_refusals": len(refusals),
        "texts": [out.get("response", "")],
        "result": {"is_error": False, "usage": usage},
    }
