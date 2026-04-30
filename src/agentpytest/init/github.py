"""``agentpytest init github`` — generates a GitHub Actions workflow.

The wizard:

1. Detects whether ``.github/workflows/agentpytest.yml`` already exists.
2. Detects whether ``tests/conftest.py`` already declares an
   :class:`agentpytest.AgentClient` subclass.
3. Renders the workflow template into the user's repo.
4. Returns the list of secrets the user still needs to set, with
   copy-pasteable ``gh secret set`` commands.

Generated YAML is loaded by :mod:`yaml` in tests as a smoke check. Action
versions are pinned (no ``@main``); permissions are minimum-needed
(``contents: read``, ``pull-requests: write``, ``actions: write``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from ..errors import ConfigError

_DEFAULT_PYTHON = "3.12"
_DEFAULT_BASELINE_DIR = ".agentpytest/baselines"
_DEFAULT_RUN_DIR = ".agentpytest/run"
_DEFAULT_TESTS_PATH = "tests/"
_DEFAULT_TIMEOUT = 30
_DEFAULT_BRANCH = "main"
_WORKFLOW_RELPATH = ".github/workflows/agentpytest.yml"
_CONFTEST_RELPATH = "tests/conftest.py"


@dataclass(frozen=True)
class GithubInitPlan:
    """Inputs to :func:`plan_github_init` and :func:`render_workflow`.

    Args:
        repo_root: Repo root (the directory containing ``.github/``).
        default_branch: Branch the workflow gates against.
        python_version: Python version on the runner.
        baseline_dir: Path inside the repo for the baseline cache.
        run_dir: Path for per-run artifacts (``run.json``, ``comment.md``).
        tests_path: pytest invocation target.
        timeout_minutes: Hard timeout for the eval job.
        secrets: Names of secrets the workflow expects to read.
        force: Overwrite existing files instead of refusing.
    """

    repo_root: Path
    default_branch: str = _DEFAULT_BRANCH
    python_version: str = _DEFAULT_PYTHON
    baseline_dir: str = _DEFAULT_BASELINE_DIR
    run_dir: str = _DEFAULT_RUN_DIR
    tests_path: str = _DEFAULT_TESTS_PATH
    timeout_minutes: int = _DEFAULT_TIMEOUT
    secrets: tuple[str, ...] = ("ANTHROPIC_API_KEY",)
    force: bool = False


@dataclass(frozen=True)
class GithubInitResult:
    """Result of :func:`run_github_init`."""

    workflow_path: Path
    conftest_path: Path | None
    wrote_workflow: bool
    wrote_conftest: bool
    skipped: list[str] = field(default_factory=list)
    secret_commands: list[str] = field(default_factory=list)


def render_workflow(plan: GithubInitPlan) -> str:
    """Render the GitHub Actions workflow YAML for ``plan``.

    Args:
        plan: Wizard inputs (see :class:`GithubInitPlan`).

    Returns:
        The rendered YAML as a string. Always ends with a trailing newline.

    Raises:
        ConfigError: If the template cannot be located.

    Example:
        >>> import pathlib
        >>> p = GithubInitPlan(repo_root=pathlib.Path('.'))
        >>> "name: agentpytest" in render_workflow(p)
        True
    """
    try:
        tmpl = (
            resources.files("agentpytest.templates")
            .joinpath("agentpytest.yml.tmpl")
            .read_text(encoding="utf-8")
        )
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        raise ConfigError(f"workflow template missing: {exc}") from exc
    rendered = tmpl.format(
        default_branch=plan.default_branch,
        python_version=plan.python_version,
        baseline_dir=plan.baseline_dir,
        run_dir=plan.run_dir,
        tests_path=plan.tests_path,
        timeout_minutes=plan.timeout_minutes,
    )
    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered


def _read_conftest_template() -> str:
    try:
        return (
            resources.files("agentpytest.templates")
            .joinpath("conftest.py.tmpl")
            .read_text(encoding="utf-8")
        )
    except (FileNotFoundError, ModuleNotFoundError) as exc:  # pragma: no cover
        raise ConfigError(f"conftest template missing: {exc}") from exc


def _conftest_has_agent_client(path: Path) -> bool:
    """Heuristic: does ``path`` already declare an :class:`AgentClient` subclass?"""
    if not path.exists():
        return False
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    return "AgentClient" in text and "class " in text


def plan_github_init(plan: GithubInitPlan) -> tuple[str, str | None, list[str]]:
    """Compute the rendered files without touching disk.

    Returns:
        ``(workflow_yaml, conftest_text_or_None, skipped_paths)``. A path in
        ``skipped`` means it already exists and ``plan.force`` is false.
    """
    skipped: list[str] = []
    workflow = render_workflow(plan)
    workflow_path = plan.repo_root / _WORKFLOW_RELPATH
    if workflow_path.exists() and not plan.force:
        skipped.append(str(workflow_path))

    conftest_path = plan.repo_root / _CONFTEST_RELPATH
    conftest_text: str | None = None
    if _conftest_has_agent_client(conftest_path) and not plan.force:
        skipped.append(str(conftest_path))
    else:
        conftest_text = _read_conftest_template()

    return workflow, conftest_text, skipped


def run_github_init(plan: GithubInitPlan) -> GithubInitResult:
    """Execute the wizard, writing files to disk.

    Args:
        plan: Wizard inputs.

    Returns:
        A :class:`GithubInitResult` describing what changed.

    Raises:
        ConfigError: If ``plan.repo_root`` does not exist.

    Example:
        >>> run_github_init.__name__
        'run_github_init'
    """
    if not plan.repo_root.exists():
        raise ConfigError(f"repo_root does not exist: {plan.repo_root}")

    workflow_yaml, conftest_text, skipped = plan_github_init(plan)
    workflow_path = plan.repo_root / _WORKFLOW_RELPATH
    conftest_path = plan.repo_root / _CONFTEST_RELPATH

    wrote_workflow = False
    if str(workflow_path) not in skipped:
        workflow_path.parent.mkdir(parents=True, exist_ok=True)
        workflow_path.write_text(workflow_yaml, encoding="utf-8")
        wrote_workflow = True

    wrote_conftest = False
    if conftest_text is not None:
        conftest_path.parent.mkdir(parents=True, exist_ok=True)
        conftest_path.write_text(conftest_text, encoding="utf-8")
        wrote_conftest = True

    secret_cmds = [f"gh secret set {name} --body '<paste-value-here>'" for name in plan.secrets]

    return GithubInitResult(
        workflow_path=workflow_path,
        conftest_path=conftest_path if wrote_conftest else None,
        wrote_workflow=wrote_workflow,
        wrote_conftest=wrote_conftest,
        skipped=skipped,
        secret_commands=secret_cmds,
    )


__all__ = [
    "GithubInitPlan",
    "GithubInitResult",
    "plan_github_init",
    "render_workflow",
    "run_github_init",
]
