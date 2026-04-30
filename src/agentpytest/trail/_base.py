"""Internal building blocks for TRAIL detectors.

This module is private. Public API is exposed via :mod:`agentpytest.trail`.

Design notes
------------

* **Span windowing.** Each detector declares which span kinds it cares about
  via :data:`Detector.span_kinds`; the framework filters first, then asks the
  judge. This keeps cost ~O(N + detectors) rather than O(N * detectors).
* **Judge-first scoring.** Even superficially heuristic detectors (e.g. tool
  call repetition) phrase the question to the judge with the heuristic match
  as evidence — the judge is the arbiter, the heuristic is just the prompt.
* **Determinism.** Detector order is fixed by the registry insertion order;
  rubrics are versioned via ``rubric_version``; severity per detector is fixed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from ..errors import JudgeError
from ..judge import Judge, JudgeEnsemble
from ..models import Span, Trajectory

JudgeLike = Judge | JudgeEnsemble
Tier = Literal["local", "frontier"]
Severity = Literal["low", "medium", "high", "critical"]

# Default model ids per tier. The user is expected to override via an explicit
# ``judge=`` argument; ``tier`` is only a hint when none is supplied.
DEFAULT_LOCAL_MODEL = "ollama/qwen2.5:7b"
DEFAULT_FRONTIER_MODEL = "anthropic/claude-sonnet-4-6"


@dataclass(frozen=True)
class DetectorSpec:
    """Static metadata for a detector.

    Args:
        name: Stable detector name (``"hallucination"``, ...).
        category: One of ``"reasoning"``, ``"execution"``, ``"planning"``.
        question: Yes/no question phrased for the judge. The judge returns
            ``flag = 1`` when the failure is present.
        rubric: Tuned rubric the judge sees as additional context.
        rubric_version: Bump when the rubric meaningfully changes.
        severity: Severity label attached to any emitted :class:`Failure`.
        span_kinds: Span kinds the detector inspects. ``()`` means "all".
        window: ``"all"``, ``"final"`` (last LLM/tool result) or ``"tail"``.
        tail_size: Number of spans for the ``"tail"`` window.
    """

    name: str
    category: Literal["reasoning", "execution", "planning"]
    question: str
    rubric: str
    rubric_version: str
    severity: Severity
    span_kinds: tuple[str, ...] = ()
    window: Literal["all", "final", "tail"] = "all"
    tail_size: int = 12


def select_window(traj: Trajectory, spec: DetectorSpec) -> list[Span]:
    """Return the spans the detector should inspect for ``traj``.

    Args:
        traj: The trajectory.
        spec: Detector spec.

    Returns:
        The (possibly filtered, possibly truncated) span list.

    Example:
        >>> from agentpytest.models import Trajectory, Span
        >>> spans = [Span(span_id=str(i), kind="llm", name="x") for i in range(5)]
        >>> t = Trajectory.from_otel_spans(spans, final_output="o", session_id="s")
        >>> spec = DetectorSpec(
        ...     name="x", category="reasoning", question="q?", rubric="r",
        ...     rubric_version="1", severity="low", window="final",
        ... )
        >>> [s.span_id for s in select_window(t, spec)]
        ['4']
    """
    spans = traj.spans
    if spec.span_kinds:
        spans = [s for s in spans if s.kind in spec.span_kinds]
    if spec.window == "all":
        return list(spans)
    if spec.window == "final":
        return spans[-1:] if spans else []
    if spec.window == "tail":
        return spans[-spec.tail_size :] if spans else []
    return list(spans)  # pragma: no cover - exhaustive Literal


def render_excerpt(spans: Sequence[Span], traj: Trajectory) -> str:
    """Compact JSON excerpt of ``spans`` plus the trajectory's final state.

    Args:
        spans: The windowed span list to send to the judge.
        traj: Source trajectory (for final-state context).

    Returns:
        A canonical JSON string (sorted keys).

    Example:
        >>> from agentpytest.models import Trajectory
        >>> t = Trajectory.from_otel_spans([], final_output="ok", session_id="s")
        >>> isinstance(render_excerpt([], t), str)
        True
    """
    payload = {
        "session": traj.meta.session_id,
        "spans": [s.model_dump() for s in spans],
        "final": traj.final_state.model_dump(),
    }
    return json.dumps(payload, sort_keys=True, default=str)


@dataclass
class JudgedAnswer:
    """One yes/no answer from the judge for a single detector."""

    flag: int
    reasoning: str
    evidence: str = ""
    span_ids: list[str] = field(default_factory=list)


JudgeCallable = Callable[[str, str], JudgedAnswer]
"""``(system, user) -> JudgedAnswer``."""


def _parse_single(content: str) -> JudgedAnswer:
    """Extract a single ``{flag, reasoning, evidence, span_ids}`` JSON object."""
    text = content.strip()
    if text.startswith("```"):
        first_nl = text.find("\n")
        if first_nl != -1:
            text = text[first_nl + 1 :]
        if text.endswith("```"):
            text = text[: -len("```")]
        text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise JudgeError(f"detector judge did not return JSON: {content[:200]!r}")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise JudgeError(f"detector judge JSON invalid: {exc}") from exc
    flag = int(bool(data.get("flag", 0)))
    reasoning = str(data.get("reasoning", "") or "")
    evidence = str(data.get("evidence", "") or "")
    raw_ids = data.get("span_ids", []) or []
    if not isinstance(raw_ids, list):
        raw_ids = []
    span_ids = [str(x) for x in raw_ids]
    return JudgedAnswer(flag=flag, reasoning=reasoning, evidence=evidence, span_ids=span_ids)


def _parse_batch(content: str, names: Sequence[str]) -> dict[str, JudgedAnswer]:
    """Parse a batched response of ``{"results": {name: {...}}}``."""
    text = content.strip()
    if text.startswith("```"):
        first_nl = text.find("\n")
        if first_nl != -1:
            text = text[first_nl + 1 :]
        if text.endswith("```"):
            text = text[: -len("```")]
        text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise JudgeError(f"batched judge did not return JSON: {content[:200]!r}")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise JudgeError(f"batched judge JSON invalid: {exc}") from exc
    results = data.get("results", data)
    if not isinstance(results, dict):
        raise JudgeError("batched judge results was not an object")
    out: dict[str, JudgedAnswer] = {}
    for name in names:
        item = results.get(name)
        if not isinstance(item, dict):
            continue
        flag = int(bool(item.get("flag", 0)))
        reasoning = str(item.get("reasoning", "") or "")
        evidence = str(item.get("evidence", "") or "")
        raw_ids = item.get("span_ids", []) or []
        if not isinstance(raw_ids, list):
            raw_ids = []
        span_ids = [str(x) for x in raw_ids]
        out[name] = JudgedAnswer(
            flag=flag, reasoning=reasoning, evidence=evidence, span_ids=span_ids
        )
    return out


__all__ = [
    "DEFAULT_FRONTIER_MODEL",
    "DEFAULT_LOCAL_MODEL",
    "DetectorSpec",
    "JudgeCallable",
    "JudgeLike",
    "JudgedAnswer",
    "Severity",
    "Tier",
    "_parse_batch",
    "_parse_single",
    "render_excerpt",
    "select_window",
]
