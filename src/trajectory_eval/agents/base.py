"""Agent interface and registry.

An agent is anything that turns a task into a `Trajectory`. New agents (e.g. an
adapter around `job-fit-agent`) implement `Agent` and register themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, runtime_checkable

from trajectory_eval.schemas import Trajectory


@runtime_checkable
class Agent(Protocol):
    name: str

    def run(self, task: str) -> Trajectory:
        """Execute the task and return the full trajectory. Must not raise on
        ordinary agent failure: return stop_reason="error" or "max_steps" instead."""
        ...


AgentFactory = Callable[[], Agent]
_REGISTRY: dict[str, AgentFactory] = {}


def register(name: str) -> Callable[[AgentFactory], AgentFactory]:
    def deco(factory: AgentFactory) -> AgentFactory:
        _REGISTRY[name] = factory
        return factory

    return deco


def get_agent(name: str) -> Agent:
    try:
        return _REGISTRY[name]()
    except KeyError as e:
        raise KeyError(f"Unknown agent {name!r}. Available: {sorted(_REGISTRY)}") from e


def available_agents() -> list[str]:
    return sorted(_REGISTRY)
