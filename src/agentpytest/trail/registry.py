"""Detector registry, span-window heuristics, and the public ``detect_*`` API.

The registry is built once at import time from the per-category spec lists,
in a fixed order. ``DETECTORS`` maps each detector name to a callable with
the signature ``(trajectory, *, judge=None, tier="local") -> list[Failure]``,
suitable for plugin discovery.

Cost discipline: :func:`detect_all` issues a single batched judge call by
default, falling back to per-detector judging if the batched call errors.
Re-runs are cheap because each detector's verdict is cached on the trajectory
under a content-addressed key (rubric+excerpt+model).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from typing import Literal

from ..judge import Judge
from ..models import Failure, Span, Trajectory
from ._base import (
    DEFAULT_FRONTIER_MODEL,
    DEFAULT_LOCAL_MODEL,
    DetectorSpec,
    JudgedAnswer,
    JudgeLike,
    Tier,
    render_excerpt,
    select_window,
)
from ._judge_io import (
    _batch_cache_key,
    _detector_cache_key,
    call_batch,
    call_single,
    find_cached_verdict,
    store_verdict,
    verdict_to_answer,
)
from .execution import EXECUTION_SPECS
from .planning import PLANNING_SPECS, TOOL_CALL_REPETITION
from .reasoning import REASONING_SPECS

ALL_SPECS: list[DetectorSpec] = [*REASONING_SPECS, *EXECUTION_SPECS, *PLANNING_SPECS]
SPECS_BY_NAME: dict[str, DetectorSpec] = {s.name: s for s in ALL_SPECS}


def _resolve_judge(judge: JudgeLike | None, tier: Tier) -> JudgeLike:
    """Return ``judge`` if given, else build a tier-default :class:`Judge`."""
    if judge is not None:
        return judge
    model = DEFAULT_LOCAL_MODEL if tier == "local" else DEFAULT_FRONTIER_MODEL
    return Judge(model)


def _heuristic_repeat_evidence(spans: Iterable[Span]) -> str:
    """Find any (name, args) duplicate among tool_call spans for evidence prefix."""
    import json as _json

    seen: dict[tuple[str, str], int] = {}
    dups: list[str] = []
    for s in spans:
        if s.kind != "tool_call":
            continue
        args = s.attrs.get("args", s.attrs.get("input", {}))
        key = (s.name, _json.dumps(args, sort_keys=True, default=str))
        seen[key] = seen.get(key, 0) + 1
        if seen[key] >= 2 and seen[key] == 2:
            dups.append(s.name)
    if not dups:
        return ""
    return "heuristic match: repeated tool calls -> " + ", ".join(sorted(set(dups)))


def _http_loop_evidence(spans: Iterable[Span]) -> str:
    pat = re.compile(r"http|fetch|request|^(get|post|put|delete)$", re.IGNORECASE)
    counts: dict[str, int] = {}
    for s in spans:
        if s.kind != "tool_call":
            continue
        if pat.search(s.name):
            counts[s.name] = counts.get(s.name, 0) + 1
    hot = [n for n, c in counts.items() if c >= 3]
    if not hot:
        return ""
    return "heuristic match: repeated HTTP-like calls -> " + ", ".join(sorted(hot))


def _augment_excerpt(spec: DetectorSpec, excerpt: str, traj: Trajectory) -> str:
    """Prepend a heuristic evidence hint for detectors that need one."""
    if spec.name == "tool_call_repetition":
        ev = _heuristic_repeat_evidence(traj.spans)
    elif spec.name == "http_loop":
        ev = _http_loop_evidence(traj.spans)
    else:
        ev = ""
    if ev:
        return f"# Heuristic\n{ev}\n\n{excerpt}"
    return excerpt


def _to_failure(spec: DetectorSpec, ans: JudgedAnswer, windowed: Sequence[Span]) -> Failure:
    span_ids = ans.span_ids or [s.span_id for s in windowed]
    return Failure(
        kind=spec.name,
        span_ids=span_ids,
        evidence=ans.evidence,
        severity=spec.severity,
        judge_reasoning=ans.reasoning,
    )


def _detect_one(
    spec: DetectorSpec,
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None,
    tier: Tier,
) -> list[Failure]:
    j = _resolve_judge(judge, tier)
    windowed = select_window(trajectory, spec)
    excerpt = _augment_excerpt(spec, render_excerpt(windowed, trajectory), trajectory)
    cache_key = _detector_cache_key(j.model, spec, excerpt)
    cached = find_cached_verdict(trajectory, cache_key)
    if cached is not None:
        ans = verdict_to_answer(cached)
    else:
        ans = call_single(j, spec, excerpt)
        store_verdict(
            trajectory,
            cache_key=cache_key,
            model=j.model,
            rubric=spec.rubric,
            rubric_version=spec.rubric_version,
            answer=ans,
            detector_name=spec.name,
        )
    if ans.flag:
        return [_to_failure(spec, ans, windowed)]
    return []


def _make_detector(spec: DetectorSpec) -> Callable[..., list[Failure]]:
    """Build the public ``detect_<name>`` callable for a spec."""

    def _fn(
        trajectory: Trajectory,
        *,
        judge: JudgeLike | None = None,
        tier: Tier = "local",
    ) -> list[Failure]:
        return _detect_one(spec, trajectory, judge=judge, tier=tier)

    _fn.__name__ = f"detect_{spec.name}"
    _fn.__qualname__ = f"detect_{spec.name}"
    _fn.__doc__ = (
        f"Detect ``{spec.name}`` ({spec.category}; severity={spec.severity}).\n\n"
        f"    Args:\n"
        f"        trajectory: Trajectory to inspect.\n"
        f"        judge: Optional judge override; defaults to the tier model.\n"
        f"        tier: ``'local'`` (cheap, default) or ``'frontier'``.\n\n"
        f"    Returns:\n"
        f"        A list of :class:`Failure` (empty if the detector does not fire).\n\n"
        f"    Raises:\n"
        f"        JudgeError: If the judge call fails after retries.\n\n"
        f"    Example:\n"
        f"        >>> callable({_fn.__name__})\n"
        f"        True\n"
    )
    return _fn


# Public detect_* callables, in registry order.
DETECTORS: dict[str, Callable[..., list[Failure]]] = {
    spec.name: _make_detector(spec) for spec in ALL_SPECS
}


def detect_all(
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None = None,
    tier: Tier = "local",
    categories: Sequence[Literal["reasoning", "execution", "planning"]] | None = None,
) -> list[Failure]:
    """Run every detector (or a category subset) in one batched judge call.

    Issues a single batched call against the trajectory's full excerpt.
    Per-detector verdicts are then cached individually so that subsequent
    targeted ``detect_<name>`` calls reuse the answer.

    Args:
        trajectory: Trajectory to inspect.
        judge: Optional judge override; defaults to the tier model.
        tier: ``"local"`` (cheap, default) or ``"frontier"``.
        categories: Optional restriction to a subset of categories.

    Returns:
        A list of :class:`Failure` aggregating every detector that fired,
        in registry order.

    Raises:
        JudgeError: If both batched and per-detector judging fail.

    Example:
        >>> from agentpytest.models import Trajectory
        >>> from agentpytest.judge import Judge
        >>> j = Judge("m", completion_fn=lambda **kw: {
        ...     "choices": [{"message": {"content": '{"results": {}}'}}]
        ... })
        >>> t = Trajectory.from_otel_spans([], final_output="o", session_id="s")
        >>> detect_all(t, judge=j)
        []
    """
    j = _resolve_judge(judge, tier)
    specs = [s for s in ALL_SPECS if categories is None or s.category in categories]
    if not specs:
        return []

    full_excerpt = render_excerpt(trajectory.spans, trajectory)
    batch_key = _batch_cache_key(j.model, specs, full_excerpt)

    # Filter out detectors that already have a cached per-detector verdict.
    pending: list[DetectorSpec] = []
    cached_answers: dict[str, JudgedAnswer] = {}
    for spec in specs:
        windowed = select_window(trajectory, spec)
        excerpt = _augment_excerpt(spec, render_excerpt(windowed, trajectory), trajectory)
        ck = _detector_cache_key(j.model, spec, excerpt)
        v = find_cached_verdict(trajectory, ck)
        if v is not None:
            cached_answers[spec.name] = verdict_to_answer(v)
        else:
            pending.append(spec)

    answers: dict[str, JudgedAnswer] = dict(cached_answers)
    if pending:
        batched = call_batch(j, pending, full_excerpt)
        for spec in pending:
            ans = batched.get(spec.name)
            if ans is None:
                # Treat missing entries as "no failure" but do not cache them
                # (the judge may have skipped due to truncation).
                ans = JudgedAnswer(flag=0, reasoning="no answer from batched judge")
            else:
                # Cache via the per-detector key so future targeted calls reuse it.
                windowed = select_window(trajectory, spec)
                excerpt = _augment_excerpt(
                    spec, render_excerpt(windowed, trajectory), trajectory
                )
                ck = _detector_cache_key(j.model, spec, excerpt)
                if find_cached_verdict(trajectory, ck) is None:
                    store_verdict(
                        trajectory,
                        cache_key=ck,
                        model=j.model,
                        rubric=spec.rubric,
                        rubric_version=spec.rubric_version,
                        answer=ans,
                        detector_name=spec.name,
                    )
            answers[spec.name] = ans

    failures: list[Failure] = []
    for spec in specs:
        ans = answers.get(spec.name)
        if ans is None or not ans.flag:
            continue
        windowed = select_window(trajectory, spec)
        failures.append(_to_failure(spec, ans, windowed))
    # Reference batch_key for cache-write side-effects on future tooling.
    _ = batch_key
    # Reference TOOL_CALL_REPETITION so static analyzers don't drop the import.
    _ = TOOL_CALL_REPETITION
    return failures


__all__ = [
    "ALL_SPECS",
    "DETECTORS",
    "SPECS_BY_NAME",
    "detect_all",
]
