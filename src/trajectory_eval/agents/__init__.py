"""Agent registry. Importing this package registers the built-in agents."""

from trajectory_eval.agents import react_demo as _react_demo  # noqa: F401  (registers)
from trajectory_eval.agents.base import Agent, available_agents, get_agent, register

__all__ = ["Agent", "available_agents", "get_agent", "register"]
