"""Proof of concept: the real Theodosia MCP server gating tau2's retail tools.

The agent sees only Theodosia's `step` tool. Each retail action's body calls the
real tau2 tool via `call_upstream`, so the tau2 environment DB mutates and tau2
can still score. The Burr graph enforces the procedure: an order write is not
reachable until the user is identified and the order inspected, so Theodosia
refuses a premature write with a structured invalid_transition.

This proves the integration mechanism (real server gates + delegates to tau2
tools). The full benchmark wires every retail tool and replaces tau2's
orchestrator with an agent/Theodosia driver.

Run: python harness/theodosia_retail_poc.py
"""

from __future__ import annotations

import asyncio

from burr.core import ApplicationBuilder, Condition, State, action
from fastmcp import Client

from theodosia import call_upstream, mount


class Tau2Upstream:
    """An upstream manager whose `call` runs a tau2 environment tool."""

    def __init__(self, env):
        self.env = env

    async def call(self, server: str, tool: str, args: dict):
        return self.env.use_tool(tool, **(args or {}))


@action(reads=[], writes=["identified", "log"])
async def find_user_id_by_email(state: State, email: str) -> State:
    r = await call_upstream("tau2", "find_user_id_by_email", {"email": email})
    return state.update(identified=True, log=[*state["log"], f"find_user -> {r}"])


@action(reads=["identified"], writes=["inspected", "log"])
async def get_order_details(state: State, order_id: str) -> State:
    r = await call_upstream("tau2", "get_order_details", {"order_id": order_id})
    return state.update(
        inspected=True, log=[*state["log"], f"get_order -> {str(r)[:60]}"]
    )


@action(reads=["identified", "inspected"], writes=["log"])
async def cancel_pending_order(state: State, order_id: str, reason: str) -> State:
    r = await call_upstream(
        "tau2", "cancel_pending_order", {"order_id": order_id, "reason": reason}
    )
    return state.update(log=[*state["log"], f"cancel -> {str(r)[:60]}"])


def build_retail_app():
    gated = Condition.expr("identified and inspected")
    return (
        ApplicationBuilder()
        .with_actions(
            find_user_id_by_email=find_user_id_by_email,
            get_order_details=get_order_details,
            cancel_pending_order=cancel_pending_order,
        )
        .with_transitions(
            # conditioned (gated) edges are checked before the single default edge
            ("find_user_id_by_email", "cancel_pending_order", gated),
            ("find_user_id_by_email", "get_order_details"),
            ("get_order_details", "cancel_pending_order", gated),
            ("get_order_details", "get_order_details"),
        )
        .with_state(identified=False, inspected=False, log=[])
        .with_entrypoint("find_user_id_by_email")
        .build()
    )


async def _smoke():
    from tau2.domains.retail.environment import get_environment

    env = get_environment()
    server = mount(
        build_retail_app, name="retail", upstream={"tau2": Tau2Upstream(env)}
    )

    async with Client(server) as client:

        async def step(action_name, inputs):
            r = await client.call_tool(
                "step", {"action": action_name, "inputs": inputs}
            )
            return r.data if hasattr(r, "data") else r

        # premature write before identify/inspect -> refused
        r1 = await step(
            "cancel_pending_order",
            {"order_id": "#W0000000", "reason": "no longer needed"},
        )
        print(
            "1. premature cancel:",
            "REFUSED"
            if "invalid_transition" in str(r1)
            else f"ALLOWED?! {str(r1)[:80]}",
        )

        # identify, then inspect, then the write becomes reachable
        r2 = await step(
            "find_user_id_by_email", {"email": "noah.brown7922@example.com"}
        )
        print(
            "2. find_user:",
            "ok" if "invalid_transition" not in str(r2) else f"refused {str(r2)[:80]}",
        )
        r3 = await step(
            "cancel_pending_order", {"order_id": "#W0000000", "reason": "x"}
        )
        print(
            "3. cancel after identify only:",
            "REFUSED (correct: not inspected)"
            if "invalid_transition" in str(r3)
            else "ALLOWED?!",
        )


if __name__ == "__main__":
    asyncio.run(_smoke())
