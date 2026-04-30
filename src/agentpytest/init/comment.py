"""PR comment formatting for the generated GitHub Actions workflow.

The workflow runs ``agentpytest regress`` and writes a markdown comment via
``actions/github-script``. The comment carries:

* a verdict line (regression / no regression),
* effect size (Cohen's d) **with** confidence interval,
* p-value alongside (never bare),
* a per-scorer table (when scorers are supplied),
* a link back to the workflow run for reproducibility,
* a hidden marker so the workflow updates the comment idempotently instead
  of spamming.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models import RegressionResult

_MARKER = "<!-- agentpytest:comment -->"


@dataclass(frozen=True)
class ScorerRow:
    """One row in the per-scorer table."""

    name: str
    baseline: float
    candidate: float
    delta: float


@dataclass(frozen=True)
class RegressionSummary:
    """Inputs to :func:`format_pr_comment`.

    Args:
        regression: The raw regression result (effect size + CI + p-value).
        scorers: Per-scorer rows. Empty list emits no table.
        run_url: Link back to the GitHub Actions run for reproducibility.
        baseline_label: Human label for the baseline (e.g. ``"main@abc123"``).
        candidate_label: Human label for the candidate (e.g. ``"PR #42"``).
    """

    regression: RegressionResult
    scorers: list[ScorerRow] = field(default_factory=list)
    run_url: str = ""
    baseline_label: str = "baseline"
    candidate_label: str = "candidate"


def format_pr_comment(summary: RegressionSummary) -> str:
    """Render the markdown PR comment.

    Args:
        summary: Inputs (regression result, scorer rows, run url).

    Returns:
        Markdown text starting with the hidden idempotency marker.

    Example:
        >>> from agentpytest.models import RegressionResult
        >>> r = RegressionResult(p_value=0.4, effect_size=-0.1, ci_low=-0.3,
        ...     ci_high=0.1, is_regression=False, method="paired_permutation",
        ...     n=10)
        >>> body = format_pr_comment(RegressionSummary(regression=r))
        >>> body.startswith('<!-- agentpytest:comment -->')
        True
        >>> 'no regression detected' in body
        True
    """
    r = summary.regression
    verdict = (
        ":red_circle: **Regression detected**"
        if r.is_regression
        else ":green_circle: **no regression detected**"
    )
    lines: list[str] = [
        _MARKER,
        "## agentpytest regression report",
        "",
        verdict,
        "",
        f"- **method:** `{r.method}` (n = {r.n})",
        f"- **effect size (Cohen's d):** `{r.effect_size:+.3f}`"
        f" — 95% CI [`{r.ci_low:+.3f}`, `{r.ci_high:+.3f}`]",
        f"- **p-value:** `{r.p_value:.4f}` _(read alongside the effect size, not in isolation)_",
        f"- **comparison:** {summary.baseline_label} vs {summary.candidate_label}",
    ]
    if summary.scorers:
        lines += [
            "",
            "### per-scorer means",
            "",
            "| scorer | baseline | candidate | Δ |",
            "| --- | ---: | ---: | ---: |",
        ]
        for row in summary.scorers:
            lines.append(
                f"| {row.name} | {row.baseline:.3f} | {row.candidate:.3f} | {row.delta:+.3f} |"
            )
    if summary.run_url:
        lines += ["", f"[View run]({summary.run_url})"]
    lines.append("")
    return "\n".join(lines)


__all__ = ["RegressionSummary", "ScorerRow", "format_pr_comment"]
