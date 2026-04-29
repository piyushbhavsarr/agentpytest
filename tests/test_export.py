from __future__ import annotations

from agentpytest.export import to_otlp
from agentpytest.models import Span, Trajectory


def test_to_otlp_shape() -> None:
    spans = [Span(span_id="1", kind="tool_call", name="x", agent_name="A")]
    t = Trajectory.from_otel_spans(spans, final_output="ok", session_id="sess-x")
    payload = to_otlp(t)
    rs = payload["resourceSpans"]
    assert len(rs) == 1
    scope_spans = rs[0]["scopeSpans"][0]
    assert scope_spans["spans"][0]["spanId"] == "1"
    keys = [a["key"] for a in scope_spans["spans"][0]["attributes"]]
    assert "agent_name" in keys
