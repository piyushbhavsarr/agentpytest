"""Command-line interface.

Subcommands:

* ``run`` — thin wrapper over ``pytest``.
* ``regress`` — run a regression test between two run files.
* ``replay`` — fork-and-replay a cassette at a given span (happy-path only).
* ``probe`` — import an :class:`AgentClient` subclass and verify scorers.
* ``init github`` — scaffold the GitHub Actions workflow + conftest (v0.2).
* ``harness repo`` — run the repo harness against a list of merged PRs (v0.2).
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from .errors import AgentPytestError, ConfigError
from .init.comment import RegressionSummary, format_pr_comment
from .init.github import GithubInitPlan, run_github_init
from .record import read_cassette
from .replay import fork_from
from .stats import regression_test

app = typer.Typer(
    name="agentpytest",
    help="Pytest for AI agents — record, score, replay, regress.",
    no_args_is_help=True,
    add_completion=False,
)

_console = Console()


def _load_runs(path: Path) -> list[float]:
    """Load a list of per-task scores from a JSON file.

    Accepted shapes::

        [0.5, 0.7, ...]
        {"scores": [0.5, 0.7, ...]}
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"could not read run file {path}: {exc}") from exc
    if isinstance(data, list):
        return [float(x) for x in data]
    if isinstance(data, dict) and "scores" in data:
        return [float(x) for x in data["scores"]]
    raise ConfigError(f"run file {path} is not a list or {{scores: [...]}}")


@app.command(
    "run",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
)
def cmd_run(ctx: typer.Context) -> None:
    """Thin wrapper around ``pytest`` that exits with pytest's status code.

    Any args after ``run`` are forwarded verbatim to pytest::

        agentpytest run -q tests/test_x.py
    """
    import pytest

    code = pytest.main(list(ctx.args))
    raise typer.Exit(code=int(code))


@app.command("regress")
def cmd_regress(
    baseline: Annotated[Path, typer.Option("--baseline", help="Baseline run file (JSON).")],
    candidate: Annotated[Path, typer.Option("--candidate", help="Candidate run file (JSON).")],
    method: Annotated[
        str, typer.Option("--method", help="paired_permutation or bootstrap")
    ] = "paired_permutation",
    alpha: Annotated[float, typer.Option("--alpha", help="Significance level.")] = 0.05,
    seed: Annotated[int, typer.Option("--seed")] = 0,
    comment_out: Annotated[
        Path | None,
        typer.Option("--comment-out", help="Write a markdown PR comment to this path."),
    ] = None,
    run_url: Annotated[
        str, typer.Option("--run-url", help="GH Actions run URL for the comment footer.")
    ] = "",
) -> None:
    """Run a regression test and print effect size + CI alongside p-value.

    Exits non-zero if a regression is detected. Bare p-values are refused —
    effect size and CI are always shown.
    """
    try:
        b = _load_runs(baseline)
        c = _load_runs(candidate)
        if method not in ("paired_permutation", "bootstrap"):
            raise ConfigError(f"unknown method: {method}")
        result = regression_test(b, c, method=method, alpha=alpha, seed=seed)  # type: ignore[arg-type]
    except AgentPytestError as exc:
        _console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    table = Table(title="agentpytest regress")
    table.add_column("metric")
    table.add_column("value")
    table.add_row("method", result.method)
    table.add_row("n", str(result.n))
    table.add_row("effect_size (Cohen's d)", f"{result.effect_size:+.3f}")
    table.add_row("ci", f"[{result.ci_low:+.3f}, {result.ci_high:+.3f}]")
    table.add_row("p_value", f"{result.p_value:.4f}")
    table.add_row(
        "is_regression",
        "[red]YES[/red]" if result.is_regression else "[green]no[/green]",
    )
    _console.print(table)
    if comment_out is not None:
        body = format_pr_comment(RegressionSummary(regression=result, run_url=run_url))
        comment_out.parent.mkdir(parents=True, exist_ok=True)
        comment_out.write_text(body, encoding="utf-8")
    if result.is_regression:
        raise typer.Exit(code=1)


@app.command("replay")
def cmd_replay(
    cassette: Annotated[Path, typer.Option("--cassette")],
    at_span: Annotated[str, typer.Option("--at-span", help="Span id to fork at.")],
    out: Annotated[Path | None, typer.Option("--out", help="Write new cassette here.")] = None,
) -> None:
    """Minimal happy-path replay: re-emit cassette with the chosen span tagged."""
    try:
        traj, diff = fork_from(
            cassette,
            at_span=at_span,
            mutate=lambda s: s.model_copy(update={"attrs": {**s.attrs, "replayed": True}}),
        )
    except AgentPytestError as exc:
        _console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    _console.print_json(json.dumps(diff))
    if out is not None:
        from .record import write_cassette

        write_cassette(out, traj)
        _console.print(f"wrote forked cassette: {out}")


