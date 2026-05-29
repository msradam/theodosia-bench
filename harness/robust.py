"""Tolerate empty completions from thinking models.

tau2's orchestrator rejects any message with neither text nor tool calls and
aborts the whole batch. Reasoning models (Kimi, Qwen3.x) intermittently emit
such empties. This wraps tau2's `generate` to retry (with a temperature bump to
break determinism) and, as a last resort, inject a minimal continuation so the
run proceeds. Applied to both the agent and the user simulator, so it is
neutral across conditions A and B. `stats` records how often it fires, so an
unusable model (frequent empties) is visible rather than silently papered over.
"""

import tau2.utils.llm_utils as _llm

_orig = _llm.generate
stats = {"calls": 0, "retried": 0, "injected": 0}


def robust_generate(*args, **kwargs):
    stats["calls"] += 1
    msg = None
    for attempt in range(3):
        kw = dict(kwargs)
        if attempt > 0:
            kw["temperature"] = 0.8
            stats["retried"] += 1
        msg = _orig(*args, **kw)
        if msg.has_text_content() or msg.is_tool_call():
            return msg
    stats["injected"] += 1
    msg.content = "Let me continue helping you with your request."
    return msg


def install() -> dict:
    """Patch every module that bound `generate`."""
    import tau2.utils.llm_utils as m_utils
    import tau2.agent.llm_agent as m_agent
    import tau2.user.user_simulator as m_user

    for mod in (m_utils, m_agent, m_user):
        mod.generate = robust_generate
    for name in (
        "tau2.environment.utils.interface_agent",
        "tau2.evaluator.evaluator_nl_assertions",
    ):
        try:
            __import__(name)
            import sys

            setattr(sys.modules[name], "generate", robust_generate)
        except Exception:
            pass
    return stats
