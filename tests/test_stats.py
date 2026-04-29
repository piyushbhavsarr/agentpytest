from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentpytest.errors import ConfigError
from agentpytest.stats import cohens_d_paired, regression_test


def test_no_regression_when_identical() -> None:
    r = regression_test([0.5] * 10, [0.5] * 10, n_perms=200, seed=1)
    assert r.is_regression is False
    assert r.effect_size == 0.0


def test_clear_regression_detected() -> None:
    base = [0.9] * 20
    cand = [0.1] * 20
    r = regression_test(base, cand, n_perms=2000, seed=0)
    assert r.is_regression is True
    assert r.effect_size < 0


def test_bootstrap_method() -> None:
    r = regression_test([0.5] * 10, [0.5] * 10, method="bootstrap", n_boot=500, seed=2)
    assert r.method == "bootstrap"
    assert r.is_regression is False


def test_bootstrap_detects_drop() -> None:
    r = regression_test([0.9] * 30, [0.1] * 30, method="bootstrap", n_boot=2000, seed=0)
    assert r.is_regression is True


def test_paired_requires_equal_length() -> None:
    with pytest.raises(ConfigError):
        regression_test([0.1, 0.2], [0.1], method="paired_permutation")


def test_empty_inputs_raise() -> None:
    with pytest.raises(ConfigError):
        regression_test([], [], method="paired_permutation")


def test_unknown_method_raises() -> None:
    with pytest.raises(ConfigError):
        regression_test([0.1], [0.2], method="bogus")  # type: ignore[arg-type]


def test_cohens_d_paired_unequal_lengths() -> None:
    with pytest.raises(ConfigError):
        cohens_d_paired([0.1], [0.1, 0.2])


@given(
    st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=4, max_size=20),
)
@settings(max_examples=20, deadline=None)
def test_identical_arrays_yield_no_regression(xs: list[float]) -> None:
    r = regression_test(xs, list(xs), n_perms=200, seed=0)
    assert r.is_regression is False


@given(
    st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=4, max_size=20),
    st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=4, max_size=20),
)
@settings(max_examples=10, deadline=None)
def test_p_value_in_unit_interval(a: list[float], b: list[float]) -> None:
    n = min(len(a), len(b))
    r = regression_test(a[:n], b[:n], n_perms=200, seed=0)
    assert 0.0 <= r.p_value <= 1.0
    assert r.ci_low <= r.ci_high
