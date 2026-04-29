from __future__ import annotations

from pathlib import Path

import pytest

from agentpytest.errors import CassetteError, ReplayError
from agentpytest.models import Span, Trajectory
from agentpytest.record import (
    diff_trajectories,
    frozen_clock,
    read_cassette,
    tools_lock_hash,
    write_cassette,
)
from agentpytest.replay import fork_from


def _traj_with_spans() -> Trajectory:
    spans = [
        Span(span_id="a", kind="tool_call", name="x"),
        Span(span_id="b", kind="tool_call", name="y", attrs={"args": {"k": 1}}),
        Span(span_id="c", kind="tool_result", name="y"),
    ]
    return Trajectory.from_otel_spans(spans, final_output="ok", session_id="s")


def test_round_trip_cassette(tmp_path: Path) -> None:
    t = _traj_with_spans()
    p = tmp_path / "c.json"
    write_cassette(p, t, tools_lock={"foo": "1.0"})
    loaded = read_cassette(p)
    assert loaded.meta.session_id == "s"
    assert len(loaded.spans) == 3


def test_read_missing_cassette_raises(tmp_path: Path) -> None:
    with pytest.raises(CassetteError):
        read_cassette(tmp_path / "missing.json")


def test_read_bad_schema_raises(tmp_path: Path) -> None:
    p = tmp_path / "bad.json"
    p.write_text('{"schema": 99, "meta": {"session_id": "s"}}')
    with pytest.raises(CassetteError):
        read_cassette(p)


def test_read_invalid_json(tmp_path: Path) -> None:
    p = tmp_path / "x.json"
    p.write_text("not json{")
    with pytest.raises(CassetteError):
        read_cassette(p)


def test_tools_lock_hash_stable() -> None:
    h1 = tools_lock_hash({"a": 1, "b": 2})
    h2 = tools_lock_hash({"b": 2, "a": 1})
    assert h1 == h2


def test_diff_trajectories_basic() -> None:
    a = _traj_with_spans()
    b = _traj_with_spans()
    d = diff_trajectories(a, b)
    assert d["span_count_delta"] == 0
    assert d["status_changed"] is False


def test_frozen_clock_yields_value() -> None:
    with frozen_clock(99) as t:
        assert t == 99


def test_fork_from_default_reuses_suffix(tmp_path: Path) -> None:
    p = tmp_path / "f.json"
    write_cassette(p, _traj_with_spans())
    new, diff = fork_from(p, at_span="a", mutate=lambda s: s.model_copy(update={"name": "renamed"}))
    assert new.spans[0].name == "renamed"
    assert len(new.spans) == 3
    assert diff["span_count_delta"] == 0


def test_fork_from_custom_agent_fn(tmp_path: Path) -> None:
    p = tmp_path / "f.json"
    write_cassette(p, _traj_with_spans())

    def agent_fn(prefix: list[Span]) -> tuple[list[Span], dict[str, object]]:
        new = [Span(span_id="z", kind="tool_call", name="late")]
        return new, {"final_output": "after fork"}

    new, _ = fork_from(p, at_span="a", mutate=lambda s: s, agent_fn=agent_fn)
    assert new.spans[-1].span_id == "z"
    assert new.final_state.attrs["final_output"] == "after fork"


def test_fork_from_unknown_span_raises(tmp_path: Path) -> None:
    p = tmp_path / "f.json"
    write_cassette(p, _traj_with_spans())
    with pytest.raises(ReplayError):
        fork_from(p, at_span="zzz", mutate=lambda s: s)


def test_fork_from_must_preserve_span_id(tmp_path: Path) -> None:
    p = tmp_path / "f.json"
    write_cassette(p, _traj_with_spans())
    with pytest.raises(ReplayError):
        fork_from(p, at_span="a", mutate=lambda s: s.model_copy(update={"span_id": "X"}))


def test_fork_from_must_return_span(tmp_path: Path) -> None:
    p = tmp_path / "f.json"
    write_cassette(p, _traj_with_spans())
    with pytest.raises(ReplayError):
        fork_from(p, at_span="a", mutate=lambda s: "not a span")  # type: ignore[arg-type,return-value]
