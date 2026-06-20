"""Pilot benchmark: Arm A vs Arm B over the ITBench-Lite SRE snapshots.

Runs both arms over a fixed scenario set for k trials each, scores every run with
the deterministic scorer (no LLM judge), and writes everything to results/pilot.json:
every tool call, every Arm B refusal, the diagnosis, the ITBench-metric score, and
the model usage per run. A run that fails to execute (exception, timeout, or no
diagnosis submitted) is logged as a run failure with its reason, never as a wrong
answer.

Usage:
  python -m itbench.run_pilot                 # default: scenarios 2,5,12,17,21, k=3
  python -m itbench.run_pilot --scenarios 2,5 --trials 2 --max-turns 45
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

import yaml

from .scorer import score

REPO = Path(__file__).resolve().parent.parent
SNAP_ROOT = REPO / ".itbench-data" / "ITBench-Lite" / "snapshots" / "sre"
WORKSPACES = REPO / ".itbench-data" / "workspaces"
RESULTS = REPO / "results" / "pilot.json"
DEFAULT_SCENARIOS = [2, 5, 12, 17, 21]
RUN_TIMEOUT_S = 420


def resolve_scenario(num: int) -> Path:
    matches = sorted(SNAP_ROOT.glob(f"v0.2-*/Scenario-{num}"))
    if not matches:
        raise FileNotFoundError(f"Scenario-{num} snapshot not found under {SNAP_ROOT}")
    return matches[0]


def load_gt(scenario_dir: Path) -> dict:
    return yaml.safe_load((scenario_dir / "ground_truth.yaml").read_text())


async def one_run(
    arm: str,
    scenario_dir: Path,
    workspace: Path,
    max_turns: int,
    procedure: str,
    machinery: str,
    backend: str,
    model: str,
    seed: int,
) -> dict:
    started = time.time()
    timeout_s = 1500 if backend in ("mlx", "gemini") else RUN_TIMEOUT_S
    if backend == "gemini":
        from .gemini_arms import run_arm_gemini

        coro = run_arm_gemini(
            scenario_dir,
            workspace,
            model,
            arm=arm,
            procedure=procedure,
            timeout_s=timeout_s - 30,
        )
    elif backend == "mlx":
        from .mlx_arms import run_arm_a_mlx, run_arm_b_mlx

        if arm == "A":
            coro = run_arm_a_mlx(
                scenario_dir, workspace, model, max_turns=max_turns, seed=seed
            )
        else:
            coro = run_arm_b_mlx(
                scenario_dir,
                workspace,
                model,
                max_turns=max_turns,
                seed=seed,
                procedure=procedure,
                machinery=machinery,
            )
    else:
        from .arm_a import run_arm_a
        from .arm_b import run_arm_b

        if arm == "A":
            coro = run_arm_a(scenario_dir, workspace, max_turns=max_turns)
        else:
            coro = run_arm_b(
                scenario_dir,
                workspace,
                max_turns=max_turns,
                procedure=procedure,
                machinery=machinery,
            )
    try:
        out = await asyncio.wait_for(coro, timeout_s)
    except asyncio.TimeoutError:
        return {
            "arm": arm,
            "status": "run_failure",
            "reason": f"timeout>{timeout_s}s",
            "elapsed_s": round(time.time() - started, 1),
        }
    except Exception as e:  # noqa: BLE001
        return {
            "arm": arm,
            "status": "run_failure",
            "reason": f"{type(e).__name__}: {e}",
            "elapsed_s": round(time.time() - started, 1),
        }
    out["elapsed_s"] = round(time.time() - started, 1)
    if not out.get("submitted") or not out.get("diagnosis"):
        out["status"] = "run_failure"
        out["reason"] = "no diagnosis submitted"
    else:
        out["status"] = "ok"
    return out


def summarize(records: list[dict]) -> dict:
    """pass@1 (mean over trials) and pass^k (all-k correct) per arm, on rc_hit."""
    summary: dict = {}
    for arm in ("A", "B"):
        per_scenario: dict[int, list[bool]] = {}
        f1s, props, locs, ok, fail = [], [], [], 0, 0
        for r in records:
            if r["arm"] != arm:
                continue
            if r["status"] != "ok":
                fail += 1
                per_scenario.setdefault(r["scenario"], [])
                continue
            ok += 1
            sc = r["score"]
            per_scenario.setdefault(r["scenario"], []).append(bool(sc["rc_hit"]))
            f1s.append(sc["rc_f1"])
            props.append(sc["prop_f1"])
            locs.append(sc["localization_hit"])
        trials_hit = [h for hits in per_scenario.values() for h in hits]
        pass1 = sum(trials_hit) / len(trials_hit) if trials_hit else 0.0
        # pass^k: scenario counts as consistent only if every completed trial hit
        consistent = [all(hits) and len(hits) > 0 for hits in per_scenario.values()]
        passk = sum(consistent) / len(per_scenario) if per_scenario else 0.0
        summary[arm] = {
            "runs_ok": ok,
            "runs_failed": fail,
            "rc_pass@1": round(pass1, 4),
            "rc_pass^k_consistent_scenarios": round(passk, 4),
            "rc_f1_mean": round(sum(f1s) / len(f1s), 4) if f1s else 0.0,
            "prop_f1_mean": round(sum(props) / len(props), 4) if props else 0.0,
            "localization_hit_rate": round(sum(locs) / len(locs), 4) if locs else 0.0,
            "per_scenario_rc_hits": {
                str(k): v for k, v in sorted(per_scenario.items())
            },
        }
    return summary


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", default=",".join(map(str, DEFAULT_SCENARIOS)))
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--max-turns", type=int, default=45)
    ap.add_argument("--arms", default="A,B")
    ap.add_argument(
        "--fsm",
        default="faithful",
        choices=["faithful", "v1", "v2"],
        help="Arm B FSM procedure label",
    )
    ap.add_argument(
        "--machinery",
        default="faithful",
        choices=["C0", "C1", "C2", "faithful", "stateful"],
        help="Arm B machinery-visibility condition",
    )
    ap.add_argument("--backend", default="claude", choices=["claude", "mlx", "gemini"])
    ap.add_argument(
        "--model",
        default="mlx-community/granite-4.1-8b-4bit",
        help="MLX model id (backend=mlx)",
    )
    ap.add_argument(
        "--out",
        default=None,
        help="output path (default results/pilot.json, or pilot_<fsm>.json)",
    )
    args = ap.parse_args()

    scenarios = [int(x) for x in args.scenarios.split(",") if x.strip()]
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    out_path = (
        Path(args.out)
        if args.out
        else (
            RESULTS
            if args.fsm == "faithful"
            else RESULTS.with_name(f"pilot_fsm_{args.fsm}.json")
        )
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    meta = {
        "scenarios": scenarios,
        "trials": args.trials,
        "arms": arms,
        "backend": args.backend,
        "model": args.model
        if args.backend in ("mlx", "gemini")
        else "claude-haiku-4-5",
        "max_turns": args.max_turns,
        "arm_b_fsm": args.fsm,
        "arm_b_machinery": args.machinery,
        "metric": "deterministic ITBench fault-localization (no LLM judge)",
        "snapshot_set": SNAP_ROOT.glob("v0.2-*").__next__().name
        if list(SNAP_ROOT.glob("v0.2-*"))
        else None,
    }
    records: list[dict] = []

    def flush() -> None:
        out_path.write_text(
            json.dumps(
                {"meta": meta, "summary": summarize(records), "runs": records},
                indent=2,
                default=str,
            )
        )

    for num in scenarios:
        scenario_dir = resolve_scenario(num)
        gt = load_gt(scenario_dir)
        for arm in arms:
            for trial in range(1, args.trials + 1):
                ws = WORKSPACES / f"s{num}" / f"arm{arm}_{args.machinery}" / f"t{trial}"
                print(
                    f"[run] Scenario-{num} Arm {arm} trial {trial} (fsm={args.fsm} machinery={args.machinery}) ...",
                    flush=True,
                )
                rec = await one_run(
                    arm,
                    scenario_dir,
                    ws,
                    args.max_turns,
                    args.fsm,
                    args.machinery,
                    args.backend,
                    args.model,
                    seed=trial,
                )
                rec["scenario"] = num
                rec["trial"] = trial
                if rec.get("status") == "ok":
                    rec["score"] = score(rec["diagnosis"], gt).as_dict()
                    s = rec["score"]
                    print(
                        f"      -> ok  rc_hit={s['rc_hit']} rc_f1={s['rc_f1']} prop_f1={s['prop_f1']} "
                        f"tools={rec.get('n_tool_calls')} refusals={rec.get('n_refusals', '-')} {rec['elapsed_s']}s",
                        flush=True,
                    )
                else:
                    print(
                        f"      -> FAIL {rec.get('reason')} {rec.get('elapsed_s', '?')}s",
                        flush=True,
                    )
                records.append(rec)
                flush()

    flush()
    print("\n=== SUMMARY ===")
    print(json.dumps(summarize(records), indent=2))
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
