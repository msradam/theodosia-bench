"""Aggregate report across a suite of raw/gate A/B runs.

For each model with both `<domain>_<model>_raw.json` and `_gate.json` in the
runs dir, prints per-task success counts first (the ground truth), then pass^1
and pass^k for both arms and the gate delta. pass^k is read straight from tau2's
metric. Per-task counts come first by design: near the ceiling with few trials
pass^k amplifies binomial noise (the ab5 lesson).

Usage: python harness/suite_report.py results/runs [domain]
"""

import statistics
import sys
from collections import defaultdict
from pathlib import Path

from tau2.data_model.message import ToolMessage
from tau2.data_model.simulation import Results
from tau2.metrics.agent_metrics import is_successful, pass_hat_k


def _load(path: Path):
    sims = Results.load(path).simulations
    bytask = defaultdict(list)
    tot = err = 0
    for s in sims:
        rw = s.reward_info.reward if s.reward_info else 0.0
        bytask[s.task_id].append(is_successful(rw))
        for m in s.messages:
            if isinstance(m, ToolMessage):
                tot += 1
                err += 1 if getattr(m, "error", False) else 0
    n = len(sims)
    k = max((len(v) for v in bytask.values()), default=0)
    succ = sum(sum(v) for v in bytask.values())
    p1 = succ / n if n else 0.0
    pk_vals = [pass_hat_k(len(v), sum(v), k) for v in bytask.values() if len(v) >= k]
    pk = statistics.mean(pk_vals) if pk_vals else 0.0
    return {
        "n": n,
        "k": k,
        "succ": succ,
        "p1": p1,
        "pk": pk,
        "tool_err": (err / tot if tot else 0.0),
        "bytask": bytask,
    }


def main(runs_dir: str, domain: str = "retail") -> None:
    d = Path(runs_dir)
    raws = sorted(d.glob(f"{domain}_*_raw.json"))
    print(f"\n{'=' * 78}\nSUITE AGGREGATE - domain={domain}\n{'=' * 78}")
    rows = []
    for raw in raws:
        gate = raw.with_name(raw.name.replace("_raw.json", "_gate.json"))
        if not gate.exists():
            continue
        model = raw.name[len(domain) + 1 : -len("_raw.json")]
        r, g = _load(raw), _load(gate)
        rows.append((model, r, g))
        print(f"\n### {model}   (n={r['n']}, k={r['k']})")
        print(
            f"  baseline: pass^1={r['p1']:.3f}  pass^{r['k']}={r['pk']:.3f}  "
            f"succ={r['succ']}/{r['n']}  tool_err={r['tool_err']:.0%}"
        )
        print(
            f"  gate    : pass^1={g['p1']:.3f}  pass^{g['k']}={g['pk']:.3f}  "
            f"succ={g['succ']}/{g['n']}  tool_err={g['tool_err']:.0%}"
        )
        print(
            f"  delta   : pass^1 {g['p1'] - r['p1']:+.3f}   pass^{r['k']} {g['pk'] - r['pk']:+.3f}"
        )
        tasks = sorted(set(r["bytask"]) | set(g["bytask"]), key=str)
        cells = "  ".join(
            f"{t}:{sum(r['bytask'].get(t, []))}/{sum(g['bytask'].get(t, []))}"
            for t in tasks
        )
        print(f"  per-task raw/gate (succ out of {r['k']}): {cells}")

    print(f"\n{'=' * 78}\nSUMMARY (gate uplift vs baseline capability)\n{'=' * 78}")
    print(f"{'model':<44}{'base p^1':>9}{'gate p^1':>9}{'d p^1':>7}{'d p^k':>7}")
    for model, r, g in sorted(rows, key=lambda x: x[1]["p1"]):
        print(
            f"{model:<44}{r['p1']:>9.3f}{g['p1']:>9.3f}{g['p1'] - r['p1']:>+7.3f}{g['pk'] - r['pk']:>+7.3f}"
        )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "retail")
