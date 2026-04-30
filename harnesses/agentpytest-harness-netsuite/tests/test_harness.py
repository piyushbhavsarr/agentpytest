"""Unit tests for :mod:`agentpytest_harness_netsuite`."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from agentpytest.errors import ConfigError
from agentpytest.harnesses.base import Task
from agentpytest.judge import Judge

import agentpytest_harness_netsuite as pkg
from agentpytest_harness_netsuite import (
    NetSuiteHarness,
    TransactionRecord,
    evaluate_on_netsuite,
)


def _canned_judge(score: float) -> Judge:
    payload = '{"score": ' + str(score) + ', "reasoning": "ok"}'

    def fn(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": payload}}]}

    return Judge("canned/test", completion_fn=fn)


def _sample(n: int = 1) -> list[TransactionRecord]:
    return [
        TransactionRecord(
            transaction_id=f"TXN-{i}",
            title=f"AP Invoice {i}",
            context="vendor=Acme; amount=12000; service period covers next quarter",
            booking="Dr Prepaid Expense 12000 / Cr AP 12000",
            approver="cfo@example.com",
            policy="ASC 606 prepaid recognition",
        )
        for i in range(n)
    ]


def test_list_tasks_empty() -> None:
    assert NetSuiteHarness([]).list_tasks() == []


def test_list_tasks_populates_prompt() -> None:
    h = NetSuiteHarness(_sample(2))
    tasks = h.list_tasks()
    assert len(tasks) == 2
    assert "AP Invoice 0" in tasks[0].description
    assert "vendor=Acme" in tasks[0].description
    assert "ASC 606" in tasks[0].description
    assert "Propose" in tasks[0].description


def test_setup_carries_prompt() -> None:
    h = NetSuiteHarness(_sample(1))
    task = h.list_tasks()[0]
    ctx = h.setup(task)
    assert ctx.attrs["prompt"] == task.description
    h.teardown(ctx)


def test_ground_truth_returns_booking() -> None:
    gt = NetSuiteHarness(_sample(1)).ground_truth(NetSuiteHarness(_sample(1)).list_tasks()[0])
    assert "Prepaid Expense" in gt.attrs["booking"]
    assert gt.attrs["approver"] == "cfo@example.com"


def test_ground_truth_unknown_id_raises() -> None:
    with pytest.raises(ConfigError):
        NetSuiteHarness(_sample(1)).ground_truth(Task(task_id="nope", title="", description=""))


def test_evaluate_happy_path() -> None:
    report = evaluate_on_netsuite(
        agent_fn=lambda t: "debit prepaid 12000, credit AP 12000",
        judge=_canned_judge(0.95),
        transactions=_sample(2),
    )
    assert report.harness == "netsuite"
    assert report.n_tasks == 2
    assert report.mean_score == 0.95


def test_evaluate_agent_error_isolated() -> None:
    def boom(_: Task) -> str:
        raise RuntimeError("agent crashed")

    report = evaluate_on_netsuite(
        agent_fn=boom,
        judge=_canned_judge(1.0),
        transactions=_sample(1),
    )
    assert report.n_errors == 1
    assert "agent crashed" in report.per_task[0].error


def test_evaluate_requires_agent_fn() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_netsuite(
            agent_fn=None,
            judge=_canned_judge(1.0),
            transactions=_sample(1),
        )


def test_evaluate_requires_source() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_netsuite(agent_fn=lambda t: "x", judge=_canned_judge(1.0))


def test_evaluate_live_requires_credentials() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_netsuite(
            transaction_ids=["TXN-1"],
            agent_fn=lambda t: "x",
            judge=_canned_judge(1.0),
            account_id="acc",
        )


def test_live_fetch_uses_mocked_httpx(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        tid = req.url.path.rsplit("/", 1)[-1]
        return httpx.Response(
            200,
            json={
                "tranId": f"AP-{tid}",
                "memo": "vendor=Acme",
                "booking": "Dr X / Cr Y",
                "approver": "cfo@example.com",
                "policy": "ASC 606",
            },
        )

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def patched(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs.setdefault("transport", transport)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", patched)

    report = evaluate_on_netsuite(
        transaction_ids=["TXN-1", "TXN-2"],
        agent_fn=lambda t: "plan",
        judge=_canned_judge(0.7),
        account_id="acc",
        token="tok",
    )
    assert report.n_tasks == 2
    assert report.per_task[0].score.value == 0.7


def test_transaction_from_api_fallbacks() -> None:
    rec = pkg._transaction_from_api("TXN-9", {"title": "t", "context": "c", "journal": "j"})
    assert rec.title == "t"
    assert rec.context == "c"
    assert rec.booking == "j"
