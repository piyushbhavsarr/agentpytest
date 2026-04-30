"""Unit tests for :mod:`agentpytest_harness_salesforce`."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest
from agentpytest.errors import ConfigError
from agentpytest.harnesses.base import Task
from agentpytest.judge import Judge

import agentpytest_harness_salesforce as pkg
from agentpytest_harness_salesforce import (
    OpportunityRecord,
    SalesforceHarness,
    evaluate_on_salesforce,
)


def _canned_judge(score: float) -> Judge:
    payload = '{"score": ' + str(score) + ', "reasoning": "ok"}'

    def fn(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": payload}}]}

    return Judge("canned/test", completion_fn=fn)


def _sample(n: int = 1) -> list[OpportunityRecord]:
    return [
        OpportunityRecord(
            opportunity_id=f"006-{i}",
            name=f"Acme expansion {i}",
            lead_context="enterprise account, 500 seats, evaluating now",
            touches="email, discovery call, proposal, signed",
        )
        for i in range(n)
    ]


def test_list_tasks_empty() -> None:
    assert SalesforceHarness([]).list_tasks() == []


def test_list_tasks_populates_prompt() -> None:
    h = SalesforceHarness(_sample(2))
    tasks = h.list_tasks()
    assert len(tasks) == 2
    assert "Acme expansion 0" in tasks[0].description
    assert "enterprise account" in tasks[0].description
    assert "Propose" in tasks[0].description


def test_setup_carries_prompt() -> None:
    h = SalesforceHarness(_sample(1))
    task = h.list_tasks()[0]
    ctx = h.setup(task)
    assert ctx.attrs["prompt"] == task.description
    h.teardown(ctx)


def test_ground_truth_returns_touches() -> None:
    h = SalesforceHarness(_sample(1))
    gt = h.ground_truth(h.list_tasks()[0])
    assert "discovery call" in gt.attrs["touches"]


def test_ground_truth_unknown_id_raises() -> None:
    with pytest.raises(ConfigError):
        SalesforceHarness(_sample(1)).ground_truth(Task(task_id="nope", title="", description=""))


def test_evaluate_happy_path() -> None:
    report = evaluate_on_salesforce(
        agent_fn=lambda t: "send email; book call; send proposal",
        judge=_canned_judge(0.85),
        opportunities=_sample(3),
    )
    assert report.harness == "salesforce"
    assert report.n_tasks == 3
    assert report.n_errors == 0
    assert report.mean_score == 0.85


def test_evaluate_agent_error_isolated() -> None:
    def boom(_: Task) -> str:
        raise RuntimeError("agent crashed")

    report = evaluate_on_salesforce(
        agent_fn=boom,
        judge=_canned_judge(1.0),
        opportunities=_sample(1),
    )
    assert report.n_errors == 1
    assert "agent crashed" in report.per_task[0].error


def test_evaluate_requires_agent_fn() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_salesforce(
            agent_fn=None,
            judge=_canned_judge(1.0),
            opportunities=_sample(1),
        )


def test_evaluate_requires_source() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_salesforce(agent_fn=lambda t: "x", judge=_canned_judge(1.0))


def test_evaluate_live_requires_credentials() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_salesforce(
            opportunity_ids=["006-1"],
            agent_fn=lambda t: "x",
            judge=_canned_judge(1.0),
            instance_url="https://x",
        )


def test_live_fetch_uses_mocked_simple_salesforce(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("simple_salesforce")

    class _OppShim:
        def get(self, oid: str) -> dict[str, Any]:
            return {
                "Name": f"Deal {oid}",
                "Description": "lead",
                "ActivityHistory": "email; call",
                "StageName": "Closed Won",
            }

    class _Salesforce:
        def __init__(self, **_: Any) -> None:
            self.Opportunity = _OppShim()

    fake.Salesforce = _Salesforce  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "simple_salesforce", fake)

    report = evaluate_on_salesforce(
        opportunity_ids=["006-1", "006-2"],
        agent_fn=lambda t: "plan",
        judge=_canned_judge(0.6),
        instance_url="https://x",
        access_token="tok",
    )
    assert report.n_tasks == 2
    assert report.per_task[0].score.value == 0.6


def test_live_fetch_missing_simple_salesforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "simple_salesforce", None)
    with pytest.raises(ConfigError, match="simple-salesforce is required"):
        pkg._fetch_via_simple_salesforce(["006-1"], instance_url="https://x", access_token="tok")


def test_opportunity_from_api_fallbacks() -> None:
    rec = pkg._opportunity_from_api("006-9", {"Name": "n", "LeadSource": "ls", "Touches": "t"})
    assert rec.lead_context == "ls"
    assert rec.touches == "t"
