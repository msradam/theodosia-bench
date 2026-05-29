"""Domain-agnostic honest report: per-task success counts FIRST, then pass^k.

Always read the per-task counts. Near the ceiling with few trials, pass^k
amplifies binomial noise into apparent signal (see the ab5 lesson). The per-task
x/trials table is the ground truth a pass^k curve is computed from.

Usage: python harness/report.py results/runs/<run>.json
"""

import statistics
import sys
from collections import defaultdict
from pathlib import Path

from tau2.data_model.message import ToolMessage
from tau2.data_model.simulation import Results
from tau2.metrics.agent_metrics import is_successful, pass_hat_k


def main(path: str) -> None:
    r = Results.load(Path(path))
    sims = r.simulations
    if not sims:
        print(f"{path}: 0 simulations")
        return
    bytask = defaultdict(list)
    rewards = []
    tot = err = 0
    for s in sims:
        rw = s.reward_info.reward if s.reward_info else 0.0
        rewards.append(rw)
        bytask[s.task_id].append(is_successful(rw))
        for m in s.messages:
            if isinstance(m, ToolMessage):
                tot += 1
                err += 1 if getattr(m, "error", False) else 0

    n_succ = sum(sum(v) for v in bytask.values())
    print(f"{path}")
    print(
        f"sims {len(sims)} | success {n_succ}/{len(sims)} ({n_succ / len(sims):.0%}) "
        f"| avg_reward {statistics.mean(rewards):.3f} "
        f"| tool-error {err}/{tot} ({(err / tot if tot else 0):.0%})"
    )
    print("per-task successes (out of trials):")
    for t in sorted(bytask):
        v = bytask[t]
        print(f"  {sum(v)}/{len(v)}  {t[:66]}")

    maxk = min(len(v) for v in bytask.values())
    curve = {
        k: statistics.mean(
            [pass_hat_k(len(v), sum(v), k) for v in bytask.values() if len(v) >= k]
        )
        for k in range(1, maxk + 1)
    }
    print("pass^k: " + "  ".join(f"k{k}:{c:.2f}" for k, c in curve.items()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1])
