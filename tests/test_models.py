from __future__ import annotations

from agentpytest.models import Span, Trajectory


def test_from_otel_spans_basic() -> None:
    spans = [
        {"span_id": "1", "kind": "tool_call", "name": "search", "agent_name": "A"},
        {"span_id": "2", "kind": "tool_result", "name": "search", "agent_name": "A"},
    ]
    t = Trajectory.from_otel_spans(spans, final_output="done", session_id="s1")
    assert t.meta.session_id == "s1"
    assert t.meta.agents == ["A"]
    assert len(t.spans) == 2
    assert t.final_state.attrs["final_output"] == "done"


def test_excerpt_and_hash_stable() -> None:
    span = Span(span_id="1", kind="llm", name="gen")
    a = Trajectory.from_otel_spans([span], final_output="x", session_id="s")
    b = Trajectory.from_otel_spans([span], final_output="x", session_id="s")
    assert a.content_hash() == b.content_hash()
    assert a.excerpt() == b.excerpt()


def test_excerpt_truncates_long_trajectories() -> None:
    spans = [Span(span_id=str(i), kind="tool_call", name=f"t{i}") for i in range(100)]
    t = Trajectory.from_otel_spans(spans, final_output="x", session_id="s")
    out = t.excerpt(max_spans=5)
    assert isinstance(out, str)
    assert "t0" in out and "t99" in out
