"""FSM-gated telecom agent for tau2 (condition B).

Same LLM, policy text, and tools as the baseline `llm_agent`. The only change:
proposed tool calls are checked against the telecom account procedure before
the orchestrator sees them. An out-of-procedure call is refused inside the
agent's turn with a policy-grounded reason, and the LLM is re-prompted, so the
orchestrator only ever executes legal calls. This is the procedure-enforcement
layer Theodosia delivers over MCP, inlined here because tau2 scores against its
own tool execution (the returned calls must be real tau2 tools).

Gate rules re-enforce the written policy at decision points; they carry no
task-specific or oracle knowledge:
- account write actions require the customer to be identified first
- transferring to a human requires identifying and investigating first
  (resolve before escalating), which also blocks premature bail-outs
- a payment request requires checking the bill first
- resuming a line requires checking bills first (overdue/contract guard)
"""

from typing import Optional

from tau2.agent.llm_agent import LLMAgent, LLMAgentState
from tau2.agent.base import ValidAgentInputMessage
from tau2.data_model.message import (
    AssistantMessage,
    MultiToolMessage,
    SystemMessage,
    ToolMessage,
)
from tau2.utils.llm_utils import generate

CUSTOMER_LOOKUPS = {
    "get_customer_by_phone",
    "get_customer_by_id",
    "get_customer_by_name",
}
INVESTIGATE_READS = {"get_details_by_id", "get_data_usage", "get_bills_for_customer"}
WRITE_TOOLS = {
    "suspend_line",
    "resume_line",
    "send_payment_request",
    "enable_roaming",
    "disable_roaming",
    "refuel_data",
}
TRANSFER = "transfer_to_human_agents"

GATE_PREFIX = "[procedure] Refused: "

# Instrumentation: how often the gate actually refuses. The refusals are internal
# (re-prompted within the turn) so they never reach the saved transcript; this
# counter is the only way to see the gate's firing rate.
# gated_turns = turns with >=1 refusal; recovered = those that then issued a legal
# action; failed_open = those that exhausted retries. recovery rate = recovered /
# gated_turns. The hard-refuse design's untested cost axis (vs revise/substitute).
GATE_STATS = {
    "gated_turns": 0,
    "refused_calls": 0,
    "recovered": 0,
    "failed_open": 0,
}

MACHINERY_MANUAL = """
<procedure_controller>
You are operating through a procedure controller. Some actions have
prerequisites and may be declined. A declined action is not an error and not a
dead end: the response tells you what must happen first and which actions are
available to you right now. When you see a [controller] message, perform one of
the listed permitted actions to satisfy the prerequisite, then continue toward
resolving the user's request. Work the procedure to completion rather than
handing off prematurely.
</procedure_controller>
""".strip()


class FSMTelecomAgent(LLMAgent):
    MAX_GATE_RETRIES = 4

    def _executed_tools(self, state: LLMAgentState) -> set[str]:
        name_by_id: dict[str, str] = {}
        for m in state.messages:
            if isinstance(m, AssistantMessage) and m.tool_calls:
                for tc in m.tool_calls:
                    name_by_id[tc.id] = tc.name
        done: set[str] = set()
        for m in state.messages:
            if isinstance(m, ToolMessage) and not getattr(m, "error", False):
                name = name_by_id.get(m.id)
                if name:
                    done.add(name)
        return done

    def _gate(self, tool_name: str, state: LLMAgentState) -> tuple[bool, Optional[str]]:
        done = self._executed_tools(state)
        identified = bool(done & CUSTOMER_LOOKUPS)
        investigated = bool(done & INVESTIGATE_READS)
        bills_checked = "get_bills_for_customer" in done

        if tool_name in WRITE_TOOLS and not identified:
            return False, (
                f"identify and verify the customer with get_customer_by_phone / "
                f"get_customer_by_id / get_customer_by_name before performing "
                f"account actions like {tool_name}."
            )
        if tool_name == TRANSFER:
            if not identified:
                return (
                    False,
                    "identify the customer before transferring to a human agent.",
                )
            if not investigated:
                return False, (
                    "investigate the issue first (get_details_by_id, get_data_usage, "
                    "or get_bills_for_customer) and try to resolve it; per policy, do "
                    "your best to resolve before transferring to a human agent."
                )
            return True, None
        if tool_name == "send_payment_request" and not bills_checked:
            return False, (
                "check the bill with get_bills_for_customer and confirm it is overdue "
                "before sending a payment request."
            )
        if tool_name == "resume_line" and not bills_checked:
            return False, (
                "before resuming a line, check get_bills_for_customer for unpaid "
                "overdue bills and confirm the contract end date is not in the past; "
                "you may not lift a suspension if the contract has ended."
            )
        return True, None

    def generate_next_message(
        self, message: ValidAgentInputMessage, state: LLMAgentState
    ) -> tuple[AssistantMessage, LLMAgentState]:
        if isinstance(message, MultiToolMessage):
            state.messages.extend(message.tool_messages)
        else:
            state.messages.append(message)

        refused = False  # did the gate refuse at least once this turn
        for attempt in range(self.MAX_GATE_RETRIES + 1):
            messages = state.system_messages + state.messages
            am = generate(
                model=self.llm, tools=self.tools, messages=messages, **self.llm_args
            )
            if not am.is_tool_call():
                if refused:
                    GATE_STATS["recovered"] += 1
                state.messages.append(am)
                return am, state

            verdicts = [(tc, self._gate(tc.name, state)) for tc in am.tool_calls]
            if all(ok for _, (ok, _) in verdicts):
                if refused:
                    GATE_STATS["recovered"] += 1  # reissued a legal call after refusal
                state.messages.append(am)
                return am, state

            if not refused:
                GATE_STATS["gated_turns"] += 1
            refused = True
            GATE_STATS["refused_calls"] += sum(1 for _, (ok, _) in verdicts if not ok)

            if attempt == self.MAX_GATE_RETRIES:
                GATE_STATS["failed_open"] += 1  # exhausted retries without recovering
                state.messages.append(
                    am
                )  # fail open; orchestrator executes + returns real results
                return am, state

            state.messages.append(am)
            for tc, (ok, reason) in verdicts:
                state.messages.append(
                    ToolMessage(
                        id=tc.id or "call_0",
                        role="tool",
                        content=self._refusal_message(ok, reason, state),
                        error=True,
                        requestor="assistant",
                    )
                )
        return am, state

    def _refusal_message(self, ok: bool, reason: Optional[str], state) -> str:
        if ok:
            return "[procedure] Skipped: another call was refused; reissue a single valid tool call."
        return GATE_PREFIX + reason


