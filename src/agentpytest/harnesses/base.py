"""Harness protocol and shared data shapes (spec §5.7).

A :class:`Harness` is the minimal interface a domain plugin implements so the
pytest-side scoring code can treat every domain identically::

    class Harness(Protocol):
        def list_tasks(self) -> list[Task]: ...
        def setup(self, task: Task) -> Context: ...
        def teardown(self, ctx: Context) -> None: ...
        def ground_truth(self, task: Task) -> Trajectory | FinalState: ...

This module also defines :class:`Task`, :class:`Context`,
:class:`PerTaskResult`, and :class:`HarnessReport` — the shared aggregates
returned by ``evaluate_on_*`` functions across harnesses.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from ..models import FinalState, Score, Trajectory


class Task(BaseModel):
    """A single ground-truth task drawn from a domain source.

    Args:
        task_id: Stable id (e.g. ``"#412"`` for a merged PR).
        title: Short human-readable label.
        description: Free-form prompt the agent will be asked to solve.
        attrs: Domain-specific bag (parent_sha, merge_sha, file paths,
            incident severity, deal stage, ...).
    """

    model_config = ConfigDict(extra="forbid")

    task_id: str
    title: str = ""
    description: str = ""
    attrs: dict[str, str] = Field(default_factory=dict)


class Context(BaseModel):
    """Per-task setup state produced by :meth:`Harness.setup`.

    Args:
        task_id: The :class:`Task` this context belongs to.
        workdir: Filesystem path the agent should treat as its CWD (e.g. a
            git worktree, a sandbox dir, an EHR snapshot mount).
        attrs: Free-form bag for domain harnesses.
    """

    model_config = ConfigDict(extra="forbid")

    task_id: str
    workdir: str
    attrs: dict[str, str] = Field(default_factory=dict)


@runtime_checkable
class Harness(Protocol):
    """Protocol every harness implementation conforms to.

    Implementations may be classes or modules; ``isinstance(obj, Harness)``
    works at runtime via :func:`typing.runtime_checkable`.
    """

    def list_tasks(self) -> list[Task]:
        """Enumerate ground-truth tasks for this harness."""
        ...

    def setup(self, task: Task) -> Context:
        """Prepare an isolated environment for the agent to act in."""
        ...

    def teardown(self, ctx: Context) -> None:
        """Release any resources allocated by :meth:`setup`."""
        ...

    def ground_truth(self, task: Task) -> Trajectory | FinalState:
        """Return the source-of-truth outcome for ``task``."""
        ...


class PerTaskResult(BaseModel):
    """Per-task outcome produced by an ``evaluate_on_*`` function."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    title: str
    score: Score
    error: str = ""


class HarnessReport(BaseModel):
    """Aggregate result of running a harness across many tasks."""

    model_config = ConfigDict(extra="forbid")

    harness: str
    n_tasks: int
    n_errors: int
    mean_score: float
    per_task: list[PerTaskResult] = Field(default_factory=list)

    def values(self) -> list[float]:
        """Return per-task scores as a flat list (handy for ``regression_test``)."""
        return [r.score.value for r in self.per_task]


__all__ = [
    "Context",
    "Harness",
    "HarnessReport",
    "PerTaskResult",
    "Task",
]
