"""Aggregate ITBench's own evaluator output into an A/B comparison.

Reads the per-criterion result files written by ITBench's unmodified
`python -m itbench_evaluations` CLI (one file per arm per criterion) and prints
the arm A (raw) vs arm B (gated) table under ITBench's LLM-judge scoring. No metric
is recomputed here; values come straight from the evaluator's `statistics.overall`
and per-trial `raw_results`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

CRITS = [
    "ROOT_CAUSE_ENTITY",
    "PROPAGATION_CHAIN",
    "ROOT_CAUSE_REASONING",
    "FAULT_LOCALIZATION",
]
HEADLINE = [
    "root_cause_entity_f1",
    "root_cause_entity_precision",
    "root_cause_entity_recall",
    "propagation_chain",
    "root_cause_reasoning",
    "fault_localization_component_identification",
]


def overall(path: Path) -> dict:
    if not path.exists():
        return {}
    d = json.load(open(path))
    return d.get("statistics", {}).get("overall", {})


def per_trial_entity_f1(path: Path) -> dict[str, list[float]]:
    """incident_id -> list of root_cause_entity f1 per trial (for pass^k)."""
    out: dict[str, list[float]] = {}
    if not path.exists():
        return out
    d = json.load(open(path))
    for r in d.get("raw_results", []):
        f1 = r.get("scores", {}).get("root_cause_entity", {}).get("calculation_f1")
        if f1 is not None:
            out.setdefault(str(r.get("incident_id")), []).append(float(f1))
    return out


def main(prefix: str = "/tmp/ev") -> None:
    means: dict[str, dict[str, float]] = {"A": {}, "B": {}}
    for arm in ("A", "B"):
        for crit in CRITS:
            ov = overall(Path(f"{prefix}_{arm}_{crit}.json"))
            for metric, stat in ov.items():
                if isinstance(stat, dict) and "mean" in stat:
                    means[arm][metric] = stat["mean"]

    print(f"{'metric':<44}{'A (raw)':>10}{'B (gated)':>12}{'delta':>9}")
    print("-" * 75)
    for m in HEADLINE:
        a = means["A"].get(m)
        b = means["B"].get(m)
        if a is None and b is None:
            continue
        astr = f"{a:.3f}" if a is not None else "n/a"
        bstr = f"{b:.3f}" if b is not None else "n/a"
        dstr = f"{b - a:+.3f}" if (a is not None and b is not None) else ""
        print(f"{m:<44}{astr:>10}{bstr:>12}{dstr:>9}")

    pa = per_trial_entity_f1(Path(f"{prefix}_A_ROOT_CAUSE_ENTITY.json"))
    pb = per_trial_entity_f1(Path(f"{prefix}_B_ROOT_CAUSE_ENTITY.json"))

    def passk(p: dict[str, list[float]]) -> str:
        if not p:
            return "n/a"
        cons = sum(1 for ts in p.values() if ts and all(t >= 0.999 for t in ts))
        return f"{cons}/{len(p)}"

    print("-" * 75)
    print(f"{'rc_entity pass^k (all trials F1=1.0)':<44}{passk(pa):>10}{passk(pb):>12}")
    print("\nper-incident rc_entity F1 (trials):")
    for inc in sorted(set(pa) | set(pb), key=lambda x: int(x)):
        print(f"  Scenario-{inc:<4} A={pa.get(inc, [])}  B={pb.get(inc, [])}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ev")
