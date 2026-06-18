"""Locked-down claude-agent-sdk driver shared by both arms.

Runs claude-haiku-4-5 through the Claude Code subscription (no API key, no API
billing) against a single in-process MCP server. The builtin tool set is stripped
(`tools=[]`) and a permission gate denies anything outside the allow-list, so the
agent cannot read the snapshot files or the ground truth directly; it can only act
through the provided tools. This is what makes the two arms comparable: identical
model, identical lockdown, the only difference being which MCP server is mounted.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
    query,
)

MODEL = "claude-haiku-4-5"


async def _prompt_stream(text: str):
    yield {"type": "user", "message": {"role": "user", "content": text}}


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(block.get("text", ""))
            else:
                parts.append(getattr(block, "text", str(block)))
        return "\n".join(parts)
    return str(content)


async def run_query(
    *,
    mcp_server: Any,
    server_key: str,
    allowed_tools: list[str],
    system_prompt: str,
    user_prompt: str,
    max_turns: int = 40,
    on_event: Callable[[dict], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Drive Haiku against one MCP server and return a structured transcript."""
    allow = set(allowed_tools)

    async def gate(name: str, _inp: dict, _ctx: Any):
        if name in allow:
            return PermissionResultAllow()
        return PermissionResultDeny(
            message=f"{name} is not available in this benchmark"
        )

    options = ClaudeAgentOptions(
        model=MODEL,
        tools=[],
        mcp_servers={server_key: mcp_server},
        allowed_tools=allowed_tools,
        system_prompt=system_prompt,
        max_turns=max_turns,
        permission_mode="default",
        can_use_tool=gate,
        setting_sources=[],
    )

    events: list[dict] = []
    tool_calls: list[dict] = []
    texts: list[str] = []
    result_meta: dict[str, Any] = {}

    async for msg in query(prompt=_prompt_stream(user_prompt), options=options):
        if isinstance(msg, AssistantMessage):
            for block in msg.content:
                if isinstance(block, ToolUseBlock):
                    rec = {"type": "tool_use", "name": block.name, "input": block.input}
                    tool_calls.append(rec)
                    events.append(rec)
                    if on_event:
                        await on_event(rec)
                elif isinstance(block, TextBlock):
                    texts.append(block.text)
                    events.append({"type": "text", "text": block.text})
        elif isinstance(msg, UserMessage):
            for block in msg.content if isinstance(msg.content, list) else []:
                if isinstance(block, ToolResultBlock):
                    rec = {
                        "type": "tool_result",
                        "text": _result_text(block.content),
                        "is_error": bool(block.is_error),
                    }
                    events.append(rec)
                    if on_event:
                        await on_event(rec)
        elif isinstance(msg, ResultMessage):
            result_meta = {
                "is_error": msg.is_error,
                "num_turns": msg.num_turns,
                "usage": getattr(msg, "usage", None),
                "total_cost_usd": getattr(msg, "total_cost_usd", None),
            }

    return {
        "tool_calls": tool_calls,
        "texts": texts,
        "events": events,
        "result": result_meta,
    }
