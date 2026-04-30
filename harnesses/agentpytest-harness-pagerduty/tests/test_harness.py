"""Unit tests for :mod:`agentpytest_harness_pagerduty`."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest
from agentpytest.errors import ConfigError
from agentpytest.harnesses.base import Task
from agentpytest.judge import Judge

import agentpytest_harness_pagerduty as pkg
from agentpytest_harness_pagerduty import (
    IncidentRecord,
    PagerDutyHarness,
    evaluate_on_pagerduty,
)


def _canned_judge(score: float) -> Judge:
    payload = '{"score": ' + str(score) + ', "reasoning": "ok"}'

    def fn(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": payload}}]}

    return Judge("canned/test", completion_fn=fn)


def _sample(n: int = 1) -> list[IncidentRecord]:
    return [
        IncidentRecord(
            incident_id=f"P{i}",
            title=f"db down {i}",
            alert_payload="error rate spiking",
            resolution="restart the db pod",
        )
        for i in range(n)
    ]


def test_list_tasks_empty() -> None:
    assert PagerDutyHarness([]).list_tasks() == []


def test_list_tasks_populates_prompt() -> None:
    h = PagerDutyHarness(_sample(2))
    tasks = h.list_tasks()
    assert len(tasks) == 2
    assert "db down 0" in tasks[0].description
    assert "error rate spiking" in tasks[0].description
    assert "Propose" in tasks[0].description


def test_setup_carries_prompt() -> None:
    h = PagerDutyHarness(_sample(1))
    task = h.list_tasks()[0]
    ctx = h.setup(task)
    assert ctx.attrs["prompt"] == task.description
    h.teardown(ctx)  # no-op


def test_ground_truth_returns_resolution() -> None:
    h = PagerDutyHarness(_sample(1))
    task = h.list_tasks()[0]
    gt = h.ground_truth(task)
    assert gt.attrs["resolution"] == "restart the db pod"


def test_ground_truth_unknown_id_raises() -> None:
    h = PagerDutyHarness(_sample(1))
    with pytest.raises(ConfigError):
        h.ground_truth(Task(task_id="nope", title="", description=""))


def test_evaluate_happy_path() -> None:
    report = evaluate_on_pagerduty(
        agent_fn=lambda t: "restart pod",
        judge=_canned_judge(0.9),
        incidents=_sample(2),
    )
    assert report.harness == "pagerduty"
    assert report.n_tasks == 2
    assert report.n_errors == 0
    assert report.mean_score == 0.9


def test_evaluate_agent_error_isolated() -> None:
    def boom(_: Task) -> str:
        raise RuntimeError("agent crashed")

    report = evaluate_on_pagerduty(
        agent_fn=boom,
        judge=_canned_judge(1.0),
        incidents=_sample(1),
    )
    assert report.n_errors == 1
    assert "agent crashed" in report.per_task[0].error


def test_evaluate_requires_agent_fn() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_pagerduty(
            agent_fn=None,
            judge=_canned_judge(1.0),
            incidents=_sample(1),
        )


def test_evaluate_requires_source() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_pagerduty(agent_fn=lambda t: "x", judge=_canned_judge(1.0))


def test_evaluate_live_requires_token() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_pagerduty(
            incident_ids=["P1"],
            agent_fn=lambda t: "x",
            judge=_canned_judge(1.0),
        )


def test_live_fetch_uses_mocked_pdpyras(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("pdpyras")

    class _Session:
        def __init__(self, token: str) -> None:
            assert token == "tok"

        def rget(self, path: str) -> dict[str, Any]:
            iid = path.rsplit("/", 1)[-1]
            return {
                "title": f"alert {iid}",
                "description": "boom",
                "resolution": "restart",
                "status": "resolved",
            }

    fake.APISession = _Session  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pdpyras", fake)

    report = evaluate_on_pagerduty(
        incident_ids=["P1", "P2"],
        agent_fn=lambda t: "fix",
        judge=_canned_judge(0.5),
        api_token="tok",
    )
    assert report.n_tasks == 2
    assert report.per_task[0].score.value == 0.5


def test_live_fetch_missing_pdpyras(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pdpyras", None)
    with pytest.raises(ConfigError, match="pdpyras is required"):
        pkg._fetch_incidents_via_pdpyras(["P1"], api_token="tok")


def test_incident_from_api_fallbacks() -> None:
    rec = pkg._incident_from_api("P9", {"summary": "s", "body": "b"})
    assert rec.title == "s"
    assert rec.alert_payload == "b"
