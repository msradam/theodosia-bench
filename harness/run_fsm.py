"""Run a tau2 telecom A/B on the account-action task subset.

Registers the FSM-gated agent and runs either it or the stock baseline on the
same tasks, so condition A (llm_agent) and condition B (fsm_telecom) are
directly comparable. Tasks are the account-side intents where the agent's own
write tools are the resolution and the baseline scores 0/4.

Usage:
  python harness/run_fsm.py --agent llm_agent  --model <m> --trials 4 --save-to baseline_acct
  python harness/run_fsm.py --agent fsm_telecom --model <m> --trials 4 --save-to fsm_acct
"""

import argparse
import os
import sys
from pathlib import Path

# Together exposes an OpenAI-compatible endpoint; litellm's native together_ai
# provider drops tools. Bridge through the openai provider (see smoke_baseline.sh).
if os.environ.get("TOGETHER_API_KEY") and not os.environ.get("OPENAI_API_KEY"):
    os.environ["OPENAI_API_KEY"] = os.environ["TOGETHER_API_KEY"]
    os.environ.setdefault("OPENAI_BASE_URL", "https://api.together.xyz/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fsm_agent  # noqa: E402
from fsm_agent import (  # noqa: E402
    FSMTelecomAgent,
    FSMTelecomAgentLegible,
    FSMStateFlowAgent,
    RetailGateAgent,
    RetailStateFlowAgent,
)
import robust  # noqa: E402

from tau2.registry import registry  # noqa: E402
from tau2.run import run_tasks, get_tasks  # noqa: E402
from tau2.domains.telecom.environment import get_tasks_small, get_tasks_full  # noqa: E402

# tolerate empty completions from thinking models (neutral across conditions)
_stats = robust.install()
fsm_agent.generate = robust.robust_generate  # fsm_agent bound `generate` at import

registry.register_agent(FSMTelecomAgent, "fsm_telecom")
registry.register_agent(FSMTelecomAgentLegible, "fsm_legible")
registry.register_agent(FSMStateFlowAgent, "fsm_stateflow")
registry.register_agent(RetailGateAgent, "retail_gate")
registry.register_agent(RetailStateFlowAgent, "retail_stateflow")

from adversarial_user import AdversarialUserSimulator  # noqa: E402

registry.register_user(AdversarialUserSimulator, "adversarial_user")


def _assistant_actions(task):
    ec = getattr(task, "evaluation_criteria", None)
    acts = (getattr(ec, "actions", None) or []) if ec else []
    return {a.name for a in acts if getattr(a, "requestor", None) == "assistant"}


# account-side intents: the agent's own write tools are the resolution.
# Last two are transfer-guard cases (correct action is to escalate), included
# to check the gate does not wrongly force an action when transfer is right.
ACCOUNT_TASKS = [
    "user_abroad_roaming_disabled_off",
    "user_abroad_roaming_disabled_on",
    "data_usage_exceeded",
    "overdue_bill_suspension",
    "contract_end_suspension",
    "lock_sim_card_pin",
]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument(
        "--agent",
        default="fsm_telecom",
        choices=[
            "llm_agent",
            "fsm_telecom",
            "fsm_legible",
            "fsm_stateflow",
            "retail_gate",
            "retail_stateflow",
        ],
    )
    p.add_argument("--model", required=True)
    p.add_argument(
        "--user-llm",
        default=None,
        help="user-simulator model (defaults to --model); pin off-box to remove the sim as a confound",
    )
    p.add_argument("--trials", type=int, default=4)
    p.add_argument("--max-steps", type=int, default=50)
    p.add_argument("--max-concurrency", type=int, default=4)
    p.add_argument("--save-to", required=True)
    p.add_argument("--task-substrings", nargs="*", default=ACCOUNT_TASKS)
    p.add_argument("--domain", default="telecom")
    p.add_argument(
        "--task-set", default=None, help="task set name (defaults to --domain)"
    )
    p.add_argument(
        "--num-tasks",
        type=int,
        default=0,
        help="first N tasks of the task set (any domain)",
    )
    p.add_argument(
        "--full-account",
        type=int,
        default=0,
        help="telecom only: first N single-issue account-action tasks from telecom_full",
    )
    p.add_argument(
        "--temperature",
        type=float,
        default=0.7,
        help="sampling temperature for agent and user-sim; >0 so per-trial seeds give independent trials",
    )
    p.add_argument(
        "--seed",
        type=int,
        default=300,
        help="base seed; tau2 derives per-trial seeds from it (reproducible across runs)",
    )
    p.add_argument(
        "--user",
        default="user_simulator",
        choices=["user_simulator", "adversarial_user"],
        help="user simulator: cooperative or adversarial (skip-pressure)",
    )
    args = p.parse_args()

    # mlx_lm.server ignores the per-request seed (collapses pass^k); drive MLX
    # in-process so tau2's per-trial seed yields independent, reproducible trials.
    if "mlx-community" in args.model or args.model.startswith("mlx/"):
        import mlx_backend  # noqa: E402

        mlx_backend.install()
        print(f">> MLX in-process backend installed for {args.model}")

    if args.full_account > 0:
        # single-issue account tasks only ('|' marks compound multi-issue tasks
        # that are below the model's capability floor and uninformative)
        acct = sorted(
            [t for t in get_tasks_full() if _assistant_actions(t) and "|" not in t.id],
            key=lambda t: t.id,
        )
        tasks = acct[: args.full_account]
    elif args.num_tasks > 0:
        tasks = get_tasks(args.task_set or args.domain)[: args.num_tasks]
    else:
        all_tasks = get_tasks_small()
        tasks = [t for t in all_tasks if any(s in t.id for s in args.task_substrings)]
    if not tasks:
        raise SystemExit("no tasks matched")
    print(f">> {args.agent} on {len(tasks)} tasks x {args.trials} trials:")
    for t in tasks:
        print(f"   {t.id}")

    results = run_tasks(
        domain=args.domain,
        tasks=tasks,
        agent=args.agent,
        user=args.user,
        llm_agent=args.model,
        llm_args_agent={"temperature": args.temperature},
        llm_user=args.user_llm or args.model,
        llm_args_user={"temperature": args.temperature},
        num_trials=args.trials,
        max_steps=args.max_steps,
        max_concurrency=args.max_concurrency,
        save_to=args.save_to,
        seed=args.seed,
    )
    print(f">> saved: {args.save_to}  ({len(results.simulations)} sims)")
    print(
        f">> empty-completion handling: {_stats['calls']} generate calls, "
        f"{_stats['retried']} retries, {_stats['injected']} injected continuations"
    )
    gs = fsm_agent.GATE_STATS
    rec_rate = gs["recovered"] / gs["gated_turns"] if gs["gated_turns"] else 0.0
    print(
        f">> gate firing: {gs['gated_turns']} gated turns, {gs['refused_calls']} refused calls; "
        f"recovered {gs['recovered']}, failed_open {gs['failed_open']} "
        f"(recovery rate {rec_rate:.1%})"
    )


if __name__ == "__main__":
    main()
