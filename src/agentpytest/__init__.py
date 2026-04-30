"""agentpytest — Pytest for AI agents.

Public API surface (v0.1.0-alpha) per spec §7. Higher-level modules
(``trail``, ``harnesses``, ``scaffold``, ``init``) are reserved for later
releases and intentionally not exported.
"""

from __future__ import annotations

from . import baselines, errors, harnesses, scorers, stats, trail
from .client import AgentClient, AsyncAgentClient, LocalAgentClient
from .judge import Judge, JudgeEnsemble
from .models import (
    Cost,
    Failure,
    FinalState,
    Meta,
    RegressionResult,
    Score,
    Span,
    Trajectory,
    Verdict,
)
from .plugin import record_trajectory, trajectory_test
from .replay import fork_from
from .stats import regression_test

__version__ = "0.4.0a0"

__all__ = [
    "AgentClient",
    "AsyncAgentClient",
    "Cost",
    "Failure",
    "FinalState",
    "Judge",
    "JudgeEnsemble",
    "LocalAgentClient",
    "Meta",
    "RegressionResult",
    "Score",
    "Span",
    "Trajectory",
    "Verdict",
    "__version__",
    "baselines",
    "errors",
    "fork_from",
    "harnesses",
    "record_trajectory",
    "regression_test",
    "scorers",
    "stats",
    "trail",
    "trajectory_test",
]
