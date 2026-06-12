"""Noise-vs-effect report for the replication grind.

For each model, loads the raw arms (several seeds) and the gate arms (several
seeds). The spread across raw seeds is the run-to-run noise floor. The gate
effect is only credible if the gate arms sit clearly outside that spread. Prints
pass^1 and pass^k per seed, the raw range, the gate range, and a verdict.

Usage: python harness/grind_report.py results/runs [domain]
"""

import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from tau2.data_model.simulation import Results
from tau2.metrics.agent_metrics import is_successful, pass_hat_k


def _metrics(path: Path):
    sims = Results.load(path).simulations
    bytask = defaultdict(list)
    for s in sims:
        rw = s.reward_info.reward if s.reward_info else 0.0
        bytask[s.task_id].append(is_successful(rw))
    n = len(sims)
    k = max((len(v) for v in bytask.values()), default=0)
    p1 = sum(sum(v) for v in bytask.values()) / n if n else 0.0
    pk_vals = [pass_hat_k(len(v), sum(v), k) for v in bytask.values() if len(v) >= k]
    pk = statistics.mean(pk_vals) if pk_vals else 0.0
    return n, k, p1, pk


def main(runs_dir: str, domain: str = "retail") -> None:
    d = Path(runs_dir)
    # grind_<slug>_<arm><seed>.json
    pat = re.compile(r"grind_(?P<slug>.+?)_(?P<arm>raw|gate)(?P<seed>\d+)\.json$")
    models = defaultdict(lambda: {"raw": [], "gate": []})
    for f in sorted(d.glob("grind_*.json")):
        m = pat.search(f.name)
        if not m:
            continue
        n, k, p1, pk = _metrics(f)
        models[m["slug"]][m["arm"]].append((int(m["seed"]), p1, pk))

    for slug, arms in models.items():
        print(f"\n{'=' * 72}\n{slug}\n{'=' * 72}")
        for arm in ("raw", "gate"):
            for seed, p1, pk in sorted(arms[arm]):
                print(f"  {arm:<4} seed={seed:<5} pass^1={p1:.3f}  pass^k={pk:.3f}")
        if not arms["raw"] or not arms["gate"]:
            print("  (incomplete: need both raw and gate arms)")
            continue
        raw1 = [p1 for _, p1, _ in arms["raw"]]
        gate1 = [p1 for _, p1, _ in arms["gate"]]
        rawk = [pk for _, _, pk in arms["raw"]]
        gatek = [pk for _, _, pk in arms["gate"]]
        noise1 = max(raw1) - min(raw1)
        noisek = max(rawk) - min(rawk)
        eff1 = statistics.mean(gate1) - statistics.mean(raw1)
        effk = statistics.mean(gatek) - statistics.mean(rawk)
        sep1 = min(gate1) > max(raw1)
        print(f"  noise floor (raw range): pass^1 {noise1:.3f}  pass^k {noisek:.3f}")
        print(f"  gate effect (mean diff): pass^1 {eff1:+.3f}  pass^k {effk:+.3f}")
        print(
            f"  verdict: gate pass^1 {'clears' if sep1 else 'WITHIN'} the raw noise band "
            f"(effect {eff1:+.3f} vs noise {noise1:.3f})"
        )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "retail")
