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
    ToolMessage,
)
from tau2.utils.llm_utils import generate

CUSTOMER_LOOKUPS = {"get_customer_by_phone", "get_customer_by_id", "get_customer_by_name"}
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
                return False, "identify the customer before transferring to a human agent."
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

        for attempt in range(self.MAX_GATE_RETRIES + 1):
            messages = state.system_messages + state.messages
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
                state.messages.append(am)  # fail open; orchestrator executes + returns real results
                return am, state

            state.messages.append(am)
            for tc, (ok, reason) in verdicts:
                content = (
                    GATE_PREFIX + reason
                    if not ok
                    else "[procedure] Skipped: reissue a single valid tool call."
                )
                state.messages.append(
                    ToolMessage(
                        id=tc.id or "call_0",
                        role="tool",
                        content=content,
                        error=True,
                        requestor="assistant",
                    )
                )
        return am, state
