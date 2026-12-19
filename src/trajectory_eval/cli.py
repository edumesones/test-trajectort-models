"""Command line: run an agent on a task and judge its trajectory (no database).

trajectory-eval run "We are 4 on the Team plan, paying annually. Yearly cost?"
trajectory-eval run "..." --no-judge --json
trajectory-eval agents
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from collections.abc import Sequence

from trajectory_eval.agents import available_agents, get_agent
from trajectory_eval.evaluator import RavenError, build_judge
from trajectory_eval.schemas import Evaluation, Trajectory


def _indent(text: str, width: int = 100) -> str:
    lines = []
    for para in text.splitlines() or [""]:
        lines.extend(textwrap.wrap(para, width - 4) or [""])
    return "\n".join("    " + line for line in lines)


def format_trajectory(traj: Trajectory, show_system: bool = False) -> str:
    out = [f"Agent {traj.agent} ({traj.model}) — task: {traj.task}", ""]
    for s in traj.steps:
        if s.role == "system" and not show_system:
            continue
        timing = f" [{s.latency_ms:.0f} ms]" if s.latency_ms is not None else ""
        label = f"tool:{s.name}" if s.role == "tool" else s.role
        out.append(f"#{s.index} {label}{timing}")
        if s.content:
            out.append(_indent(s.content))
        for tc in s.tool_calls:
            out.append(f"    -> {tc.name}({json.dumps(tc.arguments, ensure_ascii=False)})")
    u = traj.usage
    cost = f", ${u.cost_usd:.5f}" if u.cost_usd is not None else ""
    out += [
        "",
        f"stop_reason={traj.stop_reason}  steps={len(traj.steps)}  "
        f"latency={traj.latency_ms / 1000:.1f}s  "
        f"tokens={u.prompt_tokens}+{u.completion_tokens}{cost}",
        f"final answer: {traj.final_answer}",
    ]
    return "\n".join(out)


def format_evaluation(ev: Evaluation) -> str:
    score = "n/a" if ev.score is None else f"{ev.score:.2f}"
    out = [f"Judge {ev.judge_model}: {ev.verdict.upper()} (score {score}, {ev.latency_ms:.0f} ms)"]
    if ev.reasoning:
        out.append(_indent(ev.reasoning))
    if ev.verdict == "unknown":
        out.append("Raw response (could not be parsed):")
        out.append(_indent(json.dumps(ev.raw, indent=2)))
    return "\n".join(out)


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        agent = get_agent(args.agent)
    except KeyError as e:
        print(e.args[0], file=sys.stderr)
        return 2
    traj = agent.run(args.task)
    evaluation: Evaluation | None = None
    judge_error: str | None = None
    if not args.no_judge:
        try:
            evaluation = build_judge().evaluate(traj)
        except RavenError as e:
            judge_error = str(e)

    if args.json:
        payload = {
            "trajectory": traj.model_dump(mode="json"),
            "evaluation": evaluation.model_dump(mode="json") if evaluation else None,
            "error": judge_error,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(format_trajectory(traj, show_system=args.show_system))
        print()
        if evaluation:
            print(format_evaluation(evaluation))
        elif judge_error:
            print(f"Judge failed: {judge_error}", file=sys.stderr)
    if traj.stop_reason == "error" or judge_error:
        return 1
    return 0


def _cmd_agents(args: argparse.Namespace) -> int:
    print("\n".join(available_agents()))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trajectory-eval", description="Run an agent on a task and judge its trajectory."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run an agent on a task and judge the trajectory")
    run.add_argument("task")
    run.add_argument("--agent", default="react_demo", help="agent name (see `agents`)")
    run.add_argument("--no-judge", action="store_true", help="skip the Raven evaluation")
    run.add_argument("--json", action="store_true", help="print trajectory + evaluation as JSON")
    run.add_argument("--show-system", action="store_true", help="include the system prompt")
    run.set_defaults(func=_cmd_run)

    agents = sub.add_parser("agents", help="list registered agents")
    agents.set_defaults(func=_cmd_agents)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
