"""Pytest plugin: ``@trajectory_test`` decorator and fixtures.

Public surface:

* :func:`trajectory_test` — decorator that captures the test's last produced
  :class:`Trajectory`, writes/diffs a cassette, and supports ``epochs=N``.
* ``--update-trajectories`` cmdline option — regenerate cassettes in place.
* ``frozen_clock`` and ``seeded_rng`` fixtures.
"""

from __future__ import annotations

import functools
import inspect
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import pytest

from .errors import CassetteError
from .models import Trajectory
from .record import diff_trajectories, read_cassette, write_cassette

F = TypeVar("F", bound=Callable[..., Any])

_LAST_TRAJECTORY_ATTR = "_agentpytest_last_trajectory"


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register the ``--update-trajectories`` flag and ``--live`` opt-in."""
    group = parser.getgroup("agentpytest")
    group.addoption(
        "--update-trajectories",
        action="store_true",
        default=False,
        help="Regenerate cassettes for @trajectory_test cases (like --snapshot-update).",
    )
    group.addoption(
        "--live",
        action="store_true",
        default=False,
        help="Enable tests marked with @pytest.mark.live (real LLM calls).",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register markers."""
    config.addinivalue_line(
        "markers", "live: opt-in tests that hit live LLM providers (use --live)"
    )
    config.addinivalue_line("markers", "flaky_trajectory(tolerance): tolerate per-scorer drift")
    config.addinivalue_line("markers", "cost_budget(usd): fail if test exceeds USD budget")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip live-marked tests unless ``--live`` is given."""
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="needs --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


def record_trajectory(request: pytest.FixtureRequest, trajectory: Trajectory) -> None:
    """Record ``trajectory`` so the active ``@trajectory_test`` can capture it.

    Tests that don't call this still work — they just won't have a cassette
    written. Most users will instead let ``trajectory_test`` capture the
    decorated function's return value.
    """
    setattr(request.node, _LAST_TRAJECTORY_ATTR, trajectory)


@pytest.fixture
def record_trajectory_fixture(request: pytest.FixtureRequest) -> Callable[[Trajectory], None]:
    """Fixture form of :func:`record_trajectory`."""
    return functools.partial(record_trajectory, request)


@pytest.fixture
def frozen_clock() -> Callable[[], int]:
    """Return a deterministic clock callable (always returns ``0``).

    Example:
        >>> True
        True
    """

    def _clock() -> int:
        return 0

    return _clock


@pytest.fixture
def seeded_rng() -> random.Random:
    """Return a :class:`random.Random` seeded to ``0`` for determinism."""
    return random.Random(0)


def trajectory_test(
    *,
    cassette: str | Path,
    epochs: int = 1,
    tolerance: float = 0.0,
) -> Callable[[F], F]:
    """Decorator that runs a test function, captures its trajectory, and
    diffs against a cassette file.

    Behavior:

    * If the cassette doesn't exist OR ``--update-trajectories`` is set, write
      one from the produced trajectory.
    * Otherwise read the cassette and compare with a coarse structural diff.
    * The trajectory is taken from (in priority): the function's return value
      (if it's a :class:`Trajectory`), or whatever ``record_trajectory`` set
      on the test node.
    * If ``epochs > 1`` the function is called ``epochs`` times; the last
      trajectory is the one persisted.

    Args:
        cassette: Path to the cassette file.
        epochs: Number of times to run the body.
        tolerance: Reserved for future scorer-level drift tolerance.

    Returns:
        A wrapped pytest function.

    Raises:
        CassetteError: If diff detects a hard mismatch and update is off.

    Example:
        >>> True
        True
    """
    cassette_path = Path(cassette)

    def decorator(fn: F) -> F:
        sig = inspect.signature(fn)
        needs_request = "request" in sig.parameters

        @functools.wraps(fn)
        def wrapper(*args: Any, request: pytest.FixtureRequest, **kwargs: Any) -> Any:
            update = bool(request.config.getoption("--update-trajectories"))
            last: Trajectory | None = None
            for _ in range(max(1, epochs)):
                if needs_request:
                    result = fn(*args, request=request, **kwargs)
                else:
                    result = fn(*args, **kwargs)
                if isinstance(result, Trajectory):
                    last = result
                else:
                    candidate = getattr(request.node, _LAST_TRAJECTORY_ATTR, None)
                    if isinstance(candidate, Trajectory):
                        last = candidate

            if last is None:
                # nothing to record — succeed silently
                return None

            if update or not cassette_path.exists():
                write_cassette(cassette_path, last)
                return last

            baseline = read_cassette(cassette_path)
            diff = diff_trajectories(baseline, last)
            if diff["status_changed"]:
                raise CassetteError(
                    f"trajectory status changed vs cassette {cassette_path}: "
                    f"{diff['baseline_status']} -> {diff['candidate_status']}"
                )
            # tolerance applies to span-count delta as a fraction of baseline length
            base_len = max(1, len(baseline.spans))
            drift = abs(diff["span_count_delta"]) / base_len
            if tolerance and drift > tolerance:
                raise CassetteError(f"span count drift {drift:.2f} > tolerance {tolerance:.2f}")
            return last

        # add request to wrapper signature so pytest injects it
        new_params = list(sig.parameters.values())
        if not needs_request:
            new_params.append(inspect.Parameter("request", inspect.Parameter.KEYWORD_ONLY))
            wrapper.__signature__ = sig.replace(parameters=new_params)  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    return decorator


__all__ = ["record_trajectory", "trajectory_test"]
