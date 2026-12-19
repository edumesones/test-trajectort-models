"""Measure wall-clock vs CPU time of one agent run + Raven judge call, in-process.

Simulated mode (default): the real `ReactDemoAgent` and `RavenJudge` code runs against an
in-process fake upstream (`httpx.MockTransport`). The fake LLM scripts
tool call -> tool call -> final answer, and the fake Raven `/decisions` returns scores. Each
fake response first `time.sleep()`s a configurable latency, which, like a real network wait,
costs wall-clock time but (almost) no CPU.

Real mode (``--real``): same code with real clients built from OPENROUTER_API_KEY and
AI_GATEWAY_API_KEY (env or .env). Real latencies, real TLS/JSON work, real token spend.

CPU clock: we record both deltas and use `time.process_time()` for the cost model.
* `process_time()` = user + system CPU of *all threads* of this process. That is the closest
  local analogue of what an instance's "Active CPU" meter sees (it would also catch work done
  by background threads, e.g. a connection pool or a thread-pool executor).
* `thread_time()` = CPU of the calling thread only. It is reported as a cross-check: if the two
  diverge, some other thread is burning CPU during the run.
Neither counts time blocked in `sleep()` / socket reads, which is the point.

What is NOT in the measurement: the Postgres writes of `execute_run` (more I/O waits, small
CPU), FastAPI/ASGI request handling, cold-start imports (the first run is a warm-up and is
reported separately), and, in simulated mode, TLS + socket + HTTP/1.1 parsing work.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import resource
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
from openai import OpenAI

from trajectory_eval.agents.react_demo import ReactDemoAgent
from trajectory_eval.config import Settings, get_settings
from trajectory_eval.evaluator import RavenJudge

HERE = Path(__file__).resolve().parent
DEFAULT_TASK = (
    "How much does the Team plan cost per year for 5 users if we pay annually? "
    "Show the calculation."
)

# --------------------------------------------------------------------------- fake upstream


def _completion(
    content: str | None, tool_call: tuple[str, str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_call:
        cid, name, args = tool_call
        message["tool_calls"] = [
            {
                "id": cid,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ]
    return {
        "id": "gen-sim",
        "object": "chat.completion",
        "created": 0,
        "model": "sim/model",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if tool_call else "stop",
                "message": message,
            }
        ],
        "usage": {"prompt_tokens": 600, "completion_tokens": 40, "total_tokens": 640},
    }


LLM_SCRIPT: list[dict[str, Any]] = [
    _completion(None, ("c1", "search_docs", {"query": "Team plan price annual billing"})),
    _completion(None, ("c2", "calculator", {"expression": "20 * 5 * 12 * 0.8"})),
    _completion(
        "The Team plan costs $20/user/month; with annual billing (20% off) 5 users cost "
        "20 * 5 * 12 * 0.8 = $960 per year."
    ),
]

RAVEN_RESPONSE: dict[str, Any] = {
    "results": [
        {
            "name": "task_completion",
            "score": 2,
            "confidence": 0.93,
            "probabilities": [0.02, 0.05, 0.93],
        },
        {"name": "tool_use", "score": 2, "confidence": 0.9, "probabilities": [0.03, 0.07, 0.9]},
        {"name": "efficiency", "score": 2, "confidence": 0.88, "probabilities": [0.04, 0.08, 0.88]},
    ]
}


def fake_upstream_handler(
    llm_latency_s: float, judge_latency_s: float
) -> Callable[[httpx.Request], httpx.Response]:
    """One handler for both hosts. The LLM script is chosen by the number of assistant turns
    already in the request, so the same handler serves any number of sequential runs."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/chat/completions"):
            body = json.loads(request.content)
            turn = sum(1 for m in body["messages"] if m.get("role") == "assistant")
            time.sleep(llm_latency_s)
            return httpx.Response(200, json=LLM_SCRIPT[min(turn, len(LLM_SCRIPT) - 1)])
        if path.endswith("/decisions"):
            time.sleep(judge_latency_s)
            return httpx.Response(200, json=RAVEN_RESPONSE)
        return httpx.Response(404, json={"error": f"unexpected path {path}"})

    return handler


def simulated_pipeline(
    llm_latency_s: float, judge_latency_s: float
) -> tuple[ReactDemoAgent, RavenJudge]:
    transport = httpx.MockTransport(fake_upstream_handler(llm_latency_s, judge_latency_s))
    settings = Settings(
        _env_file=None,
        openrouter_api_key="sim",
        openrouter_base_url="https://llm.sim/v1",
        agent_model="sim/model",
        ai_gateway_api_key="sim",
        ai_gateway_base_url="https://gateway.sim/v1",
    )
    llm = OpenAI(
        api_key="sim",
        base_url=settings.openrouter_base_url,
        max_retries=0,
        # openai may type http_client against its vendored httpx fork; runtime is the same.
        http_client=httpx.Client(transport=transport),  # type: ignore[arg-type,unused-ignore]
    )
    agent = ReactDemoAgent(client=llm, settings=settings)
    judge = RavenJudge(settings, client=httpx.Client(transport=transport))
    return agent, judge


def real_pipeline() -> tuple[ReactDemoAgent, RavenJudge]:
    settings = get_settings()
    missing = [
        name
        for name, value in (
            ("OPENROUTER_API_KEY", settings.openrouter_api_key),
            ("AI_GATEWAY_API_KEY", settings.ai_gateway_api_key),
        )
        if not value
    ]
    if missing:
        raise SystemExit(f"--real needs {', '.join(missing)} in the environment or .env")
    # Reuse one connection pool across runs, as a warm serverless instance would.
    judge = RavenJudge(settings, client=httpx.Client(timeout=settings.request_timeout_s))
    return ReactDemoAgent(settings=settings), judge


