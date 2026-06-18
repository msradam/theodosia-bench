"""In-process MLX tool-calling driver for local models (e.g. Granite 4.1 8B).

The Claude Agent SDK is Claude-only, so local MLX models need their own agentic
loop. This drives an `mlx_lm` model through the same arm tool surfaces: it renders
the chat template with the tool specs, generates, parses tool calls, dispatches them
to the arm's executor, appends results, and loops until the agent submits or a turn
cap is hit.

Two patterns are carried over from `harness/mlx_backend.py` (the tau2 MLX backend),
because they were learned the hard way there:

- Per-trial seeding via `mx.random.seed`. `mlx_lm.server` ignores per-request seed,
  so trials driven over HTTP are byte-identical and pass^k collapses to pass^1. We
  drive in-process and seed per trial so the k trials are genuinely independent.
- KV-cache reuse across turns. Without it, every turn re-prefills the whole growing
  transcript (O(n^2)). We keep one prompt cache per run and feed only the new suffix.

Tool-call wire format: Qwen/Hermes/Granite emit `<tool_call>{json}</tool_call>`.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Awaitable, Callable

_TOOLCALL_PATTERNS = [
    re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL),
    re.compile(r"<\|tool_call\|>\s*(\[.*?\]|\{.*?\})", re.DOTALL),
]

_MODELS: dict[str, tuple] = {}


def load_model(model_id: str):
    from mlx_lm import load

    if model_id not in _MODELS:
        _MODELS[model_id] = load(model_id)
    return _MODELS[model_id]


def _strip_calls(text: str) -> str:
    out = text
    for pat in _TOOLCALL_PATTERNS:
        out = pat.sub("", out)
    return out.strip()


def _obj_to_call(one: Any) -> tuple[str, dict] | None:
    if not isinstance(one, dict):
        return None
    name = one.get("name")
    if not name:
        return None
    args = one.get("arguments", one.get("parameters", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {}
    if not isinstance(args, dict):
        args = {}
    return name, args


def _bare_json_objects(text: str) -> list[Any]:
    """Balanced-brace scan for top-level JSON objects. Weak models often emit the
    final tool call as bare JSON, not wrapped in <tool_call> tags."""
    objs: list[Any] = []
    i = 0
    while i < len(text):
        if text[i] != "{":
            i += 1
            continue
        depth = 0
        j = i
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth == 0:
            try:
                objs.append(json.loads(text[i : j + 1]))
            except json.JSONDecodeError:
                pass
            i = j + 1
        else:
            break
    return objs


def _salvage_truncated(text: str) -> Any | None:
    """Recover a tool-call object whose JSON was cut off by the token cap, by
    balancing the open braces/brackets. Weak models emit long submit calls that
    overflow; this rescues the entities gathered up to the truncation point."""
    for marker in ('{"name"', '{ "name"', '{"action"', '{ "action"'):
        start = text.find(marker)
        if start >= 0:
            break
    else:
        return None
    stack: list[str] = []
    in_str = False
    esc = False
    for ch in text[start:]:
        if esc:
            esc = False
            continue
        if ch == "\\":
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch in "{[":
            stack.append(ch)
        elif ch == "}" and stack and stack[-1] == "{":
            stack.pop()
        elif ch == "]" and stack and stack[-1] == "[":
            stack.pop()
    repaired = text[start:]
    if in_str:
        repaired += '"'
    for ch in reversed(stack):
        repaired += "}" if ch == "{" else "]"
    try:
        return json.loads(repaired)
    except json.JSONDecodeError:
        return None


def _extract_tool_calls(text: str) -> list[tuple[str, dict]]:
    calls: list[tuple[str, dict]] = []
    for pat in _TOOLCALL_PATTERNS:
        for m in pat.finditer(text):
            try:
                obj = json.loads(m.group(1))
            except json.JSONDecodeError:
                continue
            for one in obj if isinstance(obj, list) else [obj]:
                call = _obj_to_call(one)
                if call:
                    calls.append(call)
    if calls:
        return calls
    # fallback: bare JSON tool calls (no <tool_call> wrapper)
    for obj in _bare_json_objects(text):
        for one in obj if isinstance(obj, list) else [obj]:
            call = _obj_to_call(one)
            if call:
                calls.append(call)
    if calls:
        return calls
    # last resort: salvage a tool call whose JSON was truncated by the token cap
    salvaged = _salvage_truncated(text)
    if salvaged is not None:
        for one in salvaged if isinstance(salvaged, list) else [salvaged]:
            call = _obj_to_call(one)
            if call:
                calls.append(call)
    return calls


async def run_mlx_agent(
    *,
    model_id: str,
    tool_specs: list[dict],
    dispatch: Callable[[str, dict], Awaitable[str]],
    system_prompt: str,
    user_prompt: str,
    terminal: Callable[[str, dict], bool],
    max_turns: int = 40,
    seed: int = 0,
    temperature: float = 0.5,
    max_tokens: int = 2048,
) -> dict[str, Any]:
    import mlx.core as mx
    from mlx_lm import stream_generate
    from mlx_lm.models.cache import make_prompt_cache
    from mlx_lm.sample_utils import make_sampler

    mdl, tok = load_model(model_id)
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    tool_calls_log: list[dict] = []
    texts: list[str] = []

    mx.random.seed(int(seed))
    sampler = make_sampler(temperature)
    cache = make_prompt_cache(mdl)
    prev_tokens: list[int] = []
    done = False
    completion_tokens = 0
    nudges = 0
    max_nudges = 3

    for _turn in range(max_turns):
        full = list(
            tok.apply_chat_template(
                messages, add_generation_prompt=True, tools=tool_specs
            )
        )
        if prev_tokens and full[: len(prev_tokens)] == prev_tokens:
            feed = full[len(prev_tokens) :]
        else:
            cache = make_prompt_cache(mdl)
            feed = full
        if not feed:
            break

        text = ""
        gen_tokens: list[int] = []
        for gen in stream_generate(
            mdl, tok, feed, max_tokens=max_tokens, sampler=sampler, prompt_cache=cache
        ):
            text += gen.text
            gen_tokens.append(gen.token)
        prev_tokens = full + gen_tokens
        completion_tokens += len(gen_tokens)

        calls = _extract_tool_calls(text)
        content = _strip_calls(text)
        if content:
            texts.append(content)
        if not calls:
            # Weak models often answer in prose instead of emitting the final tool
            # call. Nudge them back to the tool interface a bounded number of times
            # before giving up. Applied identically to every condition.
            if done or nudges >= max_nudges:
                break
            nudges += 1
            messages.append({"role": "assistant", "content": content})
            # Neutral, machinery-agnostic loop continuation: it enforces "respond
            # with a tool call, not prose" (true of any tool-using harness) but does
            # NOT teach the step protocol or the machine structure, which is what the
            # C0/C1/C2 surfacing is meant to do.
            messages.append(
                {
                    "role": "user",
                    "content": "Respond with a tool call, not free text. Continue.",
                }
            )
            continue

        assistant_tc = [
            {
                "id": f"call_{uuid.uuid4().hex[:8]}",
                "type": "function",
                "function": {"name": n, "arguments": json.dumps(a)},
            }
            for n, a in calls
        ]
        messages.append(
            {"role": "assistant", "content": content, "tool_calls": assistant_tc}
        )
        for (name, args), tc in zip(calls, assistant_tc):
            tool_calls_log.append({"name": name, "input": args})
            result = await dispatch(name, args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "name": name,
                    "content": str(result),
                }
            )
            if terminal(name, args):
                done = True
        if done:
            break

    return {
        "tool_calls": tool_calls_log,
        "texts": texts,
        "result": {"completion_tokens": completion_tokens, "is_error": False},
    }
