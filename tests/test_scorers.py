from __future__ import annotations

import pytest

from agentpytest.errors import ScorerError
from agentpytest.models import Score, Span, Trajectory
from agentpytest.scorers import (
    composite,
    dependency_order,
    goal_completion,
    llm_judge,
    redundant_call,
    right_args,
    right_tool,
)

from .conftest import make_canned_judge


def _t(*spans: Span) -> Trajectory:
    return Trajectory.from_otel_spans(list(spans), final_output="ok", session_id="s")


def test_right_tool_expected_set_match() -> None:
    t = _t(
        Span(span_id="1", kind="tool_call", name="search"),
        Span(span_id="2", kind="tool_call", name="open"),
    )
    s = right_tool(t, expected=["search"])
    assert s.value == 0.5


def test_right_tool_no_calls_with_expected() -> None:
    t = _t()
    s = right_tool(t, expected=["search"])
    assert s.value == 0.0


def test_right_tool_judge_path() -> None:
    t = _t(Span(span_id="1", kind="tool_call", name="x"))
    j = make_canned_judge(0.85)
    s = right_tool(t, judge=j)
    assert s.value == 0.85


def test_right_tool_requires_judge_or_expected() -> None:
    t = _t()
    with pytest.raises(ScorerError):
        right_tool(t)


def test_right_args_judge_path() -> None:
    t = _t(Span(span_id="1", kind="tool_call", name="x"))
    j = make_canned_judge(0.4)
    assert right_args(t, judge=j).value == 0.4


def test_right_args_requires_judge() -> None:
    with pytest.raises(ScorerError):
        right_args(_t())


def test_redundant_call_detects_duplicates() -> None:
    s1 = Span(span_id="1", kind="tool_call", name="get", attrs={"args": {"id": 1}})
    s2 = Span(span_id="2", kind="tool_call", name="get", attrs={"args": {"id": 1}})
    s3 = Span(span_id="3", kind="tool_call", name="get", attrs={"args": {"id": 2}})
    s = redundant_call(_t(s1, s2, s3))
    assert s.value == pytest.approx(2 / 3)
    assert any(f.kind == "redundant_call" for f in s.failures)


def test_redundant_call_no_calls() -> None:
    assert redundant_call(_t()).value == 1.0


def test_dependency_order_passes() -> None:
    t = _t(
        Span(span_id="1", kind="tool_call", name="diag"),
        Span(span_id="2", kind="tool_call", name="rem"),
    )
    s = dependency_order(t, expected_dag={"diag": [], "rem": ["diag"]})
    assert s.value == 1.0


def test_dependency_order_violation() -> None:
    t = _t(
        Span(span_id="1", kind="tool_call", name="rem"),
        Span(span_id="2", kind="tool_call", name="diag"),
    )
    s = dependency_order(t, expected_dag={"diag": [], "rem": ["diag"]})
    assert s.value == 0.5
    assert s.failures


def test_dependency_order_no_dag() -> None:
    assert dependency_order(_t()).value == 1.0


def test_goal_completion_judge() -> None:
    j = make_canned_judge(0.9)
    assert goal_completion(_t(), judge=j).value == 0.9


def test_goal_completion_no_judge() -> None:
    with pytest.raises(ScorerError):
        goal_completion(_t())


def test_llm_judge_with_rubric() -> None:
    j = make_canned_judge(0.33)
    s = llm_judge.with_rubric("be terse")(_t(), judge=j)
    assert s.value == 0.33


def test_llm_judge_requires_rubric() -> None:
    j = make_canned_judge(0.1)
    with pytest.raises(ScorerError):
        llm_judge(_t(), judge=j)


def test_llm_judge_requires_judge() -> None:
    with pytest.raises(ScorerError):
        llm_judge.with_rubric("r")(_t())


def test_composite_weights() -> None:
    def s1(_t: Trajectory) -> Score:
        return Score(value=0.4)

    def s2(_t: Trajectory) -> Score:
        return Score(value=1.0)

    c = composite([s1, s2], weights=[1.0, 3.0])
    out = c(_t())
    assert out.value == pytest.approx((0.4 + 3.0) / 4.0)


def test_composite_validates_weights() -> None:
    def s1(_t: Trajectory) -> Score:
        return Score(value=0.5)

    with pytest.raises(ScorerError):
        composite([s1], weights=[1.0, 2.0])
    with pytest.raises(ScorerError):
        composite([s1], weights=[0.0])


def test_filter_by_agent() -> None:
    t = _t(
        Span(span_id="1", kind="tool_call", name="a", agent_name="alpha"),
        Span(span_id="2", kind="tool_call", name="b", agent_name="beta"),
    )
    s = right_tool(t, expected=["a"], agent="alpha")
    assert s.value == 1.0
