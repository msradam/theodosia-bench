import json
import re
import glob
import yaml
import sys
from collections import defaultdict


def gt_rootcause(n):
    g = yaml.safe_load(
        open(
            glob.glob(
                f".itbench-data/ITBench-Lite/snapshots/sre/v0.2-*/Scenario-{n}/ground_truth.yaml"
            )[0]
        )
    )
    return [grp for grp in g.get("groups", []) if grp.get("root_cause")]


def hits_rootcause(entities, rc_groups):
    """kind-relaxed: a contributing entity hits if its namespace matches a root-cause group
    and one of the group's filter regexes matches the entity name."""
    cf = [
        e.get("name", "")
        for e in (entities or [])
        if e.get("contributing_factor") and e.get("name")
    ]
    for grp in rc_groups:
        ns = grp.get("namespace", "")
        filts = grp.get("filter") or [grp.get("id", "")]
        for name in cf:
            parts = name.split("/")
            ename_ns = parts[0] if len(parts) == 3 else None
            leaf = parts[-1]
            # namespace disambiguates injector (chaos-mesh) from victim (otel-demo) when the
            # filter is loose; accept bare names (a formatting slip the LLM judge forgives).
            ns_ok = (ename_ns is None) or (not ns) or (ename_ns == ns)
            for f in filts:
                try:
                    if ns_ok and re.search(f, leaf, re.I):
                        return True
                    if ns_ok and re.search(f, name, re.I):
                        return True
                except re.error:
                    if f.lower() in name.lower() and ns_ok:
                        return True
    return False


def analyze(path):
    d = json.load(open(path))
    by = defaultdict(lambda: {"A": [], "B": []})
    for r in d["runs"]:
        if r.get("status") != "ok":
            by[r["scenario"]][r["arm"]].append(None)
            continue
        rc = gt_rootcause(r["scenario"])
        by[r["scenario"]][r["arm"]].append(
            hits_rootcause(r["diagnosis"].get("entities"), rc)
        )
    print(f"{'scenario':10}{'A hits':>10}{'B hits':>10}")
    A_tot = []
    B_tot = []
    for s in sorted(by):
        a = [x for x in by[s]["A"] if x is not None]
        b = [x for x in by[s]["B"] if x is not None]
        A_tot += a
        B_tot += b
        print(f"  S{s:<8}{sum(a)}/{len(a):<8}{sum(b)}/{len(b)}")
    print(
        f"\n  ROOT-CAUSE HIT RATE  A={sum(A_tot)}/{len(A_tot)} ({100 * sum(A_tot) // max(len(A_tot), 1)}%)  B={sum(B_tot)}/{len(B_tot)} ({100 * sum(B_tot) // max(len(B_tot), 1)}%)"
    )


if __name__ == "__main__":
    analyze(sys.argv[1])
