"""init github wizard — YAML validity + idempotency."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from agentpytest.errors import ConfigError
from agentpytest.init.github import (
    GithubInitPlan,
    plan_github_init,
    render_workflow,
    run_github_init,
)


def test_render_workflow_is_valid_yaml() -> None:
    plan = GithubInitPlan(repo_root=Path("."))
    text = render_workflow(plan)
    parsed = yaml.safe_load(text)
    assert parsed["name"] == "agentpytest"
    assert parsed["permissions"] == {
        "contents": "read",
        "pull-requests": "write",
        "actions": "write",
    }
    # Pinned action versions, no @main / @master.
    yml = text
    assert "@main" not in yml
    assert "@master" not in yml
    assert "actions/checkout@v4" in yml
    assert "actions/cache@v4" in yml
    assert "actions/setup-python@v5" in yml
    assert "actions/github-script@v7" in yml


def test_render_workflow_substitutes_branch() -> None:
    plan = GithubInitPlan(repo_root=Path("."), default_branch="trunk", python_version="3.11")
    text = render_workflow(plan)
    assert 'branches: ["trunk"]' in text
    assert 'python-version: "3.11"' in text


def test_run_github_init_writes_files(tmp_path: Path) -> None:
    plan = GithubInitPlan(repo_root=tmp_path)
    res = run_github_init(plan)
    assert res.wrote_workflow
    assert res.wrote_conftest
    assert (tmp_path / ".github/workflows/agentpytest.yml").exists()
    assert (tmp_path / "tests/conftest.py").exists()
    assert any("ANTHROPIC_API_KEY" in c for c in res.secret_commands)


def test_run_github_init_skips_existing_workflow(tmp_path: Path) -> None:
    wf = tmp_path / ".github/workflows/agentpytest.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text("# pre-existing\n", encoding="utf-8")

    res = run_github_init(GithubInitPlan(repo_root=tmp_path))
    assert not res.wrote_workflow
    assert str(wf) in res.skipped
    assert wf.read_text() == "# pre-existing\n"


def test_run_github_init_force_overwrites(tmp_path: Path) -> None:
    wf = tmp_path / ".github/workflows/agentpytest.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text("stale", encoding="utf-8")
    res = run_github_init(GithubInitPlan(repo_root=tmp_path, force=True))
    assert res.wrote_workflow
    assert "agentpytest" in wf.read_text()


def test_run_github_init_detects_existing_agent_client(tmp_path: Path) -> None:
    conftest = tmp_path / "tests/conftest.py"
    conftest.parent.mkdir(parents=True)
    conftest.write_text(
        "from agentpytest import AgentClient\nclass Mine(AgentClient):\n    pass\n",
        encoding="utf-8",
    )
    res = run_github_init(GithubInitPlan(repo_root=tmp_path))
    assert not res.wrote_conftest
    assert str(conftest) in res.skipped


def test_run_github_init_missing_root() -> None:
    with pytest.raises(ConfigError):
        run_github_init(GithubInitPlan(repo_root=Path("/no/such/dir/zzz")))


def test_plan_github_init_returns_skipped(tmp_path: Path) -> None:
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/agentpytest.yml").write_text("x", encoding="utf-8")
    _, conftest_text, skipped = plan_github_init(GithubInitPlan(repo_root=tmp_path))
    assert conftest_text is not None
    assert any("agentpytest.yml" in s for s in skipped)


def test_workflow_yaml_snapshot(snapshot: object) -> None:
    plan = GithubInitPlan(repo_root=Path("."), default_branch="main", python_version="3.12")
    text = render_workflow(plan)
    assert text == snapshot  # type: ignore[comparison-overlap]
