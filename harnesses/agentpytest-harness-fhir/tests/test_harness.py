"""Unit tests for :mod:`agentpytest_harness_fhir`."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest
from agentpytest.errors import ConfigError
from agentpytest.harnesses.base import Task
from agentpytest.judge import Judge

import agentpytest_harness_fhir as pkg
from agentpytest_harness_fhir import (
    EncounterRecord,
    FHIRHarness,
    evaluate_on_fhir,
)


def _canned_judge(score: float) -> Judge:
    payload = '{"score": ' + str(score) + ', "reasoning": "ok"}'

    def fn(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": payload}}]}

    return Judge("canned/test", completion_fn=fn)


def _sample(n: int = 1) -> list[EncounterRecord]:
    return [
        EncounterRecord(
            encounter_id=f"enc-{i}",
            title=f"f/u diabetes {i}",
            patient_context="62yo F, A1c 8.1, on metformin",
            outcome="telehealth f/u in 14d; continue metformin",
        )
        for i in range(n)
    ]


def test_list_tasks_empty() -> None:
    assert FHIRHarness([]).list_tasks() == []


def test_list_tasks_populates_prompt() -> None:
    h = FHIRHarness(_sample(2))
    tasks = h.list_tasks()
    assert len(tasks) == 2
    assert "f/u diabetes 0" in tasks[0].description
    assert "62yo F" in tasks[0].description
    assert "Propose" in tasks[0].description


def test_setup_carries_prompt() -> None:
    h = FHIRHarness(_sample(1))
    task = h.list_tasks()[0]
    ctx = h.setup(task)
    assert ctx.attrs["prompt"] == task.description
    h.teardown(ctx)


def test_ground_truth_returns_outcome() -> None:
    h = FHIRHarness(_sample(1))
    gt = h.ground_truth(h.list_tasks()[0])
    assert "telehealth" in gt.attrs["outcome"]


def test_ground_truth_unknown_id_raises() -> None:
    with pytest.raises(ConfigError):
        FHIRHarness(_sample(1)).ground_truth(Task(task_id="nope", title="", description=""))


def test_evaluate_happy_path() -> None:
    report = evaluate_on_fhir(
        agent_fn=lambda t: "schedule telehealth f/u in 2 weeks",
        judge=_canned_judge(0.92),
        encounters=_sample(2),
    )
    assert report.harness == "fhir"
    assert report.n_tasks == 2
    assert report.mean_score == 0.92


def test_evaluate_agent_error_isolated() -> None:
    def boom(_: Task) -> str:
        raise RuntimeError("agent crashed")

    report = evaluate_on_fhir(
        agent_fn=boom,
        judge=_canned_judge(1.0),
        encounters=_sample(1),
    )
    assert report.n_errors == 1
    assert "agent crashed" in report.per_task[0].error


def test_evaluate_requires_agent_fn() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_fhir(
            agent_fn=None,
            judge=_canned_judge(1.0),
            encounters=_sample(1),
        )


def test_evaluate_requires_source() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_fhir(agent_fn=lambda t: "x", judge=_canned_judge(1.0))


def test_evaluate_live_requires_url() -> None:
    with pytest.raises(ConfigError):
        evaluate_on_fhir(
            encounter_ids=["enc-1"],
            agent_fn=lambda t: "x",
            judge=_canned_judge(1.0),
        )


def test_no_egress_blocks_remote_url() -> None:
    with pytest.raises(ConfigError, match="no_egress=True refuses"):
        evaluate_on_fhir(
            encounter_ids=["enc-1"],
            agent_fn=lambda t: "x",
            judge=_canned_judge(1.0),
            fhir_base_url="https://hapi.fhir.org/baseR4",
        )


def test_no_egress_allows_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("fhirclient")
    fake_client = types.ModuleType("fhirclient.client")
    fake_models = types.ModuleType("fhirclient.models")
    fake_encounter = types.ModuleType("fhirclient.models.encounter")

    class _Server:
        pass

    class _FHIRClient:
        def __init__(self, *, settings: dict[str, Any]) -> None:
            assert settings["api_base"].startswith("http://localhost")
            self.server = _Server()

    class _Encounter:
        @staticmethod
        def read(eid: str, _server: Any) -> dict[str, Any]:
            return {
                "type": f"visit {eid}",
                "subject": "patient ctx",
                "outcome": "discharged home",
            }

    fake_client.FHIRClient = _FHIRClient  # type: ignore[attr-defined]
    fake_encounter.Encounter = _Encounter  # type: ignore[attr-defined]
    fake.client = fake_client  # type: ignore[attr-defined]
    fake.models = fake_models  # type: ignore[attr-defined]
    fake_models.encounter = fake_encounter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fhirclient", fake)
    monkeypatch.setitem(sys.modules, "fhirclient.client", fake_client)
    monkeypatch.setitem(sys.modules, "fhirclient.models", fake_models)
    monkeypatch.setitem(sys.modules, "fhirclient.models.encounter", fake_encounter)

    report = evaluate_on_fhir(
        encounter_ids=["enc-1"],
        agent_fn=lambda t: "plan",
        judge=_canned_judge(0.4),
        fhir_base_url="http://localhost:8080/fhir",
    )
    assert report.n_tasks == 1
    assert report.per_task[0].score.value == 0.4


def test_no_egress_false_allows_remote(monkeypatch: pytest.MonkeyPatch) -> None:
    # We don't actually fetch — just make sure validation passes and a
    # missing fhirclient surfaces as ConfigError, proving the code path
    # was entered.
    monkeypatch.setitem(sys.modules, "fhirclient", None)
    with pytest.raises(ConfigError, match="fhirclient is required"):
        evaluate_on_fhir(
            encounter_ids=["enc-1"],
            agent_fn=lambda t: "x",
            judge=_canned_judge(1.0),
            fhir_base_url="https://hapi.fhir.org/baseR4",
            no_egress=False,
        )


def test_encounter_from_resource_dict() -> None:
    rec = pkg._encounter_from_resource(
        "enc-9", {"type": "visit", "subject": "ctx", "outcome": "home"}
    )
    assert rec.title == "visit"
    assert rec.patient_context == "ctx"
    assert rec.outcome == "home"


def test_encounter_from_resource_as_json() -> None:
    class _Res:
        def as_json(self) -> dict[str, Any]:
            return {"type": "v", "subject": "s", "outcome": "o"}

    rec = pkg._encounter_from_resource("enc-1", _Res())
    assert rec.title == "v"


def test_encounter_from_resource_unknown_type() -> None:
    rec = pkg._encounter_from_resource("enc-1", object())
    assert rec.title == ""


def test_is_local_helpers() -> None:
    assert pkg._is_local("http://localhost:8080/x")
    assert pkg._is_local("http://127.0.0.1/x")
    assert not pkg._is_local("https://example.com/x")
