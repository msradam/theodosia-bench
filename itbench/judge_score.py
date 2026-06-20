"""Score a run JSON with ITBench's own evaluator, robustly.

Extracts each run's diagnosis from a results JSON (e.g. results/full35.json) into ITBench's
expected layout, runs ITBench's UNMODIFIED `python -m itbench_evaluations` CLI per
criterion, and falls back to per-scenario invocation for any criterion where ITBench's
aggregator crashes on a non-numeric judge score (a known upstream np.mean bug). Per-trial
judge scores are ITBench's; only the final mean is recomputed here, by reading the raw
per-trial results ITBench wrote.

Usage:
  envchain ai python -m itbench.judge_score --runs results/full35.json --out results/judge_full35
Env: JUDGE_BASE_URL, JUDGE_API_KEY, JUDGE_MODEL must be set (Anthropic OpenAI-compat works).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .tools import normalize_entities

REPO = Path(__file__).resolve().parent.parent
SNAP = next((REPO / ".itbench-data/ITBench-Lite/snapshots/sre").glob("v0.2-*"))
EVAL_DIR = REPO / "vendor/ITBench-Agent/ITBench-Evaluations"
EVAL_PY = EVAL_DIR / ".venv/bin/python"
CRITERIA = [
    "ROOT_CAUSE_ENTITY",
    "PROPAGATION_CHAIN",
    "ROOT_CAUSE_REASONING",
    "FAULT_LOCALIZATION",
]
HEADLINE = {
    "ROOT_CAUSE_ENTITY": "root_cause_entity_f1",
    "PROPAGATION_CHAIN": "propagation_chain",
    "ROOT_CAUSE_REASONING": "root_cause_reasoning",
    "FAULT_LOCALIZATION": "fault_localization_component_identification",
}
TRIAL_KEY = {
    "ROOT_CAUSE_ENTITY": ("root_cause_entity", "calculation_f1"),
    "PROPAGATION_CHAIN": ("propagation_chain", "calculation"),
    "ROOT_CAUSE_REASONING": ("root_cause_reasoning", "calculation"),
    "FAULT_LOCALIZATION": (
        "fault_localization_component_identification",
        "calculation",
    ),
}


def extract(runs_json: Path, dest: Path) -> None:
    d = json.load(open(runs_json))
    shutil.rmtree(dest, ignore_errors=True)
    for r in d["runs"]:
        if r.get("status") != "ok" or not r.get("diagnosis"):
            continue
        diag = r["diagnosis"]
        ents = [
            {
                "name": e.get("name", ""),
                "contributing_factor": bool(e.get("contributing_factor")),
                "reasoning": e.get("reasoning", "") or "",
            }
            for e in normalize_entities(diag.get("entities"))
        ]
        props = [
            {
                "source": p.get("source") or p.get("from") or "",
                "target": p.get("target") or p.get("to") or "",
                "condition": p.get("condition", "") or "",
                "effect": p.get("effect", "") or "",
            }
            for p in (diag.get("propagations") or diag.get("propagation_chain") or [])
        ]
        out = (
            dest / r["arm"] / f"Scenario-{r['scenario']}" / str(r["trial"]) / "outputs"
        )
        out.mkdir(parents=True, exist_ok=True)
        json.dump(
            {"entities": ents, "propagations": props, "alerts_explained": []},
            open(out / "agent_output.json", "w"),
            indent=2,
        )


def run_cli(outputs: Path, result: Path, criterion: str) -> bool:
    result.unlink(missing_ok=True)
    cmd = [
        str(EVAL_PY),
        "-m",
        "itbench_evaluations",
        "-g",
        str(SNAP),
        "-o",
        str(outputs),
        "-r",
        str(result),
        "-e",
        criterion,
        "--max-concurrent",
        "10",
    ]
    r = subprocess.run(cmd, cwd=EVAL_DIR, capture_output=True, text=True)
    blob = (r.stderr or "") + (result.read_text() if result.exists() else "")
    if "credit balance is too low" in blob:
        # The judge writes a result file full of error entries rather than failing, so
        # detect the credit-out here too instead of silently scoring zero.
        raise SystemExit(
            "Anthropic credit balance exhausted mid-scoring; top up and re-run."
        )
    ok = result.exists()
    if not ok:
        with open(result.parent / "_failures.log", "a") as f:
            f.write(
                f"\n=== {criterion} {outputs} rc={r.returncode} ===\n{r.stderr[-600:]}\n"
            )
    return ok


def per_trial_values(result: Path, criterion: str) -> dict:
    """incident_id -> [trial values] reading ITBench's raw per-trial scores."""
    metric, field = TRIAL_KEY[criterion]
    out: dict[str, list] = {}
    d = json.load(open(result))
    for r in d.get("raw_results", []):
        sc = (r.get("scores") or {}).get(metric) or {}
        v = sc.get(field)
        if isinstance(v, (int, float)):
            out.setdefault(str(r.get("incident_id")), []).append(float(v))
    return out


