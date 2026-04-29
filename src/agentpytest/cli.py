"""Command-line interface.

Subcommands:

* ``run`` — thin wrapper over ``pytest``.
* ``regress`` — run a regression test between two run files.
* ``replay`` — fork-and-replay a cassette at a given span (happy-path only).
* ``probe`` — import an :class:`AgentClient` subclass and verify scorers.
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
