"""The agent runs against a real `openai.OpenAI` client whose HTTP layer is an
`httpx.MockTransport` scripting the LLM's replies: no network, real SDK parsing."""

import json
from collections.abc import Callable
from typing import Any

import httpx
from openai import OpenAI

from trajectory_eval.agents import available_agents, get_agent
from trajectory_eval.agents.react_demo import ReactDemoAgent
from trajectory_eval.config import Settings


def completion(
    content: str | None = None,
    tool_calls: list[tuple[str, str, dict[str, Any] | str]] | None = None,
    cost: float | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = [
            {
                "id": cid,
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": args if isinstance(args, str) else json.dumps(args),
                },
            }
            for cid, name, args in tool_calls
        ]
    usage: dict[str, Any] = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}
    if cost is not None:
        usage["cost"] = cost
    return {
        "id": "gen-1",
        "object": "chat.completion",
        "created": 0,
        "model": "test/model",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if tool_calls else "stop",
                "message": message,
            }
        ],
        "usage": usage,
    }


def make_agent(
    replies: list[dict[str, Any] | Callable[[httpx.Request], httpx.Response]],
    max_steps: int = 8,
) -> tuple[ReactDemoAgent, list[dict[str, Any]]]:
    requests: list[dict[str, Any]] = []
    script = iter(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        reply = next(script)
        return reply(request) if callable(reply) else httpx.Response(200, json=reply)

    client = OpenAI(
        api_key="test",
        base_url="https://llm.test/v1",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    settings = Settings(_env_file=None, agent_model="test/model", agent_max_steps=max_steps)  # type: ignore[call-arg]
    return ReactDemoAgent(client=client, settings=settings), requests


def test_tool_calls_then_final_answer() -> None:
    agent, requests = make_agent(
        [
            completion(
                tool_calls=[("c1", "search_docs", {"query": "Team plan price"})], cost=0.001
            ),
            completion(
                "Team is $20/user/month.",
                tool_calls=[("c2", "calculator", {"expression": "20*4*12*0.8"})],
                cost=0.002,
            ),
            completion("You will pay $768 per year."),
        ]
    )
    traj = agent.run("Team plan, 4 users, annual: yearly cost?")

    assert traj.stop_reason == "final_answer"
    assert traj.final_answer == "You will pay $768 per year."
    assert [s.role for s in traj.steps] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "tool",
        "assistant",
    ]
    assert [s.index for s in traj.steps] == list(range(7))
    assert traj.steps[2].tool_calls[0].arguments == {"query": "Team plan price"}
    assert "[pricing-plans]" in (traj.steps[3].content or "")
    assert traj.steps[3].tool_call_id == "c1" and traj.steps[3].name == "search_docs"
    assert traj.steps[5].content == "768"
    assert all(s.latency_ms is not None for s in traj.steps[2:])
    assert traj.usage.prompt_tokens == 300 and traj.usage.completion_tokens == 30
    assert traj.usage.cost_usd is not None and abs(traj.usage.cost_usd - 0.003) < 1e-9
    assert traj.model == "test/model" and traj.agent == "react_demo"

    # The tool result is fed back to the model with the assistant's tool call before it.
    last = requests[-1]["messages"]
    assert last[2]["tool_calls"][0]["id"] == "c1"
    assert last[3] == {"role": "tool", "tool_call_id": "c1", "content": traj.steps[3].content}
    assert {t["function"]["name"] for t in requests[0]["tools"]} >= {"calculator", "search_docs"}
    # The recorded trajectory serialises back to what the model saw.
    assert [m["role"] for m in traj.to_openai_messages()] == [m["role"] for m in last] + [
        "assistant"
    ]


def test_max_steps() -> None:
    loop = completion(tool_calls=[("c", "get_current_date", {})])
    agent, requests = make_agent([loop, loop, loop], max_steps=3)
    traj = agent.run("loop forever")
    assert traj.stop_reason == "max_steps"
    assert traj.final_answer is None
    assert len(requests) == 3
    assert sum(s.role == "assistant" for s in traj.steps) == 3


def test_api_error_returns_error_trajectory() -> None:
    agent, _ = make_agent([lambda r: httpx.Response(401, json={"error": {"message": "bad key"}})])
    traj = agent.run("anything")
    assert traj.stop_reason == "error"
    assert traj.error is not None and "LLM call failed" in traj.error
    assert [s.role for s in traj.steps] == ["system", "user"]


def test_error_after_some_steps_keeps_partial_trajectory() -> None:
    agent, _ = make_agent(
        [
            completion(tool_calls=[("c1", "calculator", {"expression": "1+1"})]),
            lambda r: httpx.Response(500, text="upstream down"),
        ]
    )
    traj = agent.run("1+1?")
    assert traj.stop_reason == "error"
    assert traj.steps[-1].role == "tool" and traj.steps[-1].content == "2"


def test_openrouter_error_body_with_200() -> None:
    agent, _ = make_agent([{"error": {"message": "provider overloaded", "code": 502}}])
    assert agent.run("x").stop_reason == "error"


def test_bad_tool_arguments_and_unknown_tool_are_reported_to_model() -> None:
    agent, requests = make_agent(
        [
            completion(tool_calls=[("c1", "calculator", "{not json"), ("c2", "web_search", {})]),
            completion("Sorry."),
        ]
    )
    traj = agent.run("x")
    assert traj.stop_reason == "final_answer"
    tool_steps = [s for s in traj.steps if s.role == "tool"]
    assert tool_steps[0].content is not None and "not valid JSON" in tool_steps[0].content
    assert tool_steps[1].content is not None and "unknown tool" in tool_steps[1].content
    # The original (invalid) argument string is echoed back to the model untouched.
    assert requests[1]["messages"][2]["tool_calls"][0]["function"]["arguments"] == "{not json"


def test_missing_api_key_is_an_error_not_an_exception() -> None:
    settings = Settings(_env_file=None, openrouter_api_key="")  # type: ignore[call-arg]
    traj = ReactDemoAgent(settings=settings).run("x")
    assert traj.stop_reason == "error"
    assert traj.error == "OPENROUTER_API_KEY is not set"


def test_registry() -> None:
    assert "react_demo" in available_agents()
    assert get_agent("react_demo").name == "react_demo"
