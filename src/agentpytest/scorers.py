"""Universal scorers (v0.1).

Each scorer follows the contract::

    scorer(trajectory, *, judge=None, agent=None, **opts) -> Score

Scorers in this module:

* :func:`right_tool` — judge-driven, was the chosen tool appropriate?
* :func:`right_args` — judge-driven, were the args sensible?
* :func:`redundant_call` — heuristic, no judgment.
* :func:`dependency_order` — heuristic over a span DAG.
* :func:`goal_completion` — judge-driven over the final state.
* :func:`llm_judge` — generic rubric runner; use ``.with_rubric(...)``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .errors import ScorerError
from .judge import Judge, JudgeEnsemble
from .models import Failure, Score, Span, Trajectory

JudgeLike = Judge | JudgeEnsemble


def _filter_spans(traj: Trajectory, *, agent: str | None) -> list[Span]:
    if agent is None:
        return list(traj.spans)
    return [s for s in traj.spans if s.agent_name == agent]


def _tool_calls(spans: Iterable[Span]) -> list[Span]:
    return [s for s in spans if s.kind == "tool_call"]


def _require_judge(judge: JudgeLike | None, name: str) -> JudgeLike:
    if judge is None:
        raise ScorerError(f"{name} requires a judge=")
    return judge


_RIGHT_TOOL_RUBRIC = (
    "Score from 0 to 1 how appropriate the tools the agent invoked were for "
    "the task. 1 means every tool call was reasonable; 0 means the agent "
    "consistently used the wrong tools. Penalize obviously irrelevant tools."
)


def right_tool(
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None = None,
    agent: str | None = None,
    expected: list[str] | None = None,
    rubric: str | None = None,
) -> Score:
    """Score whether the agent used appropriate tools.

    Args:
        trajectory: Trajectory under evaluation.
        judge: A judge or ensemble.
        agent: Restrict to spans from this sub-agent.
        expected: If supplied, fall back to a strict set-membership check.
        rubric: Optional rubric override.

    Returns:
        A :class:`Score` in ``[0, 1]``.

    Raises:
        ScorerError: If neither ``judge`` nor ``expected`` is provided.

    Example:
        >>> from agentpytest.models import Trajectory, Span
        >>> spans = [Span(span_id="1", kind="tool_call", name="search")]
        >>> t = Trajectory.from_otel_spans(spans, final_output="ok", session_id="s")
        >>> right_tool(t, expected=["search"]).value
        1.0
    """
    spans = _filter_spans(trajectory, agent=agent)
    calls = _tool_calls(spans)

    if expected is not None:
        if not calls:
            return Score(value=0.0, reasoning="no tool calls", detail={"expected": expected})
        used = [c.name for c in calls]
        ok = sum(1 for u in used if u in expected)
        value = ok / len(used)
        return Score(
            value=value,
            reasoning=f"{ok}/{len(used)} matched expected set",
            detail={"used": used, "expected": expected},
        )

    j = _require_judge(judge, "right_tool")
    verdict = j.score_trajectory(trajectory, rubric=rubric or _RIGHT_TOOL_RUBRIC)
    return Score(
        value=verdict.score,
        reasoning=verdict.reasoning,
        detail={"judge_model": verdict.judge_model, **verdict.raw},
    )


_RIGHT_ARGS_RUBRIC = (
    "Score from 0 to 1 how reasonable the *arguments* of each tool call were "
    "given the task. Penalize hallucinated identifiers, missing required "
    "fields, or arguments that contradict the task."
)


def right_args(
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None = None,
    agent: str | None = None,
    rubric: str | None = None,
) -> Score:
    """Score whether tool-call arguments were reasonable. Judge-driven.

    Example:
        >>> from agentpytest.models import Trajectory
        >>> t = Trajectory.from_otel_spans([], final_output="x", session_id="s")
        >>> from agentpytest.judge import Judge
        >>> j = Judge("m", completion_fn=lambda **kw: {
        ...   "choices": [{"message": {"content": '{"score": 0.7, "reasoning": "ok"}'}}]
        ... })
        >>> right_args(t, judge=j).value
        0.7
    """
    j = _require_judge(judge, "right_args")
    _ = _filter_spans(trajectory, agent=agent)
    verdict = j.score_trajectory(trajectory, rubric=rubric or _RIGHT_ARGS_RUBRIC)
    return Score(
        value=verdict.score,
        reasoning=verdict.reasoning,
        detail={"judge_model": verdict.judge_model, **verdict.raw},
    )


def _call_signature(span: Span) -> tuple[str, str]:
    """Stable (name, args-canonical-json) signature for a tool call."""
    import json

    args = span.attrs.get("args", span.attrs.get("input", {}))
    return span.name, json.dumps(args, sort_keys=True, default=str)


def redundant_call(
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None = None,
    agent: str | None = None,
) -> Score:
    """Heuristic: penalize repeated identical tool calls.

    Score is ``1 - duplicates / total_calls``. Identical calls are detected by
    ``(name, args)`` signature.

    Example:
        >>> from agentpytest.models import Trajectory, Span
        >>> spans = [
        ...     Span(span_id="1", kind="tool_call", name="get", attrs={"args": {"id": 1}}),
        ...     Span(span_id="2", kind="tool_call", name="get", attrs={"args": {"id": 1}}),
        ... ]
        >>> t = Trajectory.from_otel_spans(spans, final_output="x", session_id="s")
        >>> redundant_call(t).value
        0.5
    """
    spans = _filter_spans(trajectory, agent=agent)
    calls = _tool_calls(spans)
    if not calls:
        return Score(value=1.0, reasoning="no tool calls")
    seen: dict[tuple[str, str], list[str]] = {}
    duplicates: list[Failure] = []
    dup_count = 0
    for c in calls:
        key = _call_signature(c)
        if key in seen:
            dup_count += 1
            duplicates.append(
                Failure(
                    kind="redundant_call",
                    span_ids=[*seen[key], c.span_id],
                    evidence=f"repeat of {c.name}",
                    severity="low",
                )
            )
            seen[key].append(c.span_id)
        else:
            seen[key] = [c.span_id]
    value = max(0.0, 1.0 - dup_count / len(calls))
    return Score(
        value=value,
        reasoning=f"{dup_count}/{len(calls)} redundant calls",
        detail={"duplicates": dup_count, "total": len(calls)},
        failures=duplicates,
    )


def dependency_order(
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None = None,
    agent: str | None = None,
    expected_dag: Mapping[str, list[str]] | None = None,
) -> Score:
    """Heuristic: was the tool ordering consistent with ``expected_dag``?

    ``expected_dag`` maps a tool name to its list of prerequisite tool names.
    A violation is any call to ``T`` before all of its prerequisites have been
    invoked at least once.

    Example:
        >>> from agentpytest.models import Trajectory, Span
        >>> spans = [
        ...     Span(span_id="1", kind="tool_call", name="diagnose"),
        ...     Span(span_id="2", kind="tool_call", name="remediate"),
        ... ]
        >>> t = Trajectory.from_otel_spans(spans, final_output="x", session_id="s")
        >>> dependency_order(t, expected_dag={"diagnose": [], "remediate": ["diagnose"]}).value
        1.0
    """
    if expected_dag is None:
        return Score(value=1.0, reasoning="no expected_dag given; trivially passing")
    spans = _filter_spans(trajectory, agent=agent)
    calls = _tool_calls(spans)
    invoked: set[str] = set()
    violations: list[Failure] = []
    total = 0
    for c in calls:
        prereqs = expected_dag.get(c.name)
        if prereqs is None:
            invoked.add(c.name)
            continue
        total += 1
        missing = [p for p in prereqs if p not in invoked]
        if missing:
            violations.append(
                Failure(
                    kind="dependency_order",
                    span_ids=[c.span_id],
                    evidence=f"{c.name} missing prereqs {missing}",
                    severity="high",
                )
            )
        invoked.add(c.name)
    if total == 0:
        return Score(value=1.0, reasoning="no constrained calls observed")
    ok = total - len(violations)
    return Score(
        value=ok / total,
        reasoning=f"{ok}/{total} constrained calls satisfied prereqs",
        failures=violations,
    )


_GOAL_RUBRIC = (
    "Score from 0 to 1 how completely the agent achieved the user's goal "
    "based on the trajectory's final state. 1 means fully done; 0 means not "
    "done at all. Reward partial progress proportionally."
)


def goal_completion(
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None = None,
    agent: str | None = None,
    rubric: str | None = None,
) -> Score:
    """Score how completely the trajectory achieved its goal. Judge-driven.

    Example:
        >>> from agentpytest.judge import Judge
        >>> from agentpytest.models import Trajectory
        >>> j = Judge("m", completion_fn=lambda **kw: {
        ...   "choices": [{"message": {"content": '{"score": 0.9, "reasoning": "done"}'}}]
        ... })
        >>> t = Trajectory.from_otel_spans([], final_output="ok", session_id="s")
        >>> goal_completion(t, judge=j).value
        0.9
    """
    j = _require_judge(judge, "goal_completion")
    verdict = j.score_trajectory(trajectory, rubric=rubric or _GOAL_RUBRIC)
    return Score(
        value=verdict.score,
        reasoning=verdict.reasoning,
        detail={"judge_model": verdict.judge_model, **verdict.raw},
    )


class _LLMJudgeScorer:
    """Generic rubric runner. Use :meth:`with_rubric` to bind a rubric."""

    def __init__(self, rubric: str | None = None) -> None:
        self._rubric = rubric

    def with_rubric(self, rubric: str) -> _LLMJudgeScorer:
        """Return a new scorer bound to ``rubric``."""
        return _LLMJudgeScorer(rubric)

    def __call__(
        self,
        trajectory: Trajectory,
        *,
        judge: JudgeLike | None = None,
        agent: str | None = None,
        rubric: str | None = None,
    ) -> Score:
        """Run ``judge`` against ``rubric`` and return a :class:`Score`.

        Example:
            >>> from agentpytest.judge import Judge
            >>> from agentpytest.models import Trajectory
            >>> j = Judge("m", completion_fn=lambda **kw: {
            ...   "choices": [{"message": {"content": '{"score": 0.3, "reasoning": "x"}'}}]
            ... })
            >>> s = llm_judge.with_rubric("be terse")(
            ...     Trajectory.from_otel_spans([], final_output="ok", session_id="s"), judge=j)
            >>> s.value
            0.3
        """
        j = _require_judge(judge, "llm_judge")
        eff = rubric or self._rubric
        if not eff:
            raise ScorerError("llm_judge requires a rubric (use .with_rubric(...))")
        verdict = j.score_trajectory(trajectory, rubric=eff)
        return Score(
            value=verdict.score,
            reasoning=verdict.reasoning,
            detail={"judge_model": verdict.judge_model, **verdict.raw},
        )


llm_judge = _LLMJudgeScorer()


def composite(
    scorers: list[Any],
    *,
    weights: list[float] | None = None,
) -> Any:
    """Combine scorers into a weighted-mean composite scorer.

    Each entry in ``scorers`` is a zero-argument callable: ``lambda traj: scorer(traj, ...)``.

    Example:
        >>> from agentpytest.models import Score
        >>> def s1(_t): return Score(value=0.5)
        >>> def s2(_t): return Score(value=1.0)
        >>> c = composite([s1, s2], weights=[1.0, 1.0])
        >>> round(c(None).value, 2)
        0.75
    """
    if weights is None:
        weights = [1.0] * len(scorers)
    if len(weights) != len(scorers):
        raise ScorerError("weights length must match scorers length")
    total_w = float(sum(weights))
    if total_w <= 0:
        raise ScorerError("composite weights must sum > 0")

    def _composite(trajectory: Trajectory) -> Score:
        parts = [s(trajectory) for s in scorers]
        v = sum(p.value * w for p, w in zip(parts, weights, strict=True)) / total_w
        return Score(
            value=float(v),
            reasoning=f"composite of {len(parts)} scorers",
            detail={"parts": [p.value for p in parts], "weights": weights},
        )

    return _composite


def trail_check(
    trajectory: Trajectory,
    *,
    judge: JudgeLike | None = None,
    tier: str = "local",
    severity_floor: str = "high",
) -> Score:
    """Run all TRAIL detectors and report pass/fail as a :class:`Score`.

    Args:
        trajectory: Trajectory under evaluation.
        judge: Optional judge; defaults to the tier model.
        tier: ``"local"`` (default, cheap) or ``"frontier"``.
        severity_floor: Severity at or above which a failure causes the score
            to drop to ``0.0``. One of ``"low" | "medium" | "high" | "critical"``.

    Returns:
        A :class:`Score` with ``value=1.0`` if no failure at-or-above the
        floor was found, else ``0.0``. ``detail["failures"]`` carries the
        full list (any severity) as plain dicts.

    Raises:
        ScorerError: If ``severity_floor`` is not one of the four levels.

    Example:
        >>> from agentpytest.models import Trajectory
        >>> from agentpytest.judge import Judge
        >>> j = Judge("m", completion_fn=lambda **kw: {
        ...     "choices": [{"message": {"content": '{"results": {}}'}}]
        ... })
        >>> t = Trajectory.from_otel_spans([], final_output="ok", session_id="s")
        >>> trail_check(t, judge=j).value
        1.0
    """
    levels = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    if severity_floor not in levels:
        raise ScorerError(f"unknown severity_floor: {severity_floor!r}")
    if tier not in ("local", "frontier"):
        raise ScorerError(f"unknown tier: {tier!r}")
    from .trail import detect_all

    failures = detect_all(trajectory, judge=judge, tier=tier)  # type: ignore[arg-type]
    floor = levels[severity_floor]
    blocking = [f for f in failures if levels[f.severity] >= floor]
    return Score(
        value=0.0 if blocking else 1.0,
        reasoning=(
            f"{len(blocking)} blocking failure(s) "
            f"(severity >= {severity_floor}); {len(failures)} total"
        ),
        detail={
            "failures": [f.model_dump() for f in failures],
            "blocking": [f.kind for f in blocking],
        },
        failures=failures,
    )


__all__ = [
    "composite",
    "dependency_order",
    "goal_completion",
    "llm_judge",
    "redundant_call",
    "right_args",
    "right_tool",
    "trail_check",
]
