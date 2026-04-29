"""OTLP export helper.

Serializes a :class:`Trajectory`'s spans into a compact OTLP-shaped dict that
downstream OTel collectors (Phoenix, Langfuse, Weave) accept. Heavy
``opentelemetry-sdk`` integration is intentionally optional — emit a dict and
let the user feed it to whichever exporter their stack uses.
"""

from __future__ import annotations

from typing import Any

from .models import Trajectory


def to_otlp(trajectory: Trajectory) -> dict[str, Any]:
    """Convert a trajectory to an OTLP-shaped resource-spans dict.

    The output follows the public OTLP/JSON shape ``{resourceSpans: [...]}``
    closely enough that an :class:`opentelemetry.sdk` exporter can serialize
    it without modification.

    Example:
        >>> from agentpytest.models import Trajectory
        >>> t = Trajectory.from_otel_spans([], final_output="ok", session_id="sess")
        >>> "resourceSpans" in to_otlp(t)
        True
    """
    spans_payload = [
        {
            "spanId": s.span_id,
            "parentSpanId": s.parent_id,
            "name": s.name,
            "kind": s.kind,
            "startTimeUnixNano": s.start_ns,
            "endTimeUnixNano": s.end_ns,
            "attributes": [
                {"key": "agent_name", "value": {"stringValue": s.agent_name or ""}},
                *[{"key": k, "value": {"stringValue": str(v)}} for k, v in sorted(s.attrs.items())],
            ],
        }
        for s in trajectory.spans
    ]
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "session.id", "value": {"stringValue": trajectory.meta.session_id}},
                        {
                            "key": "service.name",
                            "value": {"stringValue": "agentpytest"},
                        },
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "agentpytest", "version": "0.1.0a0"},
                        "spans": spans_payload,
                    }
                ],
            }
        ]
    }


__all__ = ["to_otlp"]
