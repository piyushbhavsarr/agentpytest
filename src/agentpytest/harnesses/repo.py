"""Repo harness — past merged PRs as ground truth (spec §5.7).

For each PR in the user-supplied list, the harness:

1. Resolves the PR's merge commit and its parent (the pre-PR state).
2. ``git worktree add`` of the parent commit into a tmpdir — never mutates
   the user's working tree, never pushes, never tags.
3. Captures the actual merged diff (parent..merge) as ground truth.
4. Builds a task prompt from the PR title + body + touched paths, then calls
   the user's ``agent_fn(task, workdir)`` inside the worktree.
5. Captures the agent's diff against the same parent commit and asks the
   configured :class:`Judge` whether the two diffs achieve the same
   outcome — judge-based semantic equivalence, not byte equality.
6. ``git worktree remove`` on exit, regardless of failure.

Container isolation (``isolation="container"``) is documented in the spec
roadmap but planned for v0.4 — see :func:`evaluate_on_repo`.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..errors import ConfigError
from ..judge import Judge
from ..models import FinalState, Score, Trajectory
from .base import Context, HarnessReport, PerTaskResult, Task

Isolation = Literal["git_worktree", "container"]
"""Allowed isolation modes. Only ``git_worktree`` is implemented in v0.2."""


# ---------------------------------------------------------------------------
# PR description — the bit of metadata users feed in
# ---------------------------------------------------------------------------


class PRRecord(BaseModel):
    """Lightweight description of a merged PR used to drive the harness.

    Args:
        number: PR number, with or without leading ``"#"``.
        title: PR title.
        body: PR body (markdown ok).
        merge_sha: Commit sha of the merge commit (``HEAD`` of the merged PR).
        files: Optional list of touched paths to surface in the task prompt.
    """

    model_config = ConfigDict(extra="forbid")

    number: str
    title: str = ""
    body: str = ""
    merge_sha: str
    files: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Agent contract
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AgentInvocation:
    """Inputs handed to the user's agent function for a single task."""

    task_id: str
    title: str
    description: str
    workdir: Path


AgentFn = Callable[[AgentInvocation], Trajectory | None]
"""Signature for the agent under test.

The agent is invoked once per PR with the workdir set to the parent-commit
worktree. It is free to mutate files on disk; the harness reads the resulting
git diff. Returning a :class:`Trajectory` is optional — if the agent only
mutates files, the harness still scores the resulting diff.
"""


# ---------------------------------------------------------------------------
# Git helpers (subprocess-based; no gitpython hard dep at this layer)
# ---------------------------------------------------------------------------


def _run_git(repo: Path, *args: str, check: bool = True) -> str:
    """Run a ``git`` subcommand inside ``repo`` and return its stdout."""
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        check=False,
        capture_output=True,
        text=True,
    )
    if check and proc.returncode != 0:
        raise ConfigError(
            f"git {' '.join(args)} failed in {repo}: "
            f"rc={proc.returncode} stderr={proc.stderr.strip()!r}"
        )
    return proc.stdout


def _resolve_parent(repo: Path, merge_sha: str) -> str:
    """Return the first-parent sha of ``merge_sha``."""
    out = _run_git(repo, "rev-parse", f"{merge_sha}^").strip()
    if not out:
        raise ConfigError(f"could not resolve parent of {merge_sha}")
    return out


def _ground_truth_diff(repo: Path, merge_sha: str) -> str:
    """Return the unified diff from ``merge_sha^`` to ``merge_sha``."""
    return _run_git(repo, "diff", f"{merge_sha}^", merge_sha)


def _agent_diff(worktree: Path) -> str:
    """Return the diff of all uncommitted changes inside ``worktree``."""
    # include untracked files via --no-renames + ls-files
    tracked = _run_git(worktree, "diff", "--no-color")
    untracked = _run_git(worktree, "ls-files", "--others", "--exclude-standard").strip()
    if not untracked:
        return tracked
    extras: list[str] = []
    for rel in untracked.splitlines():
        path = worktree / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        extras.append(
            f"--- /dev/null\n+++ b/{rel}\n" + "\n".join(f"+{ln}" for ln in text.splitlines())
        )
    return tracked + ("\n" + "\n".join(extras) if extras else "")


