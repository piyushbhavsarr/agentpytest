"""CLI tests for ``agentpytest trail run``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from agentpytest.cli import app
from agentpytest.models import Span, Trajectory
from agentpytest.record import write_cassette


def _make_cassette(tmp_path: Path) -> Path:
    spans = [Span(span_id="a", kind="llm", name="plan")]
    t = Trajectory.from_otel_spans(spans, final_output="o", session_id="s")
    p = tmp_path / "c.json"
    write_cassette(p, t)
    return p


def _patch_completion(monkeypatch: pytest.MonkeyPatch, content: str) -> None:
    import agentpytest.judge as jmod

    def fake_completion(**kw: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": content}}]}

    monkeypatch.setattr(jmod, "_default_completion", lambda: fake_completion)


def test_trail_run_no_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = _make_cassette(tmp_path)
    _patch_completion(monkeypatch, json.dumps({"results": {}}))
    r = CliRunner().invoke(app, ["trail", "run", "--cassette", str(p), "--judge", "mock-model"])
    assert r.exit_code == 0
    assert "no failures detected" in r.stdout


def test_trail_run_high_failure_exits_nonzero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = _make_cassette(tmp_path)
    payload = {
        "results": {
            "hallucination": {
                "flag": 1,
                "reasoning": "made up id",
                "evidence": "foo",
                "span_ids": ["a"],
            }
        }
    }
    _patch_completion(monkeypatch, json.dumps(payload))
    r = CliRunner().invoke(app, ["trail", "run", "--cassette", str(p), "--judge", "mock-model"])
    assert r.exit_code == 1
    assert "hallucination" in r.stdout
    assert "blocking" in r.stdout


def test_trail_run_low_severity_does_not_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = _make_cassette(tmp_path)
    payload = {
        "results": {
            "redundant_reasoning": {
                "flag": 1,
                "reasoning": "rep",
                "evidence": "",
                "span_ids": [],
            }
        }
    }
    _patch_completion(monkeypatch, json.dumps(payload))
    r = CliRunner().invoke(
        app,
        ["trail", "run", "--cassette", str(p), "--judge", "mock-model", "--fail-on", "high"],
    )
    assert r.exit_code == 0
    assert "redundant_reasoning" in r.stdout


def test_trail_run_bad_tier(tmp_path: Path) -> None:
    p = _make_cassette(tmp_path)
    r = CliRunner().invoke(app, ["trail", "run", "--cassette", str(p), "--tier", "wat"])
    assert r.exit_code == 2


def test_trail_run_bad_fail_on(tmp_path: Path) -> None:
    p = _make_cassette(tmp_path)
    r = CliRunner().invoke(app, ["trail", "run", "--cassette", str(p), "--fail-on", "wat"])
    assert r.exit_code == 2


def test_trail_run_missing_cassette(tmp_path: Path) -> None:
    r = CliRunner().invoke(app, ["trail", "run", "--cassette", str(tmp_path / "nope.json")])
    assert r.exit_code == 2


def test_trail_run_judge_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = _make_cassette(tmp_path)
    # batched returns malformed; per-detector also fails -> JudgeError surfaces
    _patch_completion(monkeypatch, "not json")
    r = CliRunner().invoke(app, ["trail", "run", "--cassette", str(p), "--judge", "mock-model"])
    # detect_all swallows individual JudgeErrors -> returns []; exit 0
    assert r.exit_code == 0


def test_trail_run_uses_tier_default_when_no_judge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = _make_cassette(tmp_path)
    seen: dict[str, str] = {}

    import agentpytest.judge as jmod

    def fake_completion(**kw: Any) -> dict[str, Any]:
        seen["model"] = kw["model"]
        return {"choices": [{"message": {"content": json.dumps({"results": {}})}}]}

    monkeypatch.setattr(jmod, "_default_completion", lambda: fake_completion)
    r = CliRunner().invoke(app, ["trail", "run", "--cassette", str(p), "--tier", "frontier"])
    assert r.exit_code == 0
    assert "anthropic" in seen.get("model", "")