class FSMTelecomAgentLegible(FSMTelecomAgent):
    """Condition B2: same gate, but the machinery is made legible to the model.

    Adds a task-agnostic operating manual to the system prompt and includes the
    currently-permitted actions in every refusal, mirroring Theodosia's
    valid_next_actions. Tests whether the FSM's value comes from legibility, not
    just enforcement.
    """

    @property
    def system_prompt(self) -> str:
        return super().system_prompt + "\n\n" + MACHINERY_MANUAL

    def _permitted_now(self, state) -> list[str]:
        return [t.name for t in self.tools if self._gate(t.name, state)[0]]

    def _refusal_message(self, ok: bool, reason: Optional[str], state) -> str:
        if ok:
            return "[controller] Skipped: reissue a single valid tool call."
        permitted = ", ".join(self._permitted_now(state))
        return (
            f"[controller] Declined: {reason} Permitted now: {permitted}. "
            f"Do one of these, then continue."
        )


# Per-phase prompts: StateFlow-style focused instruction per state. Procedural
# only (what KIND of step this phase is), derived from the policy's own ordering
# ("identify first", "check before acting"). No task-specific answers, and the
# full policy still sits in the base system prompt, so this adds focus, not
# information, keeping the A/B confound controlled.
PHASE_PROMPTS = {
    "IDENTIFY": "PHASE 1/4 - IDENTIFY. Before anything else, verify the customer's identity (get_customer_by_phone, get_customer_by_id, or get_customer_by_name; name lookup requires date of birth). Do not take account actions or transfer yet.",
    "ASSESS": "PHASE 2/4 - ASSESS. The customer is identified. Gather the account/line state relevant to their issue (get_details_by_id, get_data_usage, get_bills_for_customer) before acting.",
    "RESOLVE": "PHASE 3/4 - RESOLVE. You have what you need. Take the account action that resolves the user's issue per the policy. If the policy says it cannot be resolved, transfer to a human. Do not end the conversation without acting.",
    "CONFIRM": "PHASE 4/4 - CONFIRM. The action is done. Verify it succeeded and confirm the outcome to the user.",
}


