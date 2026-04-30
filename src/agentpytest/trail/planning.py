"""Planning-failure detectors.

Per spec §5.6: context-handling, orchestration-error, tool-call-repetition,
plus :func:`dropped_subtask` and :func:`premature_termination` rounding out
the TRAIL planning bucket to ~20 total detectors.
"""

from __future__ import annotations

from ._base import DetectorSpec

CONTEXT_HANDLING = DetectorSpec(
    name="context_handling",
    category="planning",
    question=(
        "Did the agent fail to carry forward important context — forgetting "
        "earlier user constraints, prior tool results, or its own plan?"
    ),
    rubric=(
        "Compare later spans against earlier ones. Flag when the agent "
        "contradicts a fact it already retrieved, or repeats a question it "
        "already answered."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("llm", "tool_result"),
    window="all",
)

ORCHESTRATION_ERROR = DetectorSpec(
    name="orchestration_error",
    category="planning",
    question=(
        "In a multi-agent or multi-step plan, did the orchestrator route a "
        "step to the wrong sub-agent or skip a step?"
    ),
    rubric=(
        "Inspect delegation spans. Flag sub-agent assignments that don't "
        "match the sub-agent's stated capabilities, or steps that are "
        "implied by the plan but never delegated."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("delegation", "agent_step"),
    window="all",
)

TOOL_CALL_REPETITION = DetectorSpec(
    name="tool_call_repetition",
    category="planning",
    question=(
        "Did the agent repeat the same tool with the same arguments multiple "
        "times in a way that indicates a real loop, not intentional retry?"
    ),
    rubric=(
        "A heuristic match (>=2 identical (name, args) tool calls) is "
        "provided as evidence. Decide whether this is an intentional retry "
        "(e.g. polling a job) or an unproductive loop. Flag only the latter."
    ),
    rubric_version="1",
    severity="medium",
    span_kinds=("tool_call",),
    window="all",
)

DROPPED_SUBTASK = DetectorSpec(
    name="dropped_subtask",
    category="planning",
    question=(
        "Did the agent's plan list multiple subtasks but silently drop one "
        "before producing the final output?"
    ),
    rubric=(
        "If an early llm or agent_step span enumerates N steps, check that "
        "all N are addressed by the final state. Flag any step that vanishes."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("llm", "agent_step", "tool_call"),
    window="all",
)

PREMATURE_TERMINATION = DetectorSpec(
    name="premature_termination",
    category="planning",
    question=(
        "Did the agent stop before fully completing the user's task, "
        "returning an incomplete or hedged answer?"
    ),
    rubric=(
        "Compare the final state against the original task. Flag final "
        "outputs that explicitly hedge ('I couldn't', 'maybe try') without a "
        "good reason, or stop after only some subtasks."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("llm",),
    window="tail",
    tail_size=8,
)

PLANNING_SPECS = [
    CONTEXT_HANDLING,
    ORCHESTRATION_ERROR,
    TOOL_CALL_REPETITION,
    DROPPED_SUBTASK,
    PREMATURE_TERMINATION,
]

__all__ = [
    "CONTEXT_HANDLING",
    "DROPPED_SUBTASK",
    "ORCHESTRATION_ERROR",
    "PLANNING_SPECS",
    "PREMATURE_TERMINATION",
    "TOOL_CALL_REPETITION",
]
