"""Typed errors for agentpytest.

All public errors derive from :class:`AgentPytestError`. Library code never
raises bare :class:`RuntimeError`; callers can catch a single base class to
handle any library failure.
"""

from __future__ import annotations


class AgentPytestError(Exception):
    """Base class for all agentpytest errors."""


class ConfigError(AgentPytestError):
    """Raised when configuration (env, args, files) is invalid."""


class JudgeError(AgentPytestError):
    """Raised when a judge call fails after retries and fallback."""


class CassetteError(AgentPytestError):
    """Raised when a cassette is missing, malformed, or version-incompatible."""


class RegressionError(AgentPytestError):
    """Raised when a regression check fails its gate."""


class ReplayError(AgentPytestError):
    """Raised when fork/replay cannot proceed."""


class ScorerError(AgentPytestError):
    """Raised when a scorer cannot evaluate a trajectory."""


__all__ = [
    "AgentPytestError",
    "CassetteError",
    "ConfigError",
    "JudgeError",
    "RegressionError",
    "ReplayError",
    "ScorerError",
]
