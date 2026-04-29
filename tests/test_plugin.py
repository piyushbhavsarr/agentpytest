from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]


def _write(path: Path, body: str) -> None:
    path.write_text(textwrap.dedent(body))


def test_trajectory_test_writes_cassette_first_run(pytester: pytest.Pytester) -> None:
    cassette = pytester.path / "c.json"
    _write(
        pytester.path / "test_x.py",
        f"""
        from agentpytest import trajectory_test, Trajectory

        @trajectory_test(cassette=r"{cassette}")
        def test_one():
            return Trajectory.from_otel_spans([], final_output="hi", session_id="s")
        """,
    )
    res = pytester.runpytest("-q")
    res.assert_outcomes(passed=1)
    assert cassette.exists()


def test_trajectory_test_status_change_fails(pytester: pytest.Pytester) -> None:
    cassette = pytester.path / "c.json"
    _write(
        pytester.path / "test_first.py",
        f"""
        from agentpytest import trajectory_test, Trajectory

        @trajectory_test(cassette=r"{cassette}")
        def test_a():
            return Trajectory.from_otel_spans([], final_output="x", session_id="s")
        """,
    )
    pytester.runpytest("-q").assert_outcomes(passed=1)

    _write(
        pytester.path / "test_first.py",
        f"""
        from agentpytest import trajectory_test
        from agentpytest.models import Trajectory, FinalState, Meta

        @trajectory_test(cassette=r"{cassette}")
        def test_a():
            return Trajectory(
                meta=Meta(session_id="s"),
                final_state=FinalState(status="failure"),
            )
        """,
    )
    res = pytester.runpytest("-q")
    res.assert_outcomes(failed=1)


def test_update_trajectories_overwrites(pytester: pytest.Pytester) -> None:
    cassette = pytester.path / "c.json"
    _write(
        pytester.path / "test_u.py",
        f"""
        from agentpytest import trajectory_test, Trajectory

        @trajectory_test(cassette=r"{cassette}")
        def test_a():
            return Trajectory.from_otel_spans([], final_output="v1", session_id="s")
        """,
    )
    pytester.runpytest("-q").assert_outcomes(passed=1)
    first = cassette.read_text()

    _write(
        pytester.path / "test_u.py",
        f"""
        from agentpytest import trajectory_test
        from agentpytest.models import Span, Trajectory

        @trajectory_test(cassette=r"{cassette}")
        def test_a():
            return Trajectory.from_otel_spans(
                [Span(span_id="x", kind="tool_call", name="t")],
                final_output="v2",
                session_id="s",
            )
        """,
    )
    pytester.runpytest("-q", "--update-trajectories").assert_outcomes(passed=1)
    assert cassette.read_text() != first


def test_record_trajectory_helper(pytester: pytest.Pytester) -> None:
    cassette = pytester.path / "c.json"
    _write(
        pytester.path / "test_r.py",
        f"""
        from agentpytest import trajectory_test, Trajectory, record_trajectory

        @trajectory_test(cassette=r"{cassette}")
        def test_a(request):
            t = Trajectory.from_otel_spans([], final_output="rec", session_id="s")
            record_trajectory(request, t)
        """,
    )
    pytester.runpytest("-q").assert_outcomes(passed=1)
    assert cassette.exists()


def test_live_marker_skipped_by_default(pytester: pytest.Pytester) -> None:
    _write(
        pytester.path / "test_live.py",
        """
        import pytest

        @pytest.mark.live
        def test_a():
            assert False
        """,
    )
    pytester.runpytest("-q").assert_outcomes(skipped=1)


def test_live_marker_runs_with_flag(pytester: pytest.Pytester) -> None:
    _write(
        pytester.path / "test_live.py",
        """
        import pytest

        @pytest.mark.live
        def test_a():
            assert True
        """,
    )
    pytester.runpytest("-q", "--live").assert_outcomes(passed=1)


def test_fixtures_available(pytester: pytest.Pytester) -> None:
    _write(
        pytester.path / "test_fx.py",
        """
        def test_clock(frozen_clock):
            assert frozen_clock() == 0

        def test_rng(seeded_rng):
            assert 0 <= seeded_rng.random() <= 1
        """,
    )
    pytester.runpytest("-q").assert_outcomes(passed=2)


def test_tolerance_drift_fails(pytester: pytest.Pytester) -> None:
    cassette = pytester.path / "c.json"
    _write(
        pytester.path / "test_d.py",
        f"""
        from agentpytest import trajectory_test
        from agentpytest.models import Span, Trajectory

        @trajectory_test(cassette=r"{cassette}")
        def test_a():
            return Trajectory.from_otel_spans(
                [Span(span_id="x", kind="tool_call", name="t")],
                final_output="x", session_id="s",
            )
        """,
    )
    pytester.runpytest("-q").assert_outcomes(passed=1)

    _write(
        pytester.path / "test_d.py",
        f"""
        from agentpytest import trajectory_test
        from agentpytest.models import Span, Trajectory

        @trajectory_test(cassette=r"{cassette}", tolerance=0.1)
        def test_a():
            spans = [Span(span_id=str(i), kind="tool_call", name="t") for i in range(5)]
            return Trajectory.from_otel_spans(spans, final_output="x", session_id="s")
        """,
    )
    pytester.runpytest("-q").assert_outcomes(failed=1)
