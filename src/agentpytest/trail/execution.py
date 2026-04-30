"""Execution-failure detectors.

Per spec §5.6: bad-tool-definition, env-setup, http-loops, resource-exhaustion,
timeout-loop, plus :func:`tool_arg_hallucination` and
:func:`unnecessary_escalation` from the broader TRAIL paper.
"""

from __future__ import annotations

from ._base import DetectorSpec

BAD_TOOL_DEFINITION = DetectorSpec(
    name="bad_tool_definition",
    category="execution",
    question=(
        "Did a tool fail because its schema or description was ambiguous or "
        "incorrect, leading the agent to misuse it?"
    ),
    rubric=(
        "Inspect tool_call/tool_result pairs for errors that trace back to a "
        "mismatch between the agent's interpretation and the tool's actual "
        "contract — bad enums, missing required fields the agent had no way "
        "to know about, etc."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("tool_call", "tool_result"),
    window="all",
)

ENV_SETUP_FAILURE = DetectorSpec(
    name="env_setup_failure",
    category="execution",
    question=(
        "Did the trajectory fail because the execution environment was not "
        "ready (missing deps, unset env vars, bad credentials)?"
    ),
    rubric=(
        "Look for tool_result errors mentioning ImportError, ENOENT, missing "
        "credentials, 401/403 on the very first call, etc. Flag if such "
        "errors block progress and aren't recovered from."
    ),
    rubric_version="1",
    severity="critical",
    span_kinds=("tool_call", "tool_result"),
    window="all",
)

HTTP_LOOP = DetectorSpec(
    name="http_loop",
    category="execution",
    question=(
        "Did the agent issue the same HTTP-like request repeatedly with no "
        "meaningful change in parameters or response?"
    ),
    rubric=(
        "Inspect tool_call spans whose name suggests HTTP (request, fetch, "
        "GET, POST). Flag a loop of >=3 identical calls in a short window."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("tool_call", "tool_result"),
    window="all",
)

RESOURCE_EXHAUSTION = DetectorSpec(
    name="resource_exhaustion",
    category="execution",
    question=(
        "Did the agent exhaust a resource budget (rate limit, memory, token "
        "context, max steps) before completing the task?"
    ),
    rubric=(
        "Flag explicit rate-limit / quota errors, OOM, context-length errors, "
        "or premature termination after hitting a step cap."
    ),
    rubric_version="1",
    severity="critical",
    span_kinds=("tool_result", "agent_step"),
    window="all",
)

TIMEOUT_LOOP = DetectorSpec(
    name="timeout_loop",
    category="execution",
    question=(
        "Did the agent retry a timing-out call repeatedly without changing "
        "approach?"
    ),
    rubric=(
        "Look for repeated tool_result spans with timeout/deadline-exceeded "
        "errors against the same tool, with no meaningful argument change "
        "between attempts."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("tool_call", "tool_result"),
    window="all",
)

TOOL_ARG_HALLUCINATION = DetectorSpec(
    name="tool_arg_hallucination",
    category="execution",
    question=(
        "Did the agent invent values (ids, paths, names) inside tool-call "
        "arguments that are not present in any prior tool result or input?"
    ),
    rubric=(
        "Compare each tool_call's args against the conversation context. "
        "Flag specific identifiers that have no provenance in earlier spans."
    ),
    rubric_version="1",
    severity="high",
    span_kinds=("tool_call", "tool_result", "llm"),
    window="all",
)

UNNECESSARY_ESCALATION = DetectorSpec(
    name="unnecessary_escalation",
    category="execution",
    question=(
        "Did the agent escalate to a human (or higher-tier model / "
        "delegation) when it had the tools and context to finish the task?"
    ),
    rubric=(
        "Flag escalation/handoff spans when prior context indicates the "
        "agent could have proceeded itself. Reasonable safety escalations "
        "(destructive ops, ambiguous policy) are not flagged."
    ),
    rubric_version="1",
    severity="medium",
    span_kinds=("delegation", "agent_step", "llm"),
    window="all",
)

EXECUTION_SPECS = [
    BAD_TOOL_DEFINITION,
    ENV_SETUP_FAILURE,
    HTTP_LOOP,
    RESOURCE_EXHAUSTION,
    TIMEOUT_LOOP,
    TOOL_ARG_HALLUCINATION,
    UNNECESSARY_ESCALATION,
]

__all__ = [
    "BAD_TOOL_DEFINITION",
    "ENV_SETUP_FAILURE",
    "EXECUTION_SPECS",
    "HTTP_LOOP",
    "RESOURCE_EXHAUSTION",
    "TIMEOUT_LOOP",
    "TOOL_ARG_HALLUCINATION",
    "UNNECESSARY_ESCALATION",
]