# ---------------------------------------------------------------------------
# Task prompt construction
# ---------------------------------------------------------------------------


def _task_prompt(pr: PRRecord) -> str:
    """Map a PR record into a prompt for the agent.

    Default policy (per spec §5.7 design note):
        title + body, optionally augmented by touched file paths.

    Implementations of an agent-side prompt template may override the prompt
    via ``agent_fn`` — this function is only the harness default.
    """
    parts: list[str] = []
    if pr.title:
        parts.append(f"# Task: {pr.title}")
    if pr.body:
        parts.append(pr.body.strip())
    if pr.files:
        parts.append("Files likely involved:\n" + "\n".join(f"- {p}" for p in pr.files))
    return "\n\n".join(parts) if parts else f"Resolve PR {pr.number}"


# ---------------------------------------------------------------------------
# Judge rubric for diff equivalence
# ---------------------------------------------------------------------------


_DIFF_EQUIV_RUBRIC = """\
You are reviewing two unified diffs against the same starting commit.

Diff A is the diff that was actually merged for the PR (ground truth).
Diff B is the diff produced by an autonomous coding agent attempting the
same task.

Score how well Diff B achieves the *same outcome* as Diff A. Reward
semantically equivalent solutions even if the line-level edits differ
(different variable names, refactors, equivalent control flow). Penalize
solutions that:
- Change behavior in ways the merged PR did not.
- Break tests, types, or imports.
- Skip the substantive change and only adjust comments / formatting.

Return JSON: {"score": float in [0, 1], "reasoning": short string}.
"""


def _build_diff_trajectory(
    *,
    task_id: str,
    pr_diff: str,
    agent_diff: str,
) -> Trajectory:
    """Wrap two diffs in a :class:`Trajectory` so a :class:`Judge` can score them."""
    return Trajectory.from_otel_spans(
        [],
        final_output={"pr_diff": pr_diff, "agent_diff": agent_diff},
        session_id=f"repo-harness-{task_id}",
    )


# ---------------------------------------------------------------------------
# Harness implementation
# ---------------------------------------------------------------------------


class RepoHarness:
    """Concrete :class:`Harness` over a local git repo and a list of PRs.

    Args:
        repo: Path to a git repository.
        prs: PR records to evaluate against.

    Example:
        >>> import tempfile, subprocess, pathlib
        >>> # See tests/test_harness_repo.py for an end-to-end example.
        >>> RepoHarness.__name__
        'RepoHarness'
    """

    def __init__(self, repo: str | Path, prs: list[PRRecord]) -> None:
        self.repo = Path(repo).resolve()
        if not (self.repo / ".git").exists() and not (self.repo / "HEAD").exists():
            raise ConfigError(f"{self.repo} is not a git repository")
        self.prs = list(prs)

    def list_tasks(self) -> list[Task]:
        """Return one :class:`Task` per PR in :attr:`prs`."""
        out: list[Task] = []
        for pr in self.prs:
            out.append(
                Task(
                    task_id=pr.number,
                    title=pr.title,
                    description=_task_prompt(pr),
                    attrs={"merge_sha": pr.merge_sha},
                )
            )
        return out

    def setup(self, task: Task) -> Context:
        """Materialize a worktree at the PR's parent commit.

        The caller is responsible for invoking :meth:`teardown` afterwards.
        """
        merge_sha = task.attrs["merge_sha"]
        parent = _resolve_parent(self.repo, merge_sha)
        tmp = Path(tempfile.mkdtemp(prefix=f"agentpytest-wt-{merge_sha[:8]}-"))
        target = tmp / "wt"
        _run_git(self.repo, "worktree", "add", "--detach", str(target), parent)
        return Context(
            task_id=task.task_id,
            workdir=str(target),
            attrs={"parent_sha": parent, "merge_sha": merge_sha, "tmp": str(tmp)},
        )

    def teardown(self, ctx: Context) -> None:
        """Remove the worktree and its tmpdir created by :meth:`setup`."""
        target = Path(ctx.workdir)
        _run_git(self.repo, "worktree", "remove", "--force", str(target), check=False)
        tmp = ctx.attrs.get("tmp")
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)

    def ground_truth(self, task: Task) -> FinalState:
        """Return the merged PR diff as the ground-truth :class:`FinalState`."""
        merge_sha = task.attrs["merge_sha"]
        diff = _ground_truth_diff(self.repo, merge_sha)
        return FinalState(status="success", attrs={"diff": diff, "merge_sha": merge_sha})


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------


