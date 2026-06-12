# Driving the real Theodosia server in the benchmark

The conformance result was produced with the gate logic inlined in a tau2 agent
(`harness/fsm_agent.py`), a faithful reimplementation of Theodosia's enforcement,
not the shipping MCP server. For the result to be attached to the Theodosia repo
as a whitepaper, the actual server has to be in the loop. This documents the
architecture, the proven proof of concept, and the remaining build.

## The constraint

tau2 scores by executing its own native domain tools and comparing the final
database state to a goal (see `docs/scoping-tau2.md`). Theodosia exposes a single
`step(action, inputs)` tool over an action namespace. These cannot both be the
agent's tool surface: if the agent calls `step`, tau2 never sees its native tool
calls.

## The architecture

Theodosia connects to the tau2 environment as an upstream and delegates to its
tools, so the agent talks only to Theodosia and the tau2 DB still mutates:

- The retail procedure is a Burr `Application`: one action per tau2 retail tool;
  each action body calls `call_upstream("tau2", tool, args)`, which runs
  `tau2_env.use_tool(tool, **args)`. The Burr graph encodes the policy
  (identify, then inspect, then act), so an order write is unreachable until the
  user is identified and the order inspected.
- `mount(build_retail_app, upstream={"tau2": Tau2Upstream(env)})` serves it as an
  MCP server. The agent sees only `step`; out-of-order calls are refused with a
  structured `invalid_transition` and `valid_next_actions`.
- A driver runs the agent and tau2 user simulator against the server, then scores
  the trajectory and final env state with tau2's `evaluate_simulation`. Same
  conformance and recovery metrics, now on the real server.

## Proof of concept (working)

`harness/theodosia_retail_poc.py` mounts a three-action retail FSM
(find_user_id_by_email, get_order_details, cancel_pending_order) over the tau2
retail environment and exercises it through an in-process MCP client:

1. premature `cancel_pending_order` (before identify/inspect): refused
   (invalid_transition).
2. `find_user_id_by_email`: allowed, and the real tau2 tool executes.
3. `cancel_pending_order` after identify but not inspect: refused (the gate
   requires inspection too).

This proves the load-bearing mechanism: the real Theodosia server gates the
procedure via its Burr graph and delegates to tau2's real tools.

Burr note: only one default (unconditioned) transition is allowed per source
action; gated edges carry a `Condition.expr` and are listed before the default.

## Remaining build

1. Expand the FSM to all 15 retail tools with the full policy transitions (every
   write gated behind identify; order writes also behind get_order_details;
   transfer behind identify and inspect), mirroring the rules in
   `harness/fsm_agent.py::_retail_gate`.
2. Build the driver: an agent/Theodosia `step` loop plus the tau2 user simulator,
   collecting the trajectory and final env state, scored with tau2's evaluator.
   This replaces tau2's `run_tasks` orchestrator for the Theodosia arm.
3. Re-run the conformance and recovery benchmark on the real server and confirm
   the inlined-gate numbers reproduce. Then the whitepaper can claim Theodosia,
   not a reimplementation.
