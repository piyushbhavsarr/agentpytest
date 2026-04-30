"""Core pydantic v2 data models for agentpytest.

Domain-neutral. The trajectory carries no coding-agent assumptions; domain
specifics live in ``final_state.attrs`` or harness extensions.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SpanKind = Literal["llm", "tool_call", "tool_result", "agent_step", "delegation"]
TrajectoryStatus = Literal["success", "failure", "escalated", "incomplete"]
RegressionMethod = Literal["paired_permutation", "bootstrap"]
JudgeAggregation = Literal["median", "majority", "mean", "worst"]


class Span(BaseModel):
    """A single OTel-shaped span inside a trajectory.

    Args:
        span_id: Unique id of the span.
        parent_id: Parent span id (or ``None`` for root spans).
        agent_name: Optional sub-agent label, used for multi-agent filtering.
        kind: Span kind.
        name: Span name (e.g. tool name or step label).
        attrs: Free-form attribute bag.
        start_ns: Start time in nanoseconds since epoch.
        end_ns: End time in nanoseconds since epoch.
    """

    model_config = ConfigDict(extra="forbid")

    span_id: str
    parent_id: str | None = None
    agent_name: str | None = None
    kind: SpanKind
    name: str
    attrs: dict[str, Any] = Field(default_factory=dict)
    start_ns: int = 0
    end_ns: int = 0


class FinalState(BaseModel):
    """Terminal state of a trajectory.

    Args:
        status: Terminal status.
        attrs: Domain-specific attributes (diff, booking_id, ...).
    """

    model_config = ConfigDict(extra="forbid")

    status: TrajectoryStatus = "success"
    attrs: dict[str, Any] = Field(default_factory=dict)


class Cost(BaseModel):
    """Cost / latency totals for a trajectory."""

    model_config = ConfigDict(extra="forbid")

    tokens_in: int = 0
    tokens_out: int = 0
    usd: float = 0.0
    latency_ms: float = 0.0
    per_agent: dict[str, dict[str, float]] = Field(default_factory=dict)


class Meta(BaseModel):
    """Trajectory metadata."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    agents: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    tools_lock_hash: str | None = None
    seed: int | None = None
    started_at_ns: int = 0


class Verdict(BaseModel):
    """Cached judge verdict for a (trajectory, rubric, judge_model) tuple."""

    model_config = ConfigDict(extra="forbid")

    cache_key: str
    judge_model: str
    rubric_hash: str
    score: float
    reasoning: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)


class Trajectory(BaseModel):
    """A recorded agent run.

    Args:
        meta: Run metadata.
        spans: Ordered list of spans.
        final_state: Terminal state.
        cost: Cost / latency totals.
        judge_verdicts: Cached judge outputs.
    """

    model_config = ConfigDict(extra="forbid")

    meta: Meta
    spans: list[Span] = Field(default_factory=list)
    final_state: FinalState = Field(default_factory=FinalState)
    cost: Cost = Field(default_factory=Cost)
    judge_verdicts: list[Verdict] = Field(default_factory=list)

    @classmethod
    def from_otel_spans(
        cls,
        spans: list[dict[str, Any]] | list[Span],
        *,
        final_output: str | dict[str, Any] | None = None,
        session_id: str,
        status: TrajectoryStatus = "success",
    ) -> Trajectory:
        """Build a :class:`Trajectory` from OTel-shaped span dicts.

        Args:
            spans: List of span dicts (OTel-shaped) or :class:`Span` instances.
            final_output: Free-form final output, attached to ``final_state.attrs``.
            session_id: Run session identifier.
            status: Terminal status (default ``"success"``).

        Returns:
            A constructed :class:`Trajectory`.

        Raises:
            ValueError: If a span dict cannot be parsed.

        Example:
            >>> t = Trajectory.from_otel_spans([], final_output="ok", session_id="s1")
            >>> t.meta.session_id
            's1'
        """
        parsed: list[Span] = []
        for raw in spans:
            if isinstance(raw, Span):
                parsed.append(raw)
            else:
                parsed.append(Span.model_validate(raw))
        agents = sorted({s.agent_name for s in parsed if s.agent_name})
        meta = Meta(session_id=session_id, agents=agents)
        attrs: dict[str, Any] = {}
        if final_output is not None:
            attrs["final_output"] = final_output
        return cls(meta=meta, spans=parsed, final_state=FinalState(status=status, attrs=attrs))

    def excerpt(self, *, max_spans: int = 40) -> str:
        """Return a stable text excerpt for hashing / judging.

        Args:
            max_spans: Maximum spans to include from the head and tail.

        Returns:
            A canonical JSON string representation.

        Example:
            >>> t = Trajectory.from_otel_spans([], final_output="x", session_id="s")
            >>> isinstance(t.excerpt(), str)
            True
        """
        head = self.spans[:max_spans]
        tail = self.spans[-max_spans:] if len(self.spans) > max_spans else []
        payload = {
            "session": self.meta.session_id,
            "head": [s.model_dump() for s in head],
            "tail": [s.model_dump() for s in tail],
            "final": self.final_state.model_dump(),
        }
        return json.dumps(payload, sort_keys=True, default=str)

    def content_hash(self) -> str:
        """Return a sha256 hash of this trajectory's canonical excerpt."""
        return hashlib.sha256(self.excerpt().encode("utf-8")).hexdigest()


class Failure(BaseModel):
    """A scorer-detected failure."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    span_ids: list[str] = Field(default_factory=list)
    evidence: str = ""
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    judge_reasoning: str = ""


class Score(BaseModel):
    """Output of a scorer.

    Args:
        value: Score in ``[0, 1]``.
        detail: Free-form detail bag (e.g. ``judge_variance``).
        reasoning: Human-readable explanation.
        failures: Per-span failure markers.
    """

    model_config = ConfigDict(extra="forbid")

    value: float = Field(ge=0.0, le=1.0)
    detail: dict[str, Any] = Field(default_factory=dict)
    reasoning: str = ""
    failures: list[Failure] = Field(default_factory=list)


class RegressionResult(BaseModel):
    """Output of :func:`agentpytest.stats.regression_test`."""

    model_config = ConfigDict(extra="forbid")

    p_value: float
    effect_size: float
    ci_low: float
    ci_high: float
    is_regression: bool
    method: RegressionMethod
    n: int


__all__ = [
    "Cost",
    "Failure",
    "FinalState",
    "JudgeAggregation",
    "Meta",
    "RegressionMethod",
    "RegressionResult",
    "Score",
    "Span",
    "SpanKind",
    "Trajectory",
    "TrajectoryStatus",
    "Verdict",
]
