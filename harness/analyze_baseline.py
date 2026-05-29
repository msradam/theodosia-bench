"""Classify tau2 baseline failures by shape.

Splits failures into procedure-shaped (ran out of steps, errored out, or never
delivered a user-facing answer; the failure an FSM gate addresses) and
content-shaped (delivered an answer that was wrong; an FSM does not help). Also
reports pass^k decay, which is the headline metric of the study.

Usage: python harness/analyze_baseline.py results/runs/<run>.json
"""

import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from tau2.data_model.message import AssistantMessage
from tau2.data_model.simulation import Results, TerminationReason
from tau2.metrics.agent_metrics import is_successful, pass_hat_k

PROCEDURE_TERMINATIONS = {
    TerminationReason.MAX_STEPS,
    TerminationReason.TOO_MANY_ERRORS,
}


def reward_of(sim) -> float:
    return sim.reward_info.reward if sim.reward_info else 0.0


def last_assistant(sim):
    for m in reversed(sim.messages):
        if isinstance(m, AssistantMessage):
            return m
    return None


def delivered_answer(sim) -> bool:
    fa = last_assistant(sim)
    return bool(fa and fa.has_text_content() and not fa.is_tool_call())


def classify(sim) -> str:
    if is_successful(reward_of(sim)):
        return "success"
    if sim.termination_reason in PROCEDURE_TERMINATIONS or not delivered_answer(sim):
        return "fail_procedure"
    return "fail_content"


def pass_hat_k_curve(sims):
    by_task = defaultdict(list)
    for s in sims:
        by_task[s.task_id].append(is_successful(reward_of(s)))
    if not by_task:
        return {}, 0
    max_k = min(len(v) for v in by_task.values())
    curve = {}
    for k in range(1, max_k + 1):
        vals = [pass_hat_k(len(v), sum(v), k) for v in by_task.values() if len(v) >= k]
        curve[k] = statistics.mean(vals) if vals else 0.0
    return curve, max_k


def main(path: str) -> None:
    results = Results.load(Path(path))
    sims = results.simulations
    info = getattr(results, "info", None)

    print(f"# tau2 baseline failure-mode report")
    print(f"results : {path}")
    if info is not None:
        agent = getattr(info, "agent_info", None)
        env = getattr(info, "environment_info", None) or getattr(info, "run_config", None)
        if agent is not None:
            print(f"agent   : {getattr(agent, 'implementation', '?')} / {getattr(agent, 'llm', '?')}")
        print(f"git     : {getattr(info, 'git_commit', getattr(getattr(info,'run_config',None),'git_commit','?'))}")
    print(f"sims    : {len(sims)} over {len({s.task_id for s in sims})} tasks")
    print()

    rewards = [reward_of(s) for s in sims]
    print(f"avg_reward    : {statistics.mean(rewards):.3f}" if rewards else "avg_reward    : n/a")
    curve, max_k = pass_hat_k_curve(sims)
    if curve:
        print("pass^k        : " + "  ".join(f"k={k}:{v:.2f}" for k, v in curve.items()))
        if max_k >= 2:
            drop = curve[1] - curve[max_k]
            print(f"pass^1 - pass^{max_k}: {drop:+.2f}   (the decay an FSM aims to flatten)")
    print()

    terms = Counter(s.termination_reason for s in sims)
    print("termination reasons:")
    for reason, n in terms.most_common():
        print(f"  {str(reason):28s} {n:3d}  ({n / len(sims):.0%})")
    print()

    buckets = Counter(classify(s) for s in sims)
    nfail = buckets["fail_procedure"] + buckets["fail_content"]
    print("failure shape (heuristic; confirm against transcripts):")
    print(f"  success         {buckets['success']:3d}")
    print(f"  fail_procedure  {buckets['fail_procedure']:3d}  <- FSM-addressable (trailed off / out of steps / no answer)")
    print(f"  fail_content    {buckets['fail_content']:3d}  <- not FSM-addressable (answered, but wrong)")
    if nfail:
        share = buckets["fail_procedure"] / nfail
        print(f"\n  procedure-shaped share of failures: {share:.0%}")
        print("  (high share => the FSM-gating hypothesis applies here; build the FSM)")
        print("  (low share  => failures are content/reasoning; FSM will not help)")

    print("\nexample procedure-shaped failures (eyeball these transcripts):")
    shown = 0
    for s in sims:
        if classify(s) == "fail_procedure" and shown < 5:
            fa = last_assistant(s)
            tail = (fa.content or "")[:90].replace("\n", " ") if (fa and fa.content) else "<no text; ended on a tool call>"
            print(f"  task={s.task_id} trial={s.trial} term={str(s.termination_reason)} reward={reward_of(s):.2f}")
            print(f"      last assistant text: {tail}")
            shown += 1
    if not shown:
        print("  (none)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1])
