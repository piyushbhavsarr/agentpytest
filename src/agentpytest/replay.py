"""Trajectory fork-and-replay.

Read a cassette, advance up to a given span id, apply a mutation, then call a
user-supplied agent function for the suffix. Output: a new :class:`Trajectory`
plus a structural diff against the original.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from .errors import ReplayError
from .models import Span, Trajectory
from .record import diff_trajectories, read_cassette

MutateFn = Callable[[Span], Span]
SuffixFn = Callable[[list[Span]], tuple[list[Span], dict[str, Any]]]


def fork_from(
    cassette: str | Path,
    *,
    at_span: str,
    mutate: MutateFn,
    agent_fn: SuffixFn | None = None,
) -> tuple[Trajectory, dict[str, Any]]:
    """Fork a recorded trajectory at ``at_span``, apply ``mutate``, return diff.

    Args:
        cassette: Path to the source cassette.
        at_span: Span id to fork at (must exist in the cassette).
        mutate: Callable that returns a replacement span.
        agent_fn: Optional callable that consumes the prefix (with the mutated
            span appended) and returns ``(new_suffix_spans, final_attrs)``.
            If ``None``, the suffix from the cassette is reused unchanged
            after the mutated span.

    Returns:
        ``(new_trajectory, diff)`` where ``diff`` is the dict from
        :func:`agentpytest.record.diff_trajectories`.

    Raises:
        ReplayError: If ``at_span`` is not in the cassette.

    Example:
        >>> import tempfile, os
        >>> from agentpytest.models import Trajectory, Span
        >>> from agentpytest.record import write_cassette
        >>> spans = [Span(span_id="a", kind="tool_call", name="x"),
        ...          Span(span_id="b", kind="tool_call", name="y")]
        >>> t = Trajectory.from_otel_spans(spans, final_output="ok", session_id="s")
        >>> p = os.path.join(tempfile.gettempdir(), "fork.json")
        >>> _ = write_cassette(p, t)
        >>> mut = lambda s: s.model_copy(update={"name": "x2"})
        >>> new, diff = fork_from(p, at_span="a", mutate=mut)
        >>> new.spans[0].name
        'x2'
    """
    base = read_cassette(cassette)
    idx = next((i for i, s in enumerate(base.spans) if s.span_id == at_span), None)
    if idx is None:
        raise ReplayError(f"span {at_span!r} not found in cassette {cassette}")

    prefix = [s.model_copy() for s in base.spans[:idx]]
    target = base.spans[idx]
    mutated = mutate(target)
    if not isinstance(mutated, Span):
        raise ReplayError("mutate(span) must return a Span")
    if mutated.span_id != target.span_id:
        raise ReplayError("mutate(span) must preserve span_id")

    new_spans = [*prefix, mutated]
    final_attrs = dict(base.final_state.attrs)
    if agent_fn is not None:
        suffix, final_attrs = agent_fn(new_spans)
        new_spans.extend(suffix)
    else:
        # reuse the original suffix
        new_spans.extend(s.model_copy() for s in base.spans[idx + 1 :])

    new_traj = Trajectory.from_otel_spans(
        new_spans,
        final_output=final_attrs.get("final_output"),
        session_id=base.meta.session_id + "-fork",
        status=base.final_state.status,
    )
    new_traj.final_state.attrs.update(final_attrs)
    diff = diff_trajectories(base, new_traj)
    return new_traj, diff


__all__ = ["fork_from"]
