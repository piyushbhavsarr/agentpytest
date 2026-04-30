"""CLI scaffolding wizards (spec §5.10).

v0.2 ships ``init github``: writes ``.github/workflows/agentpytest.yml`` plus
a starter ``tests/conftest.py`` if missing, prints the secrets the user needs
to set, and refuses to overwrite existing files without ``--force``.

Other providers (``gitlab``, ``circleci``, ``bitbucket``, ``jenkins``) are
planned for v0.3+ and raise :class:`NotImplementedError` if invoked.
"""

from __future__ import annotations

from .comment import RegressionSummary, format_pr_comment
from .github import GithubInitPlan, GithubInitResult, plan_github_init, render_workflow

__all__ = [
    "GithubInitPlan",
    "GithubInitResult",
    "RegressionSummary",
    "format_pr_comment",
    "plan_github_init",
    "render_workflow",
]