@app.command("probe")
def cmd_probe(
    target: Annotated[
        str, typer.Argument(help="dotted.path:ClassName of an AgentClient subclass.")
    ],
    task: Annotated[str, typer.Option("--task")] = "ping",
) -> None:
    """Import an :class:`AgentClient` subclass and report scorer compatibility."""
    if ":" not in target:
        _console.print("[red]target must look like 'module.path:ClassName'[/red]")
        raise typer.Exit(code=2)
    mod_path, cls_name = target.split(":", 1)
    try:
        mod = importlib.import_module(mod_path)
        cls = getattr(mod, cls_name)
    except (ImportError, AttributeError) as exc:
        _console.print(f"[red]could not import {target}: {exc}[/red]")
        raise typer.Exit(code=2) from exc

    table = Table(title=f"agentpytest probe {target}")
    table.add_column("check")
    table.add_column("status")

    table.add_row("import", "ok")
    table.add_row("class", cls.__name__)

    from .client import AgentClient, AsyncAgentClient, LocalAgentClient

    if not isinstance(cls, type) or not issubclass(
        cls, AgentClient | AsyncAgentClient | LocalAgentClient
    ):
        table.add_row("subclass", "[red]not an AgentClient[/red]")
        _console.print(table)
        raise typer.Exit(code=2)
    table.add_row("subclass", "ok")

    # static feasibility report — no live call without --live
    table.add_row("right_tool", "needs spans[kind=tool_call]")
    table.add_row("right_args", "needs span.attrs[args]")
    table.add_row("redundant_call", "heuristic, always available")
    table.add_row("dependency_order", "needs expected_dag arg")
    table.add_row("goal_completion", "needs final_state.attrs and judge")
    _console.print(table)
    _console.print(f"task: {task!r} (no live call performed; pass --task to record one yourself)")


