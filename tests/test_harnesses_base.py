"""Harness Protocol conformance + shared data shapes."""

from __future__ import annotations

from agentpytest.harnesses import (
    Context,
    Harness,
    HarnessReport,
    PerTaskResult,
    Task,
)
from agentpytest.models import FinalState, Score, Trajectory


class _DummyHarness:
    def list_tasks(self) -> list[Task]:
        return [Task(task_id="t1", title="hello")]

    def setup(self, task: Task) -> Context:
        return Context(task_id=task.task_id, workdir="/tmp/x")

    def teardown(self, ctx: Context) -> None:
        return None

    def ground_truth(self, task: Task) -> Trajectory | FinalState:
        return FinalState(status="success")


def test_protocol_runtime_check() -> None:
    h: Harness = _DummyHarness()  # type: ignore[assignment]
    assert isinstance(h, Harness)


def test_harness_report_values() -> None:
    rep = HarnessReport(
        harness="repo",
        n_tasks=2,
        n_errors=0,
        mean_score=0.5,
        per_task=[
            PerTaskResult(task_id="a", title="A", score=Score(value=0.4)),
            PerTaskResult(task_id="b", title="B", score=Score(value=0.6)),
        ],
    )
    assert rep.values() == [0.4, 0.6]


def test_task_extra_forbid() -> None:
    """Extra kwargs are rejected on Task (pydantic ConfigDict extra=forbid)."""
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Task(task_id="t", bogus=1)  # type: ignore[call-arg]
