"""Statistical regression test for stochastic agent runs.

Two methods:

* ``paired_permutation`` — when the same prompts run on both sides.
* ``bootstrap`` — when sample sets are independent.

Returns a :class:`agentpytest.models.RegressionResult` carrying p-value, effect
size, confidence interval, and an ``is_regression`` boolean. CLI consumers must
display effect size + CI; bare p-values are refused per spec §5.4.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

from .errors import ConfigError
from .models import RegressionMethod, RegressionResult

FloatArray = NDArray[np.float64]


def _as_array(xs: Sequence[float] | FloatArray) -> FloatArray:
    arr = np.asarray(list(xs), dtype=float)
    if arr.ndim != 1:
        raise ConfigError("regression inputs must be 1-D sequences of floats")
    return arr


def cohens_d_paired(
    baseline: Sequence[float] | FloatArray,
    candidate: Sequence[float] | FloatArray,
) -> float:
    """Cohen's d for paired samples (mean diff / sd of diff).

    Example:
        >>> round(cohens_d_paired([0.5, 0.5, 0.5], [0.5, 0.5, 0.5]), 3)
        0.0
    """
    b = _as_array(baseline)
    c = _as_array(candidate)
    if b.size != c.size:
        raise ConfigError("paired inputs must be equal length")
    diffs = c - b
    sd = float(np.std(diffs, ddof=1)) if diffs.size > 1 else 0.0
    if sd == 0.0:
        return 0.0
    return float(np.mean(diffs) / sd)


def _paired_permutation(
    baseline: FloatArray,
    candidate: FloatArray,
    *,
    n_perms: int,
    rng: np.random.Generator,
) -> tuple[float, float]:
    diffs = candidate - baseline
    obs = float(np.mean(diffs))
    n = diffs.size
    count = 0
    for _ in range(n_perms):
        signs = rng.integers(0, 2, size=n) * 2 - 1
        permuted = float(np.mean(diffs * signs))
        if abs(permuted) >= abs(obs):
            count += 1
    p = (count + 1) / (n_perms + 1)
    return obs, p


def _bootstrap_ci(
    baseline: FloatArray,
    candidate: FloatArray,
    *,
    n_boot: int,
    alpha: float,
    rng: np.random.Generator,
) -> tuple[float, float, float, float]:
    nb = baseline.size
    nc = candidate.size
    means: list[float] = []
    for _ in range(n_boot):
        bb = rng.integers(0, nb, size=nb)
        cc = rng.integers(0, nc, size=nc)
        means.append(float(np.mean(candidate[cc]) - np.mean(baseline[bb])))
    arr = np.asarray(means)
    obs_diff = float(np.mean(candidate) - np.mean(baseline))
    lo = float(np.quantile(arr, alpha / 2))
    hi = float(np.quantile(arr, 1 - alpha / 2))
    # two-sided p-value via fraction crossing zero
    p_left = float(np.mean(arr <= 0))
    p_right = float(np.mean(arr >= 0))
    p = 2.0 * min(p_left, p_right)
    p = min(1.0, max(p, 1.0 / (n_boot + 1)))
    return obs_diff, p, lo, hi


def regression_test(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    method: RegressionMethod = "paired_permutation",
    alpha: float = 0.05,
    n_perms: int = 10000,
    n_boot: int = 10000,
    seed: int | None = 0,
) -> RegressionResult:
    """Run a regression test between baseline and candidate scores.

    Args:
        baseline: Baseline per-task scores.
        candidate: Candidate per-task scores.
        method: ``"paired_permutation"`` (default) or ``"bootstrap"``.
        alpha: Significance level for the CI (default 0.05).
        n_perms: Permutations for the paired test.
        n_boot: Bootstrap resamples.
        seed: RNG seed for reproducibility (``None`` for nondeterministic).

    Returns:
        A :class:`RegressionResult`. ``is_regression`` is true iff the candidate
        is significantly *worse* than the baseline (negative effect, p < alpha).

    Raises:
        ConfigError: If inputs are malformed or method is unknown.

    Example:
        >>> r = regression_test([1.0] * 20, [0.0] * 20, n_perms=500, seed=1)
        >>> r.is_regression
        True
    """
    b = _as_array(baseline)
    c = _as_array(candidate)
    if b.size == 0 or c.size == 0:
        raise ConfigError("regression inputs must be non-empty")
    rng = np.random.default_rng(seed)

    if method == "paired_permutation":
        if b.size != c.size:
            raise ConfigError("paired_permutation requires equal-length inputs")
        obs, p = _paired_permutation(b, c, n_perms=n_perms, rng=rng)
        # bootstrap CI on the paired diff
        diffs = c - b
        boots = []
        for _ in range(min(n_boot, 5000)):
            idx = rng.integers(0, diffs.size, size=diffs.size)
            boots.append(float(np.mean(diffs[idx])))
        arr = np.asarray(boots)
        lo = float(np.quantile(arr, alpha / 2))
        hi = float(np.quantile(arr, 1 - alpha / 2))
        effect = cohens_d_paired(b, c)
        is_reg = bool(obs < 0 and p < alpha)
        return RegressionResult(
            p_value=float(p),
            effect_size=float(effect),
            ci_low=lo,
            ci_high=hi,
            is_regression=is_reg,
            method="paired_permutation",
            n=int(b.size),
        )

    if method == "bootstrap":
        obs_diff, p, lo, hi = _bootstrap_ci(b, c, n_boot=n_boot, alpha=alpha, rng=rng)
        # standardized effect (Glass's delta / pooled SD)
        sd = (
            float(math.sqrt((np.var(b, ddof=1) + np.var(c, ddof=1)) / 2))
            if b.size > 1 and c.size > 1
            else 0.0
        )
        effect = obs_diff / sd if sd > 0 else 0.0
        is_reg = bool(obs_diff < 0 and p < alpha)
        return RegressionResult(
            p_value=float(p),
            effect_size=float(effect),
            ci_low=lo,
            ci_high=hi,
            is_regression=is_reg,
            method="bootstrap",
            n=int(min(b.size, c.size)),
        )

    raise ConfigError(f"unknown regression method: {method}")


__all__ = ["cohens_d_paired", "regression_test"]
