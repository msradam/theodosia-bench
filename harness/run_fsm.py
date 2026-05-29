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
from fsm_agent import FSMTelecomAgent, FSMTelecomAgentLegible  # noqa: E402
import robust  # noqa: E402

from tau2.registry import registry  # noqa: E402
from tau2.run import run_tasks  # noqa: E402
from tau2.domains.telecom.environment import get_tasks_small  # noqa: E402

# tolerate empty completions from thinking models (neutral across conditions)
_stats = robust.install()
fsm_agent.generate = robust.robust_generate  # fsm_agent bound `generate` at import

registry.register_agent(FSMTelecomAgent, "fsm_telecom")
registry.register_agent(FSMTelecomAgentLegible, "fsm_legible")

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
    p.add_argument("--agent", default="fsm_telecom", choices=["llm_agent", "fsm_telecom", "fsm_legible"])
    p.add_argument("--model", required=True)
    p.add_argument("--trials", type=int, default=4)
    p.add_argument("--max-steps", type=int, default=50)
    p.add_argument("--max-concurrency", type=int, default=4)
    p.add_argument("--save-to", required=True)
    p.add_argument("--task-substrings", nargs="*", default=ACCOUNT_TASKS)
    args = p.parse_args()

    all_tasks = get_tasks_small()
    tasks = [t for t in all_tasks if any(s in t.id for s in args.task_substrings)]
    if not tasks:
        raise SystemExit("no tasks matched the requested substrings")
    print(f">> {args.agent} on {len(tasks)} tasks x {args.trials} trials:")
    for t in tasks:
        print(f"   {t.id}")

    results = run_tasks(
        domain="telecom",
        tasks=tasks,
        agent=args.agent,
        user="user_simulator",
        llm_agent=args.model,
        llm_args_agent={},
        llm_user=args.model,
        llm_args_user={},
        num_trials=args.trials,
        max_steps=args.max_steps,
        max_concurrency=args.max_concurrency,
        save_to=args.save_to,
        seed=300,
    )
    print(f">> saved: {args.save_to}  ({len(results.simulations)} sims)")
    print(
        f">> empty-completion handling: {_stats['calls']} generate calls, "
        f"{_stats['retried']} retries, {_stats['injected']} injected continuations"
    )


if __name__ == "__main__":
    main()
