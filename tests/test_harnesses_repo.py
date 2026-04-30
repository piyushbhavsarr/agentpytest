"""evaluate_on_repo end-to-end against a fixture git repo."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from agentpytest.errors import ConfigError
from agentpytest.harnesses.repo import (
    AgentInvocation,
    PRRecord,
    RepoHarness,
    evaluate_on_repo,
)
from agentpytest.judge import Judge


def _git(*args: str, cwd: Path) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)
    return proc.stdout


def _make_repo(tmp: Path) -> tuple[Path, str]:
    """Build a tiny git repo with two commits and return (repo, merge_sha)."""
    repo = tmp / "repo"
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("config", "user.email", "t@t", cwd=repo)
    _git("config", "user.name", "t", cwd=repo)
    (repo / "a.py").write_text("def foo():\n    return 1\n", encoding="utf-8")
    _git("add", ".", cwd=repo)
    _git("commit", "-q", "-m", "initial", cwd=repo)
    (repo / "a.py").write_text("def foo():\n    return 2\n", encoding="utf-8")
    _git("add", ".", cwd=repo)
    _git("commit", "-q", "-m", "fix: bump return", cwd=repo)
    sha = _git("rev-parse", "HEAD", cwd=repo).strip()
    return repo, sha


def _canned_judge(score: float) -> Judge:
    payload = '{"score": ' + str(score) + ', "reasoning": "diff equivalent"}'

    def fn(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": payload}}]}

    return Judge("canned/test", completion_fn=fn)


def test_repo_harness_lists_tasks(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)
    h = RepoHarness(repo, [PRRecord(number="#1", title="bump", merge_sha=sha)])
    tasks = h.list_tasks()
    assert len(tasks) == 1
    assert tasks[0].attrs["merge_sha"] == sha


def test_repo_harness_rejects_non_repo(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        RepoHarness(tmp_path, [])


def test_evaluate_on_repo_happy_path(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)

    def agent(inv: AgentInvocation) -> None:
        # Reproduce the same edit as the merged PR.
        (inv.workdir / "a.py").write_text("def foo():\n    return 2\n", encoding="utf-8")

    judge = _canned_judge(0.9)
    report = evaluate_on_repo(
        repo,
        [PRRecord(number="#1", title="bump", merge_sha=sha)],
        agent,
        judge=judge,
    )
    assert report.n_tasks == 1
    assert report.n_errors == 0
    assert report.per_task[0].score.value == 0.9
    # Worktree was cleaned up.
    assert not any(p.name.startswith("agentpytest-wt-") for p in tmp_path.iterdir())


def test_evaluate_on_repo_agent_error_isolated(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)

    def boom(inv: AgentInvocation) -> None:
        raise RuntimeError("agent crashed")

    report = evaluate_on_repo(
        repo,
        [PRRecord(number="#1", title="bump", merge_sha=sha)],
        boom,
        judge=_canned_judge(1.0),
    )
    assert report.n_errors == 1
    assert "agent crashed" in report.per_task[0].error


def test_evaluate_on_repo_unknown_isolation(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)
    with pytest.raises(NotImplementedError):
        evaluate_on_repo(
            repo,
            [PRRecord(number="#1", title="x", merge_sha=sha)],
            lambda inv: None,
            judge=_canned_judge(1.0),
            isolation="container",
        )
    with pytest.raises(ConfigError):
        evaluate_on_repo(
            repo,
            [PRRecord(number="#1", title="x", merge_sha=sha)],
            lambda inv: None,
            judge=_canned_judge(1.0),
            isolation="bogus",  # type: ignore[arg-type]
        )


def test_repo_harness_ground_truth_diff(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)
    h = RepoHarness(repo, [PRRecord(number="#1", title="t", merge_sha=sha)])
    state = h.ground_truth(h.list_tasks()[0])
    assert "return 2" in state.attrs["diff"]


def test_repo_harness_bad_sha_raises(tmp_path: Path) -> None:
    repo, _ = _make_repo(tmp_path)
    with pytest.raises(ConfigError):
        evaluate_on_repo(
            repo,
            [PRRecord(number="#1", title="t", merge_sha="deadbeef" * 5)],
            lambda inv: None,
            judge=_canned_judge(1.0),
        )


def test_task_prompt_uses_title_body_files(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)
    h = RepoHarness(
        repo,
        [
            PRRecord(
                number="#1",
                title="bump",
                body="explain",
                merge_sha=sha,
                files=["a.py"],
            )
        ],
    )
    desc = h.list_tasks()[0].description
    assert "bump" in desc
    assert "explain" in desc
    assert "a.py" in desc


def test_task_prompt_fallback_when_empty(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)
    h = RepoHarness(repo, [PRRecord(number="#42", merge_sha=sha)])
    assert "#42" in h.list_tasks()[0].description


def test_agent_diff_includes_untracked(tmp_path: Path) -> None:
    repo, sha = _make_repo(tmp_path)

    def agent(inv: AgentInvocation) -> None:
        (inv.workdir / "new.py").write_text("# new file\n", encoding="utf-8")

    report = evaluate_on_repo(
        repo,
        [PRRecord(number="#1", title="t", merge_sha=sha)],
        agent,
        judge=_canned_judge(0.5),
    )
    detail = report.per_task[0].score.detail
    assert detail["agent_diff_bytes"] > 0
