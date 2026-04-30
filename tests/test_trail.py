"""Unit tests for ``agentpytest.trail``."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentpytest.errors import JudgeError, ScorerError
from agentpytest.judge import Judge
from agentpytest.models import Span, Trajectory
from agentpytest.scorers import trail_check
from agentpytest.trail import (
    ALL_SPECS,
    DETECTORS,
    SPECS_BY_NAME,
    Failure,
    detect_all,
)
from agentpytest.trail._base import (
    DetectorSpec,
    _parse_batch,
    _parse_single,
    render_excerpt,
    select_window,
)
from agentpytest.trail._judge_io import (
    _resolve_judge,
    call_batch,
    call_single,
    find_cached_verdict,
)
from agentpytest.trail.registry import (
    _heuristic_repeat_evidence,
    _http_loop_evidence,
)

# --------------------------- helpers ---------------------------


def _mock_completion(content: str) -> Callable[..., dict[str, Any]]:
    return lambda **kw: {"choices": [{"message": {"content": content}}]}


def _judge_returning(payload: dict[str, Any]) -> Judge:
    return Judge("mock-model", completion_fn=_mock_completion(json.dumps(payload)))


def _all_yes_judge(detector_names: list[str]) -> Judge:
    payload = {
        "results": {
            n: {
                "flag": 1,
                "reasoning": f"r-{n}",
                "evidence": "ev",
                "span_ids": ["sp1"],
            }
            for n in detector_names
        }
    }
    return _judge_returning(payload)


def _empty_traj() -> Trajectory:
    return Trajectory.from_otel_spans([], final_output="ok", session_id="s")


def _toy_traj() -> Trajectory:
    spans = [
        Span(span_id="a", kind="llm", name="plan"),
        Span(span_id="b", kind="tool_call", name="get", attrs={"args": {"id": 1}}),
        Span(span_id="c", kind="tool_call", name="get", attrs={"args": {"id": 1}}),
        Span(span_id="d", kind="tool_result", name="get_result"),
        Span(span_id="e", kind="llm", name="answer"),
    ]
    return Trajectory.from_otel_spans(spans, final_output="done", session_id="s")


# --------------------------- registry invariants ---------------------------


def test_registry_has_at_least_twenty_detectors() -> None:
    assert len(DETECTORS) >= 20
    assert len(ALL_SPECS) == len(DETECTORS)
    # names unique
    assert len(SPECS_BY_NAME) == len(ALL_SPECS)


def test_registry_categories_cover_all_three() -> None:
    cats = {s.category for s in ALL_SPECS}
    assert cats == {"reasoning", "execution", "planning"}


def test_registry_severities_are_valid() -> None:
    for s in ALL_SPECS:
        assert s.severity in {"low", "medium", "high", "critical"}


def test_each_detector_callable_exposed_under_module() -> None:
    import agentpytest.trail as trail

    for name in DETECTORS:
        assert hasattr(trail, f"detect_{name}")
        assert callable(getattr(trail, f"detect_{name}"))


@given(st.sets(st.sampled_from(sorted(DETECTORS.keys())), min_size=1))
def test_detect_all_only_returns_failures_for_yes_answers(detector_names: set[str]) -> None:
    """Property: ``detect_all`` returns one Failure per yes-flagged detector."""
    j = _all_yes_judge(sorted(detector_names))
    t = _empty_traj()
    fails = detect_all(t, judge=j)
    fired = {f.kind for f in fails}
    assert fired == detector_names


# --------------------------- detect_all paths ---------------------------


def test_detect_all_empty_results_no_failures() -> None:
    j = _judge_returning({"results": {}})
    fails = detect_all(_empty_traj(), judge=j)
    assert fails == []


def test_detect_all_caches_verdicts_on_trajectory() -> None:
    j = _all_yes_judge([s.name for s in ALL_SPECS])
    t = _empty_traj()
    detect_all(t, judge=j)
    # one verdict per detector
    detector_verdicts = [v for v in t.judge_verdicts if v.raw.get("detector")]
    assert len(detector_verdicts) == len(ALL_SPECS)
    # second call should not require the judge — break the judge to verify
    broken = Judge("mock-model", completion_fn=lambda **kw: (_ for _ in ()).throw(RuntimeError()))
    fails2 = detect_all(t, judge=broken)
    assert {f.kind for f in fails2} == set(DETECTORS)


def test_detect_all_falls_back_to_per_detector_when_batch_fails() -> None:
    # First call raises (batched path), retries also raise; per-detector fallback
    # gets a working judge via the same completion_fn — we instead simulate by
    # returning malformed JSON for the batch and well-formed for singles.
    state = {"calls": 0}

    def _fn(**kw: Any) -> dict[str, Any]:
        state["calls"] += 1
        # First call: batched (system prompt has "numbered list of yes/no")
        sys_text = kw["messages"][0]["content"]
        if "numbered list" in sys_text:
            return {"choices": [{"message": {"content": "not json"}}]}
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"flag": 0, "reasoning": "no", "evidence": "", "span_ids": []}
                        )
                    }
                }
            ]
        }

    j = Judge("mock-model", completion_fn=_fn)
    fails = detect_all(_empty_traj(), judge=j)
    assert fails == []
    # Batched failed once + per-detector for each spec
    assert state["calls"] >= 1 + len(ALL_SPECS)


def test_detect_all_categories_filter() -> None:
    j = _all_yes_judge([s.name for s in ALL_SPECS if s.category == "planning"])
    fails = detect_all(_empty_traj(), judge=j, categories=["planning"])
    assert all(SPECS_BY_NAME[f.kind].category == "planning" for f in fails)
    assert {f.kind for f in fails} == {
        s.name for s in ALL_SPECS if s.category == "planning"
    }


def test_detect_all_empty_categories_returns_empty() -> None:
    assert detect_all(_empty_traj(), judge=_judge_returning({}), categories=[]) == []


# --------------------------- single-detector path ---------------------------


def test_detect_single_returns_failure_when_flagged() -> None:
    j = _judge_returning(
        {"flag": 1, "reasoning": "bad", "evidence": "e", "span_ids": ["a"]}
    )
    fn = DETECTORS["hallucination"]
    fails = fn(_toy_traj(), judge=j)
    assert len(fails) == 1
    f = fails[0]
    assert f.kind == "hallucination"
    assert f.span_ids == ["a"]
    assert f.judge_reasoning == "bad"
    assert f.severity == "high"


def test_detect_single_no_failure_when_not_flagged() -> None:
    j = _judge_returning(
        {"flag": 0, "reasoning": "ok", "evidence": "", "span_ids": []}
    )
    assert DETECTORS["format_error"](_empty_traj(), judge=j) == []


def test_detect_single_uses_cached_verdict() -> None:
    j = _judge_returning(
        {"flag": 1, "reasoning": "x", "evidence": "y", "span_ids": ["a"]}
    )
    t = _toy_traj()
    DETECTORS["hallucination"](t, judge=j)
    # break the judge; cache should serve.
    broken = Judge(
        "mock-model", completion_fn=lambda **kw: (_ for _ in ()).throw(RuntimeError())
    )
    fails = DETECTORS["hallucination"](t, judge=broken)
    assert len(fails) == 1


def test_detect_single_default_span_ids_when_judge_omits() -> None:
    j = _judge_returning({"flag": 1, "reasoning": "r", "evidence": "e"})
    t = _toy_traj()
    fails = DETECTORS["format_error"](t, judge=j)  # window=final
    # fallback span_ids = windowed spans
    assert len(fails) == 1
    assert fails[0].span_ids  # non-empty


# --------------------------- tiering ---------------------------


def test_tier_picks_default_model_when_no_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, str] = {}

    def fake_completion(**kw: Any) -> dict[str, Any]:
        seen["model"] = kw["model"]
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"flag": 0, "reasoning": "n", "evidence": "", "span_ids": []}
                        )
                    }
                }
            ]
        }

    import agentpytest.judge as jmod

    monkeypatch.setattr(jmod, "_default_completion", lambda: fake_completion)
    DETECTORS["hallucination"](_empty_traj(), tier="local")
    assert "ollama" in seen["model"]


def test_tier_frontier_uses_frontier_default(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, str] = {}

    def fake_completion(**kw: Any) -> dict[str, Any]:
        seen["model"] = kw["model"]
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"flag": 0, "reasoning": "n", "evidence": "", "span_ids": []}
                        )
                    }
                }
            ]
        }

    import agentpytest.judge as jmod

    monkeypatch.setattr(jmod, "_default_completion", lambda: fake_completion)
    DETECTORS["hallucination"](_empty_traj(), tier="frontier")
    assert "anthropic" in seen["model"]


# --------------------------- windowing ---------------------------


def test_select_window_filters_by_kind() -> None:
    spec = SPECS_BY_NAME["format_error"]
    t = _toy_traj()
    win = select_window(t, spec)
    assert len(win) == 1
    assert win[0].kind == "llm"
    assert win[0].span_id == "e"


def test_select_window_tail_size() -> None:
    spans = [Span(span_id=str(i), kind="llm", name="x") for i in range(20)]
    t = Trajectory.from_otel_spans(spans, final_output="o", session_id="s")
    spec = SPECS_BY_NAME["premature_termination"]  # window="tail", tail_size=8
    win = select_window(t, spec)
    assert len(win) == 8
    assert win[0].span_id == "12"


def test_select_window_all_kinds_no_filter() -> None:
    spec = DetectorSpec(
        name="x",
        category="reasoning",
        question="?",
        rubric="r",
        rubric_version="1",
        severity="low",
    )
    t = _toy_traj()
    assert len(select_window(t, spec)) == len(t.spans)


def test_render_excerpt_is_stable_json() -> None:
    t = _empty_traj()
    a = render_excerpt([], t)
    b = render_excerpt([], t)
    assert a == b
    assert json.loads(a)["session"] == "s"


# --------------------------- parsing ---------------------------


def test_parse_single_strips_fenced_block() -> None:
    a = _parse_single('```json\n{"flag": 1, "reasoning": "r"}\n```')
    assert a.flag == 1
    assert a.reasoning == "r"


def test_parse_single_rejects_non_json() -> None:
    with pytest.raises(JudgeError):
        _parse_single("not json at all")


def test_parse_single_rejects_invalid_json() -> None:
    with pytest.raises(JudgeError):
        _parse_single("{not: valid}")


def test_parse_single_coerces_bad_span_ids() -> None:
    a = _parse_single('{"flag": 1, "span_ids": "not a list"}')
    assert a.span_ids == []


def test_parse_batch_handles_missing_results_object() -> None:
    with pytest.raises(JudgeError):
        _parse_batch("not json", ["a"])


def test_parse_batch_rejects_results_not_object() -> None:
    with pytest.raises(JudgeError):
        _parse_batch('{"results": [1, 2]}', ["a"])


def test_parse_batch_strips_fenced_block() -> None:
    out = _parse_batch('```json\n{"results": {"a": {"flag": 1}}}\n```', ["a"])
    assert out["a"].flag == 1


def test_parse_batch_invalid_json_inside_braces() -> None:
    with pytest.raises(JudgeError):
        _parse_batch("{not json}", ["a"])


def test_parse_batch_coerces_bad_span_ids_in_item() -> None:
    out = _parse_batch(
        '{"results": {"a": {"flag": 1, "span_ids": "nope"}}}', ["a"]
    )
    assert out["a"].span_ids == []


def test_parse_batch_skips_non_dict_items() -> None:
    payload = json.dumps({"results": {"a": "string", "b": {"flag": 1}}})
    out = _parse_batch(payload, ["a", "b"])
    assert "a" not in out
    assert out["b"].flag == 1


# --------------------------- judge io ---------------------------


def test_call_single_retries_then_falls_back_to_fallback_judge() -> None:
    fallback = _judge_returning({"flag": 0, "reasoning": "fb"})
    main_calls = {"n": 0}

    def main_fn(**kw: Any) -> dict[str, Any]:
        main_calls["n"] += 1
        raise RuntimeError("boom")

    main = Judge("main", max_retries=2, completion_fn=main_fn, fallback=fallback)
    spec = SPECS_BY_NAME["hallucination"]
    ans = call_single(main, spec, "excerpt")
    assert ans.flag == 0
    assert main_calls["n"] == 2


def test_call_single_raises_when_no_fallback() -> None:
    j = Judge(
        "main",
        max_retries=1,
        completion_fn=lambda **kw: (_ for _ in ()).throw(RuntimeError("x")),
    )
    spec = SPECS_BY_NAME["hallucination"]
    with pytest.raises(JudgeError):
        call_single(j, spec, "excerpt")


def test_resolve_judge_from_ensemble() -> None:
    a = _judge_returning({"flag": 0})
    b = _judge_returning({"flag": 0})
    ens = Judge.ensemble([a, b])
    assert _resolve_judge(ens) is a


def test_resolve_judge_empty_ensemble_raises() -> None:
    a = _judge_returning({"flag": 0})
    ens = Judge.ensemble([a])
    ens.judges = []  # type: ignore[assignment]
    with pytest.raises(JudgeError):
        _resolve_judge(ens)


def test_call_batch_falls_back_per_detector_on_failure() -> None:
    def _fn(**kw: Any) -> dict[str, Any]:
        sys_text = kw["messages"][0]["content"]
        if "numbered list" in sys_text:
            raise RuntimeError("batch broken")
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps({"flag": 1, "reasoning": "r"})
                    }
                }
            ]
        }

    j = Judge("m", completion_fn=_fn)
    out = call_batch(j, [SPECS_BY_NAME["hallucination"]], "x")
    assert out["hallucination"].flag == 1


# --------------------------- find_cached_verdict ---------------------------


def test_find_cached_verdict_returns_none_when_absent() -> None:
    assert find_cached_verdict(_empty_traj(), "missing-key") is None


# --------------------------- heuristic helpers ---------------------------


def test_heuristic_repeat_evidence_finds_dups() -> None:
    spans = [
        Span(span_id="1", kind="tool_call", name="x", attrs={"args": {"a": 1}}),
        Span(span_id="2", kind="tool_call", name="x", attrs={"args": {"a": 1}}),
    ]
    ev = _heuristic_repeat_evidence(spans)
    assert "x" in ev


def test_heuristic_repeat_evidence_empty_when_no_dups() -> None:
    assert _heuristic_repeat_evidence([Span(span_id="1", kind="llm", name="x")]) == ""


def test_http_loop_evidence_fires_on_3plus() -> None:
    spans = [Span(span_id=str(i), kind="tool_call", name="http_get") for i in range(3)]
    assert "http_get" in _http_loop_evidence(spans)


def test_http_loop_evidence_silent_below_threshold() -> None:
    spans = [Span(span_id=str(i), kind="tool_call", name="http_get") for i in range(2)]
    assert _http_loop_evidence(spans) == ""


# --------------------------- scorer wrapper ---------------------------


def test_trail_check_passes_with_no_failures() -> None:
    j = _judge_returning({"results": {}})
    s = trail_check(_empty_traj(), judge=j)
    assert s.value == 1.0
    assert s.detail["blocking"] == []


def test_trail_check_fails_on_high_severity_by_default() -> None:
    j = _all_yes_judge([s.name for s in ALL_SPECS if s.severity == "high"])
    s = trail_check(_empty_traj(), judge=j)
    assert s.value == 0.0
    assert "hallucination" in s.detail["blocking"]


def test_trail_check_floor_low_blocks_anything() -> None:
    j = _all_yes_judge(["redundant_reasoning"])
    s = trail_check(_empty_traj(), judge=j, severity_floor="low")
    assert s.value == 0.0


def test_trail_check_floor_critical_only_blocks_critical() -> None:
    j = _all_yes_judge(["hallucination"])  # severity high, not critical
    s = trail_check(_empty_traj(), judge=j, severity_floor="critical")
    assert s.value == 1.0


def test_trail_check_unknown_floor_raises() -> None:
    with pytest.raises(ScorerError):
        trail_check(_empty_traj(), judge=_judge_returning({}), severity_floor="bogus")


def test_trail_check_unknown_tier_raises() -> None:
    with pytest.raises(ScorerError):
        trail_check(_empty_traj(), judge=_judge_returning({}), tier="bogus")


# --------------------------- public exports ---------------------------


def test_failure_export() -> None:
    assert Failure is __import__("agentpytest").Failure


def test_detect_all_doctest_example_output() -> None:
    j = _judge_returning({"results": {}})
    assert detect_all(_empty_traj(), judge=j) == []
