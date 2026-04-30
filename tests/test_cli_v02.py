"""CLI tests for v0.2 commands (init github, harness repo, regress --comment-out)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import yaml
from typer.testing import CliRunner

from agentpytest.cli import app

runner = CliRunner()


def test_cli_init_github_non_interactive(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "init",
            "github",
            "--repo-root",
            str(tmp_path),
            "--non-interactive",
        ],
    )
    assert result.exit_code == 0, result.stdout
    wf = tmp_path / ".github/workflows/agentpytest.yml"
    assert wf.exists()
    yaml.safe_load(wf.read_text())
    assert "ANTHROPIC_API_KEY" in result.stdout


def test_cli_init_github_skip_existing(tmp_path: Path) -> None:
    wf = tmp_path / ".github/workflows/agentpytest.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text("# existing\n", encoding="utf-8")
    result = runner.invoke(
        app,
        ["init", "github", "--repo-root", str(tmp_path), "--non-interactive"],
    )
    assert result.exit_code == 0
    assert "skipped" in result.stdout
    assert wf.read_text() == "# existing\n"


def test_cli_regress_writes_comment(tmp_path: Path) -> None:
    base = tmp_path / "base.json"
    cand = tmp_path / "cand.json"
    base.write_text(json.dumps({"scores": [0.8] * 10}), encoding="utf-8")
    cand.write_text(json.dumps({"scores": [0.78] * 10}), encoding="utf-8")
    out = tmp_path / "comment.md"
    result = runner.invoke(
        app,
        [
            "regress",
            "--baseline",
            str(base),
            "--candidate",
            str(cand),
            "--comment-out",
            str(out),
            "--run-url",
            "https://x/run/42",
        ],
    )
    # Exit 0 (no regression) or 1 (regression). Comment is always written.
    assert result.exit_code in (0, 1)
    assert out.exists()
    body = out.read_text()
    assert "<!-- agentpytest:comment -->" in body
    assert "https://x/run/42" in body


def _make_repo(tmp: Path) -> tuple[Path, str]:
    repo = tmp / "repo"
    repo.mkdir()
    for cmd in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "config", "user.email", "t@t"],
        ["git", "config", "user.name", "t"],
    ):
        subprocess.run(cmd, cwd=repo, check=True)
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "i"], cwd=repo, check=True)
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "fix"], cwd=repo, check=True)
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()
    return repo, sha


def test_cli_harness_repo(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    repo, sha = _make_repo(tmp_path)
    pr_list = tmp_path / "prs.json"
    pr_list.write_text(
        json.dumps([{"number": "#1", "title": "t", "body": "", "merge_sha": sha, "files": []}]),
        encoding="utf-8",
    )

    # Monkeypatch the Judge constructor to use a canned completion fn.
    from agentpytest import judge as judge_mod

    real_init = judge_mod.Judge.__init__

    def fake_init(self, model, **kw):  # type: ignore[no-untyped-def]
        kw.setdefault(
            "completion_fn",
            lambda **_: {
                "choices": [{"message": {"content": '{"score": 1.0, "reasoning": "ok"}'}}]
            },
        )
        real_init(self, model, **kw)

    monkeypatch.setattr(judge_mod.Judge, "__init__", fake_init)

    # Provide an agent module on sys.path
    agent_pkg = tmp_path / "agent_pkg.py"
    agent_pkg.write_text(
        "def run(inv):\n    p = inv.workdir / 'a.py'\n    p.write_text('x = 2\\n')\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    out = tmp_path / "scores.json"
    result = runner.invoke(
        app,
        [
            "harness",
            "repo",
            "--repo",
            str(repo),
            "--pr-list",
            str(pr_list),
            "--agent",
            "agent_pkg:run",
            "--out",
            str(out),
        ],
    )
    assert result.exit_code == 0, result.stdout
    payload = json.loads(out.read_text())
    assert payload["scores"] == [1.0]
