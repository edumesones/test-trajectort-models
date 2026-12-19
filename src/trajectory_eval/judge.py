"""Judge interface: anything that scores a trajectory."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from trajectory_eval.schemas import Evaluation, Trajectory


@runtime_checkable
class Judge(Protocol):
    model: str

    def evaluate(self, trajectory: Trajectory) -> Evaluation:
        """Score a trajectory. May raise on transport/API errors; callers persist the error."""
        ...
