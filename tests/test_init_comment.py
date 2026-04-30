"""PR comment formatting."""

from __future__ import annotations

from agentpytest.init.comment import RegressionSummary, ScorerRow, format_pr_comment
from agentpytest.models import RegressionResult


def _result(*, regression: bool) -> RegressionResult:
    return RegressionResult(
        p_value=0.04 if regression else 0.6,
        effect_size=-0.4 if regression else 0.05,
        ci_low=-0.7 if regression else -0.1,
        ci_high=-0.1 if regression else 0.2,
        is_regression=regression,
        method="paired_permutation",
        n=10,
    )


def test_idempotency_marker_first() -> None:
    body = format_pr_comment(RegressionSummary(regression=_result(regression=False)))
    assert body.startswith("<!-- agentpytest:comment -->")


def test_regression_verdict() -> None:
    body = format_pr_comment(RegressionSummary(regression=_result(regression=True)))
    assert "Regression detected" in body
    # Effect size, CI, and p-value all present — never bare p-value.
    assert "effect size" in body
    assert "CI" in body
    assert "p-value" in body


def test_no_regression_verdict() -> None:
    body = format_pr_comment(RegressionSummary(regression=_result(regression=False)))
    assert "no regression detected" in body


def test_per_scorer_table_rendered() -> None:
    rows = [
        ScorerRow(name="goal_completion", baseline=0.85, candidate=0.82, delta=-0.03),
        ScorerRow(name="right_tool", baseline=0.92, candidate=0.93, delta=0.01),
    ]
    body = format_pr_comment(RegressionSummary(regression=_result(regression=False), scorers=rows))
    assert "| scorer |" in body
    assert "goal_completion" in body
    assert "right_tool" in body


def test_run_url_link() -> None:
    body = format_pr_comment(
        RegressionSummary(regression=_result(regression=False), run_url="https://x/run/1")
    )
    assert "[View run](https://x/run/1)" in body