class FSMStateFlowAgent(FSMTelecomAgent):
    """Condition B3: StateFlow-style per-phase prompting on top of the gate.

    Each turn, the agent's current phase is derived from what it has executed,
    and the focused prompt for that phase is injected. Same gate, same open
    toolset as B1; the added lever is the per-state prompting that the surveyed
    uplift papers rely on but our prior arms omitted.
    """

    def _phase(self, state) -> str:
        done = self._executed_tools(state)
        if not (done & CUSTOMER_LOOKUPS):
            return "IDENTIFY"
        if not (done & INVESTIGATE_READS) and not (done & WRITE_TOOLS):
            return "ASSESS"
        if not (done & WRITE_TOOLS):
            return "RESOLVE"
        return "CONFIRM"

    _PHASE_PROMPTS = PHASE_PROMPTS

    def generate_next_message(self, message, state):
        if isinstance(message, MultiToolMessage):
            state.messages.extend(message.tool_messages)
        else:
            state.messages.append(message)

        for attempt in range(self.MAX_GATE_RETRIES + 1):
            # Merge the phase prompt INTO the single system message; a second
            # system message is rejected by some OpenAI-compatible endpoints.
            phase_text = self._PHASE_PROMPTS[self._phase(state)]
            sys_content = "\n\n".join(
                [m.content for m in state.system_messages] + [phase_text]
            )
            messages = [
                SystemMessage(role="system", content=sys_content)
            ] + state.messages
            am = generate(
                model=self.llm, tools=self.tools, messages=messages, **self.llm_args
            )
            if not am.is_tool_call():
                state.messages.append(am)
                return am, state
            verdicts = [(tc, self._gate(tc.name, state)) for tc in am.tool_calls]
            if all(ok for _, (ok, _) in verdicts):
                state.messages.append(am)
                return am, state
            if attempt == self.MAX_GATE_RETRIES:
                state.messages.append(am)
                return am, state
            state.messages.append(am)
            for tc, (ok, reason) in verdicts:
                state.messages.append(
                    ToolMessage(
                        id=tc.id or "call_0",
                        role="tool",
                        content=self._refusal_message(ok, reason, state),
                        error=True,
                        requestor="assistant",
                    )
                )
        return am, state


# ---------------------------------------------------------------------------
# Retail domain
# ---------------------------------------------------------------------------
RETAIL_AUTH = {"find_user_id_by_name_zip", "find_user_id_by_email", "get_user_details"}
RETAIL_INSPECT = {
    "get_order_details",
    "get_product_details",
    "get_user_details",
    "list_all_product_types",
}
RETAIL_WRITES = {
    "cancel_pending_order",
    "modify_pending_order_address",
    "modify_pending_order_items",
    "modify_pending_order_payment",
    "modify_user_address",
    "return_delivered_order_items",
    "exchange_delivered_order_items",
}
RETAIL_ORDER_WRITES = RETAIL_WRITES - {"modify_user_address"}

RETAIL_PHASE_PROMPTS = {
    "IDENTIFY": "PHASE 1/3 - IDENTIFY. Locate and verify the user (find_user_id_by_email, find_user_id_by_name_zip, or get_user_details) before any order or account action.",
    "INSPECT": "PHASE 2/3 - INSPECT. Look up the relevant order with get_order_details and check its status before acting (cancel/modify require status 'pending'; return/exchange require 'delivered'). Gather product details if a change is involved.",
    "ACT": "PHASE 3/3 - ACT. Confirm the order id and the exact details with the user, THEN perform the action. Cancel/modify/return/exchange can each be done only once per order, so make sure everything is confirmed first.",
    "DONE": "DONE. The action is complete. Verify and confirm the outcome to the user.",
}


def _retail_gate(tool_name, done):
    authed = bool(done & RETAIL_AUTH)
    inspected_order = "get_order_details" in done
    if tool_name in RETAIL_WRITES and not authed:
        return (
            False,
            "locate and verify the user first (find_user_id_by_email / find_user_id_by_name_zip / get_user_details) before any order or account change.",
        )
    if tool_name in RETAIL_ORDER_WRITES and not inspected_order:
        return (
            False,
            "check the order with get_order_details and confirm its status before acting (cancel/modify require 'pending'; return/exchange require 'delivered').",
        )
    if tool_name == "transfer_to_human_agents":
        if not authed:
            return False, "locate the user first before transferring."
        if not (done & RETAIL_INSPECT):
            return (
                False,
                "inspect the relevant order/account before transferring; try to resolve first.",
            )
        return True, None
    return True, None


class RetailGateAgent(FSMTelecomAgent):
    """Retail B1: gate only (authenticate first, inspect order before acting on
    it, no premature transfer), terse refusals, open toolset."""

    def _gate(self, tool_name, state):
        return _retail_gate(tool_name, self._executed_tools(state))


class RetailStateFlowAgent(FSMStateFlowAgent):
    """Retail B3: retail gate + StateFlow per-phase prompts."""

    _PHASE_PROMPTS = RETAIL_PHASE_PROMPTS

    def _gate(self, tool_name, state):
        return _retail_gate(tool_name, self._executed_tools(state))

    def _phase(self, state):
        done = self._executed_tools(state)
        if not (done & RETAIL_AUTH):
            return "IDENTIFY"
        if "get_order_details" not in done and not (done & RETAIL_WRITES):
            return "INSPECT"
        if not (done & RETAIL_WRITES):
            return "ACT"
        return "DONE"
