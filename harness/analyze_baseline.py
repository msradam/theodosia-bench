"""Classify tau2 telecom baseline failures by shape.

Separates failures the FSM-gating hypothesis targets (the agent skipped or
botched a required procedural action, ran out of steps, or bailed) from
failures it does not address (the agent followed the procedure but produced a
wrong outcome). Also reports pass^k decay, the headline metric of the study.

Classification is conservative: it only labels a failure procedure-shaped when
there is evidence (a failed assistant action check, a max-steps termination).
Telecom tech-support tasks are dual-control (the fix is a user-device action;
the agent diagnoses and instructs), so "agent took no write action" is NOT
treated as a procedure failure there; those land in an ambiguous bucket that
needs a transcript read.

Usage: python harness/analyze_baseline.py results/runs/<run>.json
"""

import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from tau2.data_model.message import AssistantMessage
from tau2.data_model.simulation import Results, TerminationReason
from tau2.metrics.agent_metrics import is_successful, pass_hat_k

# Agent-side state-changing tools in the telecom domain (from the tool inventory).
# transfer_to_human_agents is escalation, not a fix.
TELECOM_WRITE_ACTIONS = {
    "suspend_line",
    "resume_line",
    "send_payment_request",
    "enable_roaming",
    "disable_roaming",
    "refuel_data",
}


def reward_of(sim) -> float:
    return sim.reward_info.reward if sim.reward_info else 0.0


def assistant_tool_calls(sim):
    names = []
    for m in sim.messages:
        if isinstance(m, AssistantMessage) and m.tool_calls:
            names += [tc.name for tc in m.tool_calls]
    return names


def missed_required_action(sim) -> bool:
    acs = (sim.reward_info.action_checks if sim.reward_info else None) or []
    return any(
        not ac.action_match and getattr(ac.action, "requestor", None) == "assistant"
        for ac in acs
    )


def classify(sim) -> str:
    if is_successful(reward_of(sim)):
        return "success"
    if missed_required_action(sim):
        return "proc_missed_action"
    if sim.termination_reason == TerminationReason.MAX_STEPS:
        return "proc_trailed_off"
    if not (set(assistant_tool_calls(sim)) & TELECOM_WRITE_ACTIONS):
        return "ambiguous_no_write"
    return "content_acted_wrong"


def pass_hat_k_curve(sims):
    by_task = defaultdict(list)
    for s in sims:
        by_task[s.task_id].append(is_successful(reward_of(s)))
    if not by_task:
        return {}, 0
    max_k = min(len(v) for v in by_task.values())
    return (
        {
            k: statistics.mean(
                [pass_hat_k(len(v), sum(v), k) for v in by_task.values() if len(v) >= k]
            )
            for k in range(1, max_k + 1)
        },
        max_k,
    )


LABELS = {
    "proc_missed_action": "procedure: skipped/botched a required action (provable)",
    "proc_trailed_off": "procedure: ran out of steps (trail-off)",
    "ambiguous_no_write": "ambiguous: no agent write action (dual-control; read transcript)",
    "content_acted_wrong": "content: acted, wrong outcome/values (not FSM-addressable)",
}


def main(path: str) -> None:
    results = Results.load(Path(path))
    sims = results.simulations

    print("# tau2 telecom baseline failure-mode report")
    print(f"results : {path}")
    print(f"sims    : {len(sims)} over {len({s.task_id for s in sims})} tasks")
    print()

    rewards = [reward_of(s) for s in sims]
    print(f"avg_reward : {statistics.mean(rewards):.3f}")
    curve, max_k = pass_hat_k_curve(sims)
    if curve:
        print("pass^k     : " + "  ".join(f"k={k}:{v:.2f}" for k, v in curve.items()))
        if max_k >= 2:
            print(f"decay      : pass^1 - pass^{max_k} = {curve[1] - curve[max_k]:+.2f}")
    print()

    cats = Counter(classify(s) for s in sims)
    nfail = sum(v for k, v in cats.items() if k != "success")
    print(f"success    : {cats['success']}/{len(sims)}")
    print(f"failures   : {nfail}")
    for key in ("proc_missed_action", "proc_trailed_off", "ambiguous_no_write", "content_acted_wrong"):
        print(f"  {cats[key]:3d}  {LABELS[key]}")

    proc_floor = cats["proc_missed_action"] + cats["proc_trailed_off"]
    print()
    print(f"procedure-shaped FLOOR (provable): {proc_floor}/{nfail} = {proc_floor / nfail:.0%} of failures")
    print(f"ambiguous (likely mix of premature-transfer and misdiagnosis): {cats['ambiguous_no_write']}")
    print(f"content-shaped (not FSM-addressable): {cats['content_acted_wrong']}")

    missed = Counter()
    for s in sims:
        if classify(s) == "proc_missed_action":
            acs = (s.reward_info.action_checks if s.reward_info else None) or []
            for ac in acs:
                if not ac.action_match and getattr(ac.action, "requestor", None) == "assistant":
                    missed[ac.action.name] += 1
    if missed:
        print("\nmost-skipped required actions (these are the FSM gate targets):")
        for name, n in missed.most_common(8):
            print(f"  {name:24s} {n}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1])
