"""Shared data contracts.

Every layer (agents, evaluator, storage, API, frontend types) speaks these models.
Change them here first; everything else follows.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

Role = Literal["system", "user", "assistant", "tool"]
StopReason = Literal["final_answer", "max_steps", "error"]
Verdict = Literal["pass", "fail", "unknown"]


class ToolCall(BaseModel):
    """A tool invocation requested by the assistant."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Step(BaseModel):
    """One message in the agent's trajectory (OpenAI chat-message shaped)."""

    index: int
    role: Role
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None  # set on role="tool"
    name: str | None = None  # tool name on role="tool"
    latency_ms: float | None = None  # LLM or tool latency that produced this step


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float | None = None


class Trajectory(BaseModel):
    """Full record of one agent run."""

    agent: str
    model: str
    task: str
    steps: list[Step]
    final_answer: str | None = None
    stop_reason: StopReason
    error: str | None = None  # why the agent stopped, when stop_reason == "error"
    usage: Usage = Field(default_factory=Usage)
    latency_ms: float

    def to_openai_messages(self) -> list[dict[str, Any]]:
        """Serialise the trajectory as OpenAI chat messages (the judge's input format)."""
        import json

        messages: list[dict[str, Any]] = []
        for s in self.steps:
            msg: dict[str, Any] = {"role": s.role, "content": s.content}
            if s.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                    }
                    for tc in s.tool_calls
                ]
            if s.role == "tool":
                msg["tool_call_id"] = s.tool_call_id
                if s.name:
                    msg["name"] = s.name
            messages.append(msg)
        return messages


class CriterionResult(BaseModel):
    """The judge's answer to one evaluation question."""

    name: str
    score: float | None = None  # normalised to [0, 1]
    raw_score: float | None = None  # as returned (probability-weighted level index)
    confidence: float | None = None
    probabilities: list[float] | None = None  # per level, worst -> best
    evidence: str | None = None


class Evaluation(BaseModel):
    """Normalised judge output. `raw` always keeps the judge's untouched response."""

    judge_model: str
    verdict: Verdict = "unknown"
    score: float | None = None  # normalised to [0, 1] when the judge gives a score
    reasoning: str | None = None
    criteria: list[CriterionResult] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)
    latency_ms: float


class RunRequest(BaseModel):
    task: str = Field(min_length=1, max_length=2000)
    agent: str = "react_demo"


class RunRecord(BaseModel):
    """A persisted run: trajectory + evaluation (either may be missing on error)."""

    id: UUID
    created_at: datetime
    task: str
    agent: str
    trajectory: Trajectory | None = None
    evaluation: Evaluation | None = None
    error: str | None = None
    user_id: str | None = None  # the signed-in user, when auth is enabled


class RunSummary(BaseModel):
    """Row for the history list."""

    id: UUID
    created_at: datetime
    task: str
    agent: str
    model: str | None = None
    verdict: Verdict | None = None
    score: float | None = None
    n_steps: int = 0
    latency_ms: float | None = None
    error: str | None = None
    user_id: str | None = None
