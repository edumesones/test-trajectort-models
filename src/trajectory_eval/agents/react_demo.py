"""A minimal tool-calling (ReAct-style) agent on OpenRouter via the `openai` SDK.

Loop: call the LLM with the tool schemas; if it requests tools, execute them and
feed the results back; stop when it answers without tool calls, after
`agent_max_steps` LLM calls, or on an API error. Every message is recorded as a
`Step`, so the trajectory is exactly what the model saw and said.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, cast

import openai
from openai import OpenAI
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionMessageFunctionToolCall,
    ChatCompletionMessageParam,
    ChatCompletionToolUnionParam,
)

from trajectory_eval.agents.base import Agent, register
from trajectory_eval.config import Settings, get_settings
from trajectory_eval.schemas import Step, StopReason, ToolCall, Trajectory, Usage
from trajectory_eval.tools import ToolRegistry, default_registry

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are a precise assistant for the Nimbus Notes product. Answer the user's task using \
the available tools.

Rules:
- Look facts up with `search_docs` instead of guessing; quote the numbers you rely on.
- Use `calculator` for any arithmetic beyond trivial mental math.
- Do not repeat a tool call you already made with the same arguments.
- When you have enough information, reply with a short final answer (no tool call) that \
states the result and how you got it. If the documentation does not contain the answer, say so.
"""


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


class ReactDemoAgent:
    """Tool-calling agent. Pass `client` (any `OpenAI` instance) to stub the LLM in tests."""

    name = "react_demo"

    def __init__(
        self,
        *,
        client: OpenAI | None = None,
        settings: Settings | None = None,
        tools: ToolRegistry | None = None,
        system_prompt: str = SYSTEM_PROMPT,
    ) -> None:
        self.settings = settings or get_settings()
        self.tools = tools or default_registry()
        self.system_prompt = system_prompt
        self._client = client

    @property
    def model(self) -> str:
        return self.settings.agent_model

    def _get_client(self) -> OpenAI | None:
        if self._client is None and self.settings.openrouter_api_key:
            self._client = OpenAI(
                api_key=self.settings.openrouter_api_key,
                base_url=self.settings.openrouter_base_url,
                timeout=self.settings.request_timeout_s,
                max_retries=1,
                default_headers={"X-Title": "trajectory-eval"},
            )
        return self._client

    def run(self, task: str) -> Trajectory:
        t_start = time.perf_counter()
        steps: list[Step] = [
            Step(index=0, role="system", content=self.system_prompt),
            Step(index=1, role="user", content=task),
        ]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": task},
        ]
        usage = Usage()
        final_answer: str | None = None
        stop_reason: StopReason = "max_steps"
        error: str | None = None

        def finish() -> Trajectory:
            return Trajectory(
                agent=self.name,
                model=self.model,
                task=task,
                steps=steps,
                final_answer=final_answer,
                stop_reason=stop_reason,
                error=error,
                usage=usage,
                latency_ms=_ms(t_start),
            )

        client = self._get_client()
        if client is None:
            logger.error("OPENROUTER_API_KEY is not set; cannot run agent %s", self.name)
            stop_reason = "error"
            error = "OPENROUTER_API_KEY is not set"
            return finish()

        for _ in range(self.settings.agent_max_steps):
            t_llm = time.perf_counter()
            try:
                response: ChatCompletion = client.chat.completions.create(
                    model=self.model,
                    messages=cast(list[ChatCompletionMessageParam], messages),
                    tools=cast(list[ChatCompletionToolUnionParam], self.tools.schemas()),
                    tool_choice="auto",
                    # OpenRouter: include cost in `usage` (ignored by other providers).
                    extra_body={"usage": {"include": True}},
                )
            except openai.OpenAIError as e:
                logger.warning("LLM call failed: %s", e)
                stop_reason = "error"
                error = f"LLM call failed: {type(e).__name__}: {e}"[:500]
                return finish()
            llm_ms = _ms(t_llm)
            _add_usage(usage, response)

            if not response.choices:  # OpenRouter can return an error body with HTTP 200
                logger.warning("LLM returned no choices: %s", _error_of(response))
                stop_reason = "error"
                error = f"LLM returned no choices: {_error_of(response)}"[:500]
                return finish()

            msg = response.choices[0].message
            tool_calls = [
                tc
                for tc in (msg.tool_calls or [])
                if isinstance(tc, ChatCompletionMessageFunctionToolCall)
            ]
            parsed_calls = [
                ToolCall(
                    id=tc.id, name=tc.function.name, arguments=_parse_args(tc.function.arguments)
                )
                for tc in tool_calls
            ]
            steps.append(
                Step(
                    index=len(steps),
                    role="assistant",
                    content=msg.content,
                    tool_calls=parsed_calls,
                    latency_ms=llm_ms,
                )
            )
            assistant_msg: dict[str, Any] = {"role": "assistant", "content": msg.content}
            if tool_calls:
                assistant_msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in tool_calls
                ]
            messages.append(assistant_msg)

            if not tool_calls:
                final_answer = msg.content
                stop_reason = "final_answer"
                return finish()

            for tc, call in zip(tool_calls, parsed_calls, strict=True):
                t_tool = time.perf_counter()
                if "_invalid_json" in call.arguments:
                    result = f"Error: arguments are not valid JSON: {tc.function.arguments!r}"
                else:
                    result = self.tools.call(call.name, call.arguments)
                steps.append(
                    Step(
                        index=len(steps),
                        role="tool",
                        content=result,
                        tool_call_id=call.id,
                        name=call.name,
                        latency_ms=_ms(t_tool),
                    )
                )
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

        return finish()  # stop_reason stays "max_steps"


def _parse_args(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"_invalid_json": raw}
    return value if isinstance(value, dict) else {"_value": value}


def _add_usage(total: Usage, response: ChatCompletion) -> None:
    u = response.usage
    if u is None:
        return
    total.prompt_tokens += u.prompt_tokens or 0
    total.completion_tokens += u.completion_tokens or 0
    cost = (u.model_extra or {}).get("cost")
    if isinstance(cost, int | float):
        total.cost_usd = (total.cost_usd or 0.0) + float(cost)


def _error_of(response: ChatCompletion) -> Any:
    return (response.model_extra or {}).get("error", "unknown error")


@register("react_demo")
def _factory() -> Agent:
    return ReactDemoAgent()