# --------------------------------------------------------------------------- measurement


@dataclass
class RunMeasurement:
    run: int
    warmup: bool
    wall_s: float
    cpu_process_s: float
    cpu_thread_s: float
    agent_wall_s: float
    judge_wall_s: float
    llm_calls: int
    stop_reason: str
    verdict: str
    error: str | None = None

    @property
    def cpu_active_fraction(self) -> float:
        return self.cpu_process_s / self.wall_s if self.wall_s else 0.0


@dataclass
class MeasurementSet:
    mode: str
    config: dict[str, Any]
    runs: list[RunMeasurement] = field(default_factory=list)

    @property
    def measured(self) -> list[RunMeasurement]:
        return [r for r in self.runs if not r.warmup]

    def to_json(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "config": self.config,
            "runs": [asdict(r) | {"cpu_active_fraction": r.cpu_active_fraction} for r in self.runs],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> MeasurementSet:
        runs = [
            RunMeasurement(**{k: v for k, v in r.items() if k != "cpu_active_fraction"})
            for r in data["runs"]
        ]
        return cls(mode=data["mode"], config=data["config"], runs=runs)


def measure_once(
    agent: ReactDemoAgent, judge: RavenJudge, task: str, run: int, warmup: bool
) -> RunMeasurement:
    w0, p0, t0 = time.perf_counter(), time.process_time(), time.thread_time()
    trajectory = agent.run(task)
    w1 = time.perf_counter()
    verdict, error = "n/a", trajectory.error
    try:
        verdict = judge.evaluate(trajectory).verdict
    except Exception as exc:  # measure failures too; keep the error text
        error = f"judge: {type(exc).__name__}: {exc}"[:300]
    w2, p2, t2 = time.perf_counter(), time.process_time(), time.thread_time()
    return RunMeasurement(
        run=run,
        warmup=warmup,
        wall_s=w2 - w0,
        cpu_process_s=p2 - p0,
        cpu_thread_s=t2 - t0,
        agent_wall_s=w1 - w0,
        judge_wall_s=w2 - w1,
        llm_calls=sum(1 for s in trajectory.steps if s.role == "assistant"),
        stop_reason=trajectory.stop_reason,
        verdict=verdict,
        error=error,
    )


def run_measurements(
    *,
    runs: int = 10,
    warmup: int = 1,
    real: bool = False,
    llm_latency_s: float = 1.2,
    judge_latency_s: float = 2.0,
    task: str = DEFAULT_TASK,
    progress: bool = True,
) -> MeasurementSet:
    agent, judge = real_pipeline() if real else simulated_pipeline(llm_latency_s, judge_latency_s)
    config: dict[str, Any] = {
        "runs": runs,
        "warmup": warmup,
        "task": task,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu_clock": "time.process_time (all threads, user+sys)",
    }
    if real:
        config |= {"agent_model": agent.model, "judge_model": judge.model}
    else:
        config |= {"llm_latency_s": llm_latency_s, "judge_latency_s": judge_latency_s}
    result = MeasurementSet(mode="real" if real else "simulated", config=config)
    for i in range(warmup + runs):
        m = measure_once(agent, judge, task, run=i, warmup=i < warmup)
        result.runs.append(m)
        if progress:
            tag = "warmup" if m.warmup else "run"
            print(
                f"[{tag} {i:>3}] wall {m.wall_s:6.2f}s  cpu {m.cpu_process_s * 1000:7.1f}ms  "
                f"({m.cpu_active_fraction:6.2%})  llm_calls={m.llm_calls}  {m.verdict}"
                + (f"  ERROR {m.error}" if m.error else ""),
                file=sys.stderr,
            )
    # ru_maxrss is KiB on Linux, bytes on macOS: useful to sanity-check the memory size.
    maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result.config["peak_rss_mb"] = round(
        maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024), 1
    )
    return result


def write_outputs(result: MeasurementSet, out_json: Path, out_csv: Path | None) -> None:
    out_json.write_text(json.dumps(result.to_json(), indent=2))
    if out_csv is not None:
        rows = result.to_json()["runs"]
        with out_csv.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def add_measure_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--runs", type=int, default=10, help="measured runs (default 10)")
    p.add_argument("--warmup", type=int, default=1, help="warm-up runs excluded from stats")
    p.add_argument("--real", action="store_true", help="use real OpenRouter + AI Gateway keys")
    p.add_argument("--llm-latency", type=float, default=1.2, help="simulated s per LLM call")
    p.add_argument("--judge-latency", type=float, default=2.0, help="simulated s per judge call")
    p.add_argument("--task", default=DEFAULT_TASK)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    add_measure_args(p)
    p.add_argument("--out", type=Path, default=HERE / "measurements.json")
    p.add_argument("--csv", type=Path, default=None, help="also write per-run CSV here")
    args = p.parse_args(argv)
    result = run_measurements(
        runs=args.runs,
        warmup=args.warmup,
        real=args.real,
        llm_latency_s=args.llm_latency,
        judge_latency_s=args.judge_latency,
        task=args.task,
    )
    write_outputs(result, args.out, args.csv)
    print(f"wrote {args.out}" + (f" and {args.csv}" if args.csv else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