init_app = typer.Typer(
    name="init",
    help="Scaffolding wizards (workflow YAML, conftest, ...).",
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(init_app, name="init")


@init_app.command("github")
def cmd_init_github(
    repo_root: Annotated[Path, typer.Option("--repo-root", help="Repo root.")] = Path("."),
    default_branch: Annotated[
        str, typer.Option("--default-branch", help="Branch the workflow gates against.")
    ] = "main",
    python_version: Annotated[str, typer.Option("--python-version")] = "3.12",
    secret: Annotated[
        list[str] | None,
        typer.Option("--secret", help="Secret name(s) the workflow expects."),
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Overwrite existing files.")] = False,
    non_interactive: Annotated[
        bool, typer.Option("--non-interactive", help="Skip prompts (for CI tests).")
    ] = False,
) -> None:
    """Generate ``.github/workflows/agentpytest.yml`` + starter conftest.

    Refuses to overwrite an existing workflow without ``--force``. Prints
    copy-pasteable ``gh secret set`` commands for any secrets the workflow
    expects to read.
    """
    secrets = tuple(secret) if secret else ("ANTHROPIC_API_KEY",)
    if not non_interactive:
        # Light-touch prompt; default to detected branch.
        default_branch = typer.prompt("default branch", default=default_branch)
        python_version = typer.prompt("python version on runner", default=python_version)
    plan = GithubInitPlan(
        repo_root=repo_root.resolve(),
        default_branch=default_branch,
        python_version=python_version,
        secrets=secrets,
        force=force,
    )
    try:
        result = run_github_init(plan)
    except AgentPytestError as exc:
        _console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    if result.wrote_workflow:
        _console.print(f"[green]wrote[/green] {result.workflow_path}")
    if result.wrote_conftest and result.conftest_path is not None:
        _console.print(f"[green]wrote[/green] {result.conftest_path}")
    for s in result.skipped:
        _console.print(f"[yellow]skipped[/yellow] {s} (already exists; pass --force to overwrite)")

    _console.print("\n[bold]secrets to set:[/bold]")
    for cmd in result.secret_commands:
        _console.print(f"  {cmd}")


harness_app = typer.Typer(
    name="harness",
    help="Run a domain harness against ground-truth data.",
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(harness_app, name="harness")


@harness_app.command("repo")
def cmd_harness_repo(
    repo: Annotated[Path, typer.Option("--repo", help="Path to the git repo.")],
    pr_list: Annotated[
        Path, typer.Option("--pr-list", help="JSON file with a list of PR records.")
    ],
    agent: Annotated[
        str,
        typer.Option(
            "--agent",
            help="dotted.path:callable returning a Trajectory (or None) given an AgentInvocation.",
        ),
    ],
    judge_model: Annotated[
        str, typer.Option("--judge", help="LiteLLM model id for the diff-equivalence judge.")
    ] = "anthropic/claude-sonnet-4-6",
    out: Annotated[
        Path | None, typer.Option("--out", help="Write per-PR scores JSON here.")
    ] = None,
) -> None:
    """Run the repo harness end-to-end and print per-PR scores.

    The PR list is a JSON list of ``{number, title, body, merge_sha, files}``
    objects; see :class:`agentpytest.harnesses.repo.PRRecord`.
    """
    from .harnesses.repo import PRRecord, evaluate_on_repo
    from .judge import Judge

    try:
        raw = json.loads(pr_list.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise typer.Exit(code=2) from ConfigError(f"unreadable pr-list: {exc}")
    if not isinstance(raw, list):
        _console.print("[red]pr-list must be a JSON list[/red]")
        raise typer.Exit(code=2)
    prs = [PRRecord.model_validate(item) for item in raw]

    if ":" not in agent:
        _console.print("[red]--agent must look like 'module.path:callable'[/red]")
        raise typer.Exit(code=2)
    mod_path, fn_name = agent.split(":", 1)
    try:
        mod = importlib.import_module(mod_path)
        agent_fn = getattr(mod, fn_name)
    except (ImportError, AttributeError) as exc:
        _console.print(f"[red]could not import {agent}: {exc}[/red]")
        raise typer.Exit(code=2) from exc

    judge = Judge(judge_model)
    report = evaluate_on_repo(repo, prs, agent_fn, judge=judge)

    table = Table(title=f"agentpytest harness repo ({report.n_tasks} PRs)")
    table.add_column("pr")
    table.add_column("title")
    table.add_column("score", justify="right")
    table.add_column("error")
    for r in report.per_task:
        table.add_row(r.task_id, r.title[:60], f"{r.score.value:.3f}", r.error[:60])
    _console.print(table)
    _console.print(f"mean score: [bold]{report.mean_score:.3f}[/bold]")

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = {"scores": report.values(), "report": report.model_dump()}
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        _console.print(f"wrote {out}")


trail_app = typer.Typer(
    name="trail",
    help="Run TRAIL failure-mode detectors against a cassette.",
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(trail_app, name="trail")


_SEV_ORDER = {"low": 0, "medium": 1, "high": 2, "critical": 3}


@trail_app.command("run")
def cmd_trail_run(
    cassette: Annotated[Path, typer.Option("--cassette", help="Cassette path.")],
    tier: Annotated[
        str, typer.Option("--tier", help="local (default) or frontier")
    ] = "local",
    judge_model: Annotated[
        str | None,
        typer.Option("--judge", help="LiteLLM model id; overrides the tier default."),
    ] = None,
    fail_on: Annotated[
        str,
        typer.Option(
            "--fail-on",
            help="Severity at-or-above which to exit non-zero (low|medium|high|critical).",
        ),
    ] = "high",
) -> None:
    """Run every TRAIL detector and print failures grouped by severity.

    Exits non-zero if any failure has severity at or above ``--fail-on``
    (defaults to ``high``).
    """
    from .judge import Judge
    from .trail import detect_all

    if tier not in ("local", "frontier"):
        _console.print(f"[red]unknown tier: {tier!r}[/red]")
        raise typer.Exit(code=2)
    if fail_on not in _SEV_ORDER:
        _console.print(f"[red]unknown --fail-on: {fail_on!r}[/red]")
        raise typer.Exit(code=2)

    try:
        traj = read_cassette(cassette)
    except AgentPytestError as exc:
        _console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    judge = Judge(judge_model) if judge_model else None
    try:
        failures = detect_all(traj, judge=judge, tier=tier)  # type: ignore[arg-type]
    except AgentPytestError as exc:
        _console.print(f"[red]judge error:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    table = Table(title=f"agentpytest trail run ({cassette.name})")
    table.add_column("severity")
    table.add_column("detector")
    table.add_column("evidence")
    table.add_column("spans", justify="right")
    by_sev = sorted(failures, key=lambda f: -_SEV_ORDER[f.severity])
    for f in by_sev:
        ev = (f.evidence or f.judge_reasoning)[:80]
        table.add_row(f.severity, f.kind, ev, str(len(f.span_ids)))
    if not failures:
        table.add_row("-", "(none)", "no failures detected", "0")
    _console.print(table)
    floor = _SEV_ORDER[fail_on]
    blocking = [f for f in failures if _SEV_ORDER[f.severity] >= floor]
    if blocking:
        _console.print(f"[red]{len(blocking)} blocking failure(s) at >= {fail_on}[/red]")
        raise typer.Exit(code=1)


def main() -> None:
    """Entry point for ``python -m agentpytest`` and console scripts."""
    app()


if __name__ == "__main__":  # pragma: no cover
    main()


def load_cassette_summary(path: Path) -> dict[str, int | str]:
    """Load a cassette and return a one-line summary (handy for scripts).

    Example:
        >>> True
        True
    """
    traj = read_cassette(path)
    return {
        "session": traj.meta.session_id,
        "spans": len(traj.spans),
        "status": traj.final_state.status,
    }


__all__ = ["app", "main"]
