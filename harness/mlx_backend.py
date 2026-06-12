"""In-process MLX backend for tau2.

mlx_lm.server (0.31.3) ignores the per-request seed: requests differing only in
`seed` return byte-identical output, verified up to temperature 2.0. tau2 varies
that seed per trial to make the k trials independent, so a seed-blind server
collapses pass^k to pass^1 by construction. The mlx_lm *library* honors
`mx.random.seed`, so we drive it in-process instead of over HTTP.

`install()` rebinds `tau2.utils.llm_utils.completion`. tau2's `generate()` looks
up that module global at call time, so both the agent and the user simulator
route through here (and it composes with robust.py, which wraps `generate`).
Non-MLX models (e.g. a hosted user-simulator) fall through to the original
litellm.completion, so a local-agent / cloud-sim split still works.
"""

from __future__ import annotations

import json
import os
import re
import uuid

import mlx.core as mx
from mlx_lm import load, stream_generate
from mlx_lm.models.cache import LRUPromptCache, make_prompt_cache
from mlx_lm.sample_utils import make_sampler

import tau2.utils.llm_utils as _llm
from litellm.main import ModelResponse, Usage
from litellm.types.utils import (
    ChatCompletionMessageToolCall,
    Choices,
    Function,
    Message,
)

_orig_completion = _llm.completion
_MODELS: dict[str, tuple] = {}
_CACHES: dict[str, LRUPromptCache] = {}

DEFAULT_TEMPERATURE = 0.7
DEFAULT_MAX_TOKENS = 1024

# Tool-call wire formats. Qwen2.5/Qwen3/Hermes/Granite-3 emit
# <tool_call>{json}</tool_call>. Add a family's pattern only after a tool-floor
# smoke confirms that family parses cleanly.
_TOOLCALL_PATTERNS = [
    re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL),
]


def _is_mlx(model: str) -> bool:
    return "mlx-community" in model or model.startswith("mlx/")


def _model_id(model: str) -> str:
    for prefix in ("openai/", "mlx/"):
        if model.startswith(prefix):
            return model[len(prefix) :]
    return model


def _get(model_id: str):
    if model_id not in _MODELS:
        _MODELS[model_id] = load(model_id)
    return _MODELS[model_id]


def _cache_for(model_id: str) -> LRUPromptCache:
    # Reuse KV across conversation turns; without this every turn re-prefills the
    # whole growing context (O(n^2), ~5x slower). The LRU matches the longest
    # cached prefix, so interleaved agent/sim/task conversations each stay warm.
    # Cap memory via env for larger models on tight RAM (14B on 16GB OOMs at the
    # default cap because two long agent+sim KV caches plus the 8.4GB weights
    # exceed unified memory). MLX_CACHE_MAX_BYTES / MLX_CACHE_MAX_SIZE tune it.
    if model_id not in _CACHES:
        max_bytes = int(os.environ.get("MLX_CACHE_MAX_BYTES", str(2_500_000_000)))
        max_size = int(os.environ.get("MLX_CACHE_MAX_SIZE", "6"))
        _CACHES[model_id] = LRUPromptCache(max_size=max_size, max_bytes=max_bytes)
    return _CACHES[model_id]


def _extract_tool_calls(text: str) -> tuple[str | None, list[tuple[str, dict]]]:
    calls: list[tuple[str, dict]] = []
    stripped = text
    for pat in _TOOLCALL_PATTERNS:
        for m in pat.finditer(text):
            try:
                obj = json.loads(m.group(1))
            except json.JSONDecodeError:
                continue
            name = obj.get("name")
            if name is None:
                continue
            args = obj.get("arguments", obj.get("parameters", {}))
            # Some models emit arguments as a JSON-encoded string rather than a
            # nested object; normalize to a dict so the re-encode round-trips
            # back to a dict in tau2's ToolCall (which json.loads the string).
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if not isinstance(args, dict):
                args = {}
            calls.append((name, args))
        stripped = pat.sub("", stripped)
    return (stripped.strip() or None), calls


def mlx_completion(model, messages, tools=None, tool_choice=None, **kwargs):
    if not _is_mlx(model):
        return _orig_completion(
            model=model,
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            **kwargs,
        )

    model_id = _model_id(model)
    mdl, tok = _get(model_id)

    temperature = float(kwargs.get("temperature", DEFAULT_TEMPERATURE))
    max_tokens = int(kwargs.get("max_tokens") or DEFAULT_MAX_TOKENS)

    prompt = list(
        tok.apply_chat_template(messages, add_generation_prompt=True, tools=tools)
    )
    lru = _cache_for(model_id)
    cache, rest = lru.fetch_nearest_cache(model_id, prompt)
    if cache is None:
        cache = make_prompt_cache(mdl)
        rest = prompt

    seed = kwargs.get("seed")
    if seed is not None:
        mx.random.seed(int(seed))
    sampler = make_sampler(temperature)

    text = ""
    gen_tokens: list[int] = []
    last = None
    for gen in stream_generate(
        mdl, tok, rest, max_tokens=max_tokens, sampler=sampler, prompt_cache=cache
    ):
        text += gen.text
        gen_tokens.append(gen.token)
        last = gen
    try:
        lru.insert_cache(model_id, prompt + gen_tokens, cache)
    except Exception:  # caching is an optimization; never fail a generation over it
        pass

    content, raw_calls = _extract_tool_calls(text)
    tool_calls = [
        ChatCompletionMessageToolCall(
            id=f"call_{uuid.uuid4().hex[:24]}",
            function=Function(name=name, arguments=json.dumps(args)),
            type="function",
        )
        for name, args in raw_calls
    ] or None

    message = Message(role="assistant", content=content, tool_calls=tool_calls)
    finish = "tool_calls" if tool_calls else (last.finish_reason if last else "stop")
    p_tok = len(prompt)
    c_tok = len(gen_tokens)
    return ModelResponse(
        id=f"mlx-{uuid.uuid4().hex[:12]}",
        choices=[Choices(finish_reason=finish, index=0, message=message)],
        model=_model_id(model),
        usage=Usage(
            prompt_tokens=p_tok, completion_tokens=c_tok, total_tokens=p_tok + c_tok
        ),
    )


def install():
    _llm.completion = mlx_completion
    return mlx_completion