def score_criterion(outputs: Path, work: Path, criterion: str) -> dict:
    """Run a criterion; on aggregator crash, fall back to per-scenario and collect raw."""
    n_scen = len(list(outputs.glob("Scenario-*")))
    whole = work / f"{criterion}.json"
    if run_cli(outputs, whole, criterion):
        vals = per_trial_values(whole, criterion)
        # Accept only if every scenario yielded a numeric trial; otherwise some trials hit
        # the aggregator crash or a transient judge error, so recover them per scenario.
        if len(vals) >= n_scen:
            return vals
    # fallback: per scenario (and per trial for any scenario that still crashes)
    vals: dict[str, list] = {}
    for scen in sorted(outputs.glob("Scenario-*")):
        one = work / f"one_{criterion}_{scen.name}"
        shutil.rmtree(one, ignore_errors=True)
        (one).mkdir(parents=True)
        shutil.copytree(scen, one / scen.name)
        res = work / f"{criterion}_{scen.name}.json"
        if run_cli(one, res, criterion):
            for k, v in per_trial_values(res, criterion).items():
                vals.setdefault(k, []).extend(v)
            continue
        for trial in sorted(p for p in scen.iterdir() if p.is_dir()):
            t = work / f"one_{criterion}_{scen.name}_{trial.name}"
            shutil.rmtree(t, ignore_errors=True)
            (t / scen.name).mkdir(parents=True)
            shutil.copytree(trial, t / scen.name / trial.name)
            res = work / f"{criterion}_{scen.name}_{trial.name}.json"
            if run_cli(t, res, criterion):
                for k, v in per_trial_values(res, criterion).items():
                    vals.setdefault(k, []).extend(v)
    return vals


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument(
        "--criteria", default=None, help="comma-separated subset of criteria"
    )
    args = ap.parse_args()
    criteria = args.criteria.split(",") if args.criteria else CRITERIA
    for v in ("JUDGE_BASE_URL", "JUDGE_API_KEY", "JUDGE_MODEL"):
        if not os.environ.get(v):
            sys.exit(f"missing env {v}")
    # Absolute: the CLI runs with cwd=EVAL_DIR, so relative -o/-r would resolve there.
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    inputs = out / "eval_inputs"
    extract(Path(args.runs), inputs)

    summary: dict = {}
    for arm in ("A", "B"):
        adir = inputs / arm
        if not adir.exists():
            continue
        work = out / f"work_{arm}"
        work.mkdir(exist_ok=True)
        summary[arm] = {}
        for crit in criteria:
            vals = score_criterion(adir, work, crit)
            flat = [v for vs in vals.values() for v in vs]
            mean = sum(flat) / len(flat) if flat else None
            passk = (
                sum(1 for vs in vals.values() if vs and all(x >= 0.999 for x in vs))
                if crit == "ROOT_CAUSE_ENTITY"
                else None
            )
            summary[arm][HEADLINE[crit]] = {
                "mean": round(mean, 4) if mean is not None else None,
                "n_trials": len(flat),
                "n_scenarios": len(vals),
            }
            if crit == "ROOT_CAUSE_ENTITY":
                summary[arm]["entity_pass_k"] = f"{passk}/{len(vals)}"
            print(f"{arm} {crit}: mean={mean} n={len(flat)}", flush=True)
    json.dump(summary, open(out / "summary.json", "w"), indent=2)
    print("\n=== A/B ===")
    metrics = list(HEADLINE.values())
    print(f"{'metric':<44}{'A':>9}{'B':>9}{'delta':>9}")
    for m in metrics:
        a = summary.get("A", {}).get(m, {}).get("mean")
        b = summary.get("B", {}).get(m, {}).get("mean")
        if a is None and b is None:
            continue
        da = f"{b - a:+.3f}" if (a is not None and b is not None) else ""
        print(
            f"{m:<44}{(a if a is not None else 0):>9.3f}{(b if b is not None else 0):>9.3f}{da:>9}"
        )
    print(f"\nwrote {out / 'summary.json'}")


if __name__ == "__main__":
    main()