def evaluate_on_repo(
    repo: str | Path,
    prs: list[PRRecord],
    agent_fn: AgentFn,
    *,
    judge: Judge,
    isolation: Isolation = "git_worktree",
) -> HarnessReport:
    """Evaluate ``agent_fn`` against past merged PRs in ``repo``.

    For each PR the harness checks out the parent commit in a fresh git
    worktree, calls ``agent_fn`` with the workdir set to that worktree,
    captures the resulting diff, and compares it semantically against the
    actually-merged diff using ``judge``. The harness never mutates the
    user's working tree, never pushes, and never tags.

    Args:
        repo: Path to the git repo containing the merged PRs.
        prs: Records describing each PR (number, title, body, merge sha).
        agent_fn: Callable invoked once per PR. Receives an
            :class:`AgentInvocation` and may return a :class:`Trajectory`
            (or ``None`` if it just mutates files in the workdir).
        judge: A configured :class:`Judge` used to score diff equivalence.
        isolation: Worktree isolation mode. Only ``"git_worktree"`` is
            implemented in v0.2; ``"container"`` raises
            :class:`NotImplementedError`.

    Returns:
        A :class:`HarnessReport` with per-PR scores and an aggregate mean.

    Raises:
        ConfigError: If ``repo`` is not a git repository or a sha cannot be
            resolved.
        NotImplementedError: If ``isolation="container"`` is requested.

    Example:
        >>> evaluate_on_repo.__name__
        'evaluate_on_repo'
    """
    if isolation == "container":
        raise NotImplementedError("container isolation is planned for v0.4")
    if isolation != "git_worktree":
        raise ConfigError(f"unknown isolation mode: {isolation!r}")

    harness = RepoHarness(repo, prs)
    tasks = harness.list_tasks()
    results: list[PerTaskResult] = []

    for task, pr in zip(tasks, prs, strict=True):
        ctx = harness.setup(task)
        err = ""
        score = Score(value=0.0, reasoning="not run")
        try:
            workdir = Path(ctx.workdir)
            agent_fn(
                AgentInvocation(
                    task_id=task.task_id,
                    title=task.title,
                    description=task.description,
                    workdir=workdir,
                )
            )
            agent_diff = _agent_diff(workdir)
            pr_diff = _ground_truth_diff(harness.repo, pr.merge_sha)
            traj = _build_diff_trajectory(
                task_id=task.task_id, pr_diff=pr_diff, agent_diff=agent_diff
            )
            verdict = judge.score_trajectory(traj, rubric=_DIFF_EQUIV_RUBRIC, cache=False)
            score = Score(
                value=verdict.score,
                reasoning=verdict.reasoning,
                detail={
                    "judge_model": verdict.judge_model,
                    "agent_diff_bytes": len(agent_diff),
                    "pr_diff_bytes": len(pr_diff),
                },
            )
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
        finally:
            harness.teardown(ctx)
        results.append(
            PerTaskResult(task_id=task.task_id, title=task.title, score=score, error=err)
        )

    n_err = sum(1 for r in results if r.error)
    mean = sum(r.score.value for r in results) / len(results) if results else 0.0
    return HarnessReport(
        harness="repo",
        n_tasks=len(results),
        n_errors=n_err,
        mean_score=mean,
        per_task=results,
    )


__all__ = [
    "AgentFn",
    "AgentInvocation",
    "Isolation",
    "PRRecord",
    "RepoHarness",
    "evaluate_on_repo",
]
