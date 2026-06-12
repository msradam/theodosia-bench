"""Smoke test for fsm/retail.py: confirm the FSM enforces exactly the policy's
ordering gates, no more (overfit) and no less (no enforcement).

Reachability is read from each step's `valid_next_actions` (the set of actions
allowed in the current state), so a single linear walk through the phases checks
the whole gate structure:
- start: only always-on actions (identity lookups, generic product reads).
- after auth: + user/order reads and modify_user_address; order writes still out.
- after auth + get_order_details: + the six order writes and transfer.

Run: python harness/retail_fsm_smoke.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from fastmcp import Client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsm.retail import build_retail_app  # noqa: E402
from theodosia import mount  # noqa: E402

ALWAYS = {
    "find_user_id_by_email",
    "find_user_id_by_name_zip",
    "list_all_product_types",
    "get_product_details",
    "calculate",
}
AUTH_ADDS = {"get_user_details", "get_order_details", "modify_user_address"}
INSPECT_ADDS = {
    "cancel_pending_order",
    "modify_pending_order_items",
    "modify_pending_order_address",
    "modify_pending_order_payment",
    "return_delivered_order_items",
    "exchange_delivered_order_items",
    "transfer_to_human_agents",
}


class Tau2Upstream:
    def __init__(self, env):
        self.env = env

    async def call(self, server: str, tool: str, args: dict):
        return self.env.use_tool(tool, **(args or {}))


def _vna(data) -> set:
    v = getattr(data, "valid_next_actions", None)
    if v is None and isinstance(data, dict):
        v = data.get("valid_next_actions")
    return set(v or [])


async def main() -> None:
    from tau2.domains.retail.environment import get_environment

    env = get_environment()
    server = mount(
        build_retail_app, name="retail", upstream={"tau2": Tau2Upstream(env)}
    )
    failures = []

    def check(label, got, want):
        ok = got == want
        print(f"  [{'OK ' if ok else 'XX '}] {label}")
        if not ok:
            print(
                f"        missing: {sorted(want - got)}  unexpected: {sorted(got - want)}"
            )
            failures.append(label)

    async with Client(server) as client:

        async def step(action, inputs=None):
            r = await client.call_tool(
                "step", {"action": action, "inputs": inputs or {}}
            )
            return r.data if hasattr(r, "data") else r

        r = await step("start")
        check("start: only always-on reachable", _vna(r), ALWAYS)

        r = await step("find_user_id_by_email", {"email": "x@example.com"})
        check(
            "after auth: + user/order reads and user write, no order writes",
            _vna(r),
            ALWAYS | AUTH_ADDS,
        )

        r = await step("get_order_details", {"order_id": "#W0"})
        check(
            "after inspect: + order writes and transfer",
            _vna(r),
            ALWAYS | AUTH_ADDS | INSPECT_ADDS,
        )

    print(
        f"\n{'ALL GATES FAIR' if not failures else 'FAILURES: ' + ', '.join(failures)}"
    )
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    asyncio.run(main())
