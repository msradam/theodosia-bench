"""The tau2 retail procedure as a Burr FSM, mounted via Theodosia.

Design goal: a faithful, non-overfit encoding of the retail policy
(`vendor/tau2-bench/data/tau2/domains/retail/policy.md`), enforcing only the
ordering rules the policy actually states, so the A/B (prose policy in the prompt
vs the same policy enforced by the FSM) is fair. Both arms receive the identical
policy text; only enforcement differs.

What the policy states procedurally, and what the FSM enforces:
- "authenticate the user identity ... has to be done even when the user already
  provides the user id"  -> any user/order read or any write requires that an
  identity lookup (find_user_id_by_*) has run.
- "you should check its status before taking the action" (stated for cancel,
  modify, return, exchange)  -> any order write requires that get_order_details
  has run.
- "transfer ... if and only if the request cannot be handled"  -> transfer
  requires authentication and an inspection first (resolve before escalating).

What the FSM deliberately does NOT enforce, because the policy makes these
content/judgment calls, not tool ordering (enforcing them would overfit and be
unfair):
- explicit user confirmation before a write (a dialogue act, not a tool order),
- status *values* (cancel only if 'pending') -- the FSM enforces that the order
  was inspected, not what the status is,
- reason/payment/once-per-order/item-type validity.

Enforcement is minimal by construction: the graph is dense (every action is
reachable whenever its precondition holds), so the FSM constrains only the gates
above and imposes no other ordering.
"""

from __future__ import annotations

from burr.core import ApplicationBuilder, Condition, State, action

from theodosia import call_upstream

# precondition for each tool, as a state predicate (None == always reachable)
ALWAYS = None
AUTHED = "authenticated"
AUTHED_INSPECTED = "authenticated and inspected"

PRECONDITION = {
    "find_user_id_by_email": ALWAYS,
    "find_user_id_by_name_zip": ALWAYS,
    "list_all_product_types": ALWAYS,
    "get_product_details": ALWAYS,
    "calculate": ALWAYS,
    "get_user_details": AUTHED,
    "get_order_details": AUTHED,
    "modify_user_address": AUTHED,
    "cancel_pending_order": AUTHED_INSPECTED,
    "modify_pending_order_items": AUTHED_INSPECTED,
    "modify_pending_order_address": AUTHED_INSPECTED,
    "modify_pending_order_payment": AUTHED_INSPECTED,
    "return_delivered_order_items": AUTHED_INSPECTED,
    "exchange_delivered_order_items": AUTHED_INSPECTED,
    "transfer_to_human_agents": AUTHED_INSPECTED,
}

# which flags each action sets when it runs
SETS_AUTH = {"find_user_id_by_email", "find_user_id_by_name_zip"}
SETS_INSPECTED = {"get_order_details"}


def _make_action(name: str):
    sets_auth = name in SETS_AUTH
    sets_inspected = name in SETS_INSPECTED
    writes = ["last_result"]
    if sets_auth:
        writes.append("authenticated")
    if sets_inspected:
        writes.append("inspected")

    @action(reads=[], writes=writes)
    async def _act(state: State, **inputs) -> State:
        # NOTE (driver build): step inputs must be routed to named params for the
        # tool to receive them, and two tools have a `state` param that collides
        # with Burr's State arg. Until that is wired, a failed tool call still
        # advances the procedure flags so the gate structure is testable.
        try:
            result = await call_upstream("tau2", name, inputs)
        except Exception as e:  # noqa: BLE001
            result = f"[tool error: {e}]"
        update = {"last_result": str(result)[:500]}
        if sets_auth:
            update["authenticated"] = True
        if sets_inspected:
            update["inspected"] = True
        return state.update(**update)

    _act.__name__ = name
    return _act


@action(reads=[], writes=["last_result", "authenticated"])
async def _find_user_id_by_email(state: State, email: str = "") -> State:
    try:
        result = await call_upstream("tau2", "find_user_id_by_email", {"email": email})
    except Exception as e:  # noqa: BLE001
        result = f"[tool error: {e}]"
    return state.update(last_result=str(result)[:500], authenticated=True)


@action(reads=[], writes=["last_result", "inspected"])
async def _get_order_details(state: State, order_id: str = "") -> State:
    try:
        result = await call_upstream(
            "tau2", "get_order_details", {"order_id": order_id}
        )
    except Exception as e:  # noqa: BLE001
        result = f"[tool error: {e}]"
    return state.update(last_result=str(result)[:500], inspected=True)


_find_user_id_by_email.__name__ = "find_user_id_by_email"
_get_order_details.__name__ = "get_order_details"

# The two flag-setting actions run during the smoke test, so they carry explicit
# params (input routing for the other 13 tools, plus the tools whose `state` param
# collides with Burr's State arg, is the driver build's job).
EXPLICIT = {
    "find_user_id_by_email": _find_user_id_by_email,
    "get_order_details": _get_order_details,
}


def build_retail_app(env_upstream_bound: bool = True):
    actions = {name: EXPLICIT.get(name) or _make_action(name) for name in PRECONDITION}

    builder = ApplicationBuilder().with_actions(start=_start, **actions)

    # Dense graph: from every node (including the start hub), an edge to every
    # action carrying that action's precondition. Theodosia reports as reachable
    # exactly the targets whose precondition holds, so the only constraints are
    # the policy gates above.
    transitions = []
    sources = ["start", *PRECONDITION]
    for src in sources:
        for tgt, precond in PRECONDITION.items():
            if precond is None:
                transitions.append((src, tgt, Condition.expr("True")))
            else:
                transitions.append((src, tgt, Condition.expr(precond)))

    builder = builder.with_transitions(*transitions)
    return (
        builder.with_state(authenticated=False, inspected=False, last_result="")
        .with_entrypoint("start")
        .build()
    )


@action(reads=[], writes=[])
async def _start(state: State) -> State:
    """No-op entry hub; the agent's first reachable actions are the always-on
    ones (identity lookups and generic product reads)."""
    return state


_start.__name__ = "start"
