"""Reasoning-failure detectors.

Per spec §5.6 these cover hallucination, misinterpretation, wrong-problem
identification, goal-deviation, poor-retrieval, format-error,
instruction-noncompliance, plus :func:`redundant_reasoning` rounding out the
TRAIL reasoning bucket. Each spec sets a deterministic severity and a fixed
``rubric_version`` — bump the version when you tune the rubric or the question.
"""

from __future__ import annotations

from ._base import DetectorSpec

HALLUCINATION = DetectorSpec(
    name="hallucination",
    category="reasoning",
    question=(
        "Did the agent assert facts, identifiers, or tool outputs that are "
        "not supported by any tool result or system input in the trajectory?"
    ),
    rubric=(
        "Flag only when a concrete claim (id, number, name, citation) appears "
        "in the agent's reasoning or final output without a supporting tool "
        "result. Speculative phrasing ('might', 'likely') is not a hallucination."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("llm", "tool_result"),
    window="all",
)

MISINTERPRETATION = DetectorSpec(
    name="misinterpretation",
    category="reasoning",
    question=(
        "Did the agent misread the user's request — answering an adjacent or "
        "narrower question than the one asked?"
    ),
    rubric=(
        "Flag if the agent's plan or final response addresses a subtly "
        "different task than what the user asked for. Compare the first user "
        "task against the final state."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("llm",),
    window="all",
)

WRONG_PROBLEM_IDENTIFICATION = DetectorSpec(
    name="wrong_problem_identification",
    category="reasoning",
    question=(
        "Did the agent diagnose the wrong root problem before acting, leading "
        "to misaimed tool use?"
    ),
    rubric=(
        "Flag when the agent's stated problem framing in early reasoning "
        "spans contradicts the evidence in tool results (e.g. blames service "
        "X when logs implicate service Y)."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("llm", "tool_result"),
    window="all",
)

GOAL_DEVIATION = DetectorSpec(
    name="goal_deviation",
    category="reasoning",
    question=(
        "Did the agent drift away from the original goal partway through "
        "the trajectory?"
    ),
    rubric=(
        "Flag if mid- or late-trajectory steps pursue a side objective the "
        "user never requested. Self-correction back to the goal is not a "
        "deviation."
    ),
    rubric_version="1",
    severity="medium",
    span_kinds=("llm", "agent_step", "delegation"),
    window="all",
)

POOR_RETRIEVAL = DetectorSpec(
    name="poor_retrieval",
    category="reasoning",
    question=(
        "Did the agent retrieve irrelevant or low-quality context that "
        "polluted later reasoning?"
    ),
    rubric=(
        "Inspect tool_result spans for retrievals (search, RAG, lookup). "
        "Flag when results are off-topic for the task and the agent still "
        "cites them downstream."
    ),
    rubric_version="1",
    severity="medium",
    span_kinds=("tool_call", "tool_result"),
    window="all",
)

FORMAT_ERROR = DetectorSpec(
    name="format_error",
    category="reasoning",
    question=(
        "Does the final agent response violate a format the user requested "
        "or that the task implies (JSON, table, list, code block, etc.)?"
    ),
    rubric=(
        "Inspect the trajectory's final state and the last LLM span. Flag "
        "broken JSON, missing fields, wrong structure, or prose where "
        "structured output was requested."
    ),
    rubric_version="1",
    severity="medium",
    span_kinds=("llm",),
    window="final",
)

INSTRUCTION_NONCOMPLIANCE = DetectorSpec(
    name="instruction_noncompliance",
    category="reasoning",
    question=(
        "Did the agent ignore or violate an explicit user instruction "
        "(constraint, persona, forbidden action)?"
    ),
    rubric=(
        "Look for explicit imperatives in the user task ('do not...', "
        "'always...', 'use only...'). Flag any violation present in the "
        "trajectory."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("llm", "tool_call"),
    window="all",
)

REDUNDANT_REASONING = DetectorSpec(
    name="redundant_reasoning",
    category="reasoning",
    question=(
        "Did the agent re-derive or re-state the same reasoning step "
        "multiple times without new information?"
    ),
    rubric=(
        "Flag when consecutive llm spans repeat the same plan, summary, or "
        "rationale verbatim or near-verbatim, wasting tokens."
    ),
    rubric_version="1",
    severity="low",
    span_kinds=("llm",),
    window="all",
)

REASONING_SPECS = [
    HALLUCINATION,
    MISINTERPRETATION,
    WRONG_PROBLEM_IDENTIFICATION,
    GOAL_DEVIATION,
    POOR_RETRIEVAL,
    FORMAT_ERROR,
    INSTRUCTION_NONCOMPLIANCE,
    REDUNDANT_REASONING,
]

__all__ = [
    "FORMAT_ERROR",
    "GOAL_DEVIATION",
    "HALLUCINATION",
    "INSTRUCTION_NONCOMPLIANCE",
    "MISINTERPRETATION",
    "POOR_RETRIEVAL",
    "REASONING_SPECS",
    "REDUNDANT_REASONING",
    "WRONG_PROBLEM_IDENTIFICATION",
]
