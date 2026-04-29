from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from agentpytest.cli import app, load_cassette_summary
from agentpytest.models import Span, Trajectory
from agentpytest.record import write_cassette


def test_regress_no_regression(tmp_path: Path) -> None:
    base = tmp_path / "b.json"
    cand = tmp_path / "c.json"
    base.write_text(json.dumps([0.5, 0.5, 0.5, 0.5]))
    cand.write_text(json.dumps({"scores": [0.5, 0.5, 0.5, 0.5]}))
    r = CliRunner().invoke(app, ["regress", "--baseline", str(base), "--candidate", str(cand)])
    assert r.exit_code == 0
    assert "p_value" in r.stdout


def test_regress_detects(tmp_path: Path) -> None:
    base = tmp_path / "b.json"
    cand = tmp_path / "c.json"
    base.write_text(json.dumps([0.9] * 20))
    cand.write_text(json.dumps([0.1] * 20))
    r = CliRunner().invoke(app, ["regress", "--baseline", str(base), "--candidate", str(cand)])
    assert r.exit_code == 1
    assert "YES" in r.stdout or "regression" in r.stdout.lower()


def test_regress_bad_method(tmp_path: Path) -> None:
    base = tmp_path / "b.json"
    cand = tmp_path / "c.json"
    base.write_text(json.dumps([0.5] * 4))
    cand.write_text(json.dumps([0.5] * 4))
    r = CliRunner().invoke(
        app,
        [
            "regress",
            "--baseline",
            str(base),
            "--candidate",
            str(cand),
            "--method",
            "nope",
        ],
    )
    assert r.exit_code == 2


def test_regress_unreadable_file(tmp_path: Path) -> None:
    r = CliRunner().invoke(
        app,
        [
            "regress",
            "--baseline",
            str(tmp_path / "missing.json"),
            "--candidate",
            str(tmp_path / "missing2.json"),
        ],
    )
    assert r.exit_code == 2


def test_regress_bad_shape(tmp_path: Path) -> None:
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"unrelated": 1}))
    r = CliRunner().invoke(app, ["regress", "--baseline", str(p), "--candidate", str(p)])
    assert r.exit_code == 2


def test_replay_happy(tmp_path: Path) -> None:
    cassette = tmp_path / "cass.json"
    spans = [Span(span_id="a", kind="tool_call", name="t")]
    write_cassette(cassette, Trajectory.from_otel_spans(spans, final_output="x", session_id="s"))
    out = tmp_path / "new.json"
    r = CliRunner().invoke(
        app, ["replay", "--cassette", str(cassette), "--at-span", "a", "--out", str(out)]
    )
    assert r.exit_code == 0
    assert out.exists()


def test_replay_missing_span(tmp_path: Path) -> None:
    cassette = tmp_path / "cass.json"
    write_cassette(cassette, Trajectory.from_otel_spans([], final_output="x", session_id="s"))
    r = CliRunner().invoke(app, ["replay", "--cassette", str(cassette), "--at-span", "bogus"])
    assert r.exit_code == 2


def test_probe_bad_target() -> None:
    r = CliRunner().invoke(app, ["probe", "no_colon"])
    assert r.exit_code == 2


def test_probe_unimportable() -> None:
    r = CliRunner().invoke(app, ["probe", "no.such.module:Cls"])
    assert r.exit_code == 2


def test_probe_not_a_subclass() -> None:
    r = CliRunner().invoke(app, ["probe", "agentpytest.errors:ConfigError"])
    assert r.exit_code == 2


def test_probe_ok() -> None:
    r = CliRunner().invoke(app, ["probe", "agentpytest.client:LocalAgentClient"])
    assert r.exit_code == 0


def test_load_cassette_summary(tmp_path: Path) -> None:
    p = tmp_path / "c.json"
    write_cassette(p, Trajectory.from_otel_spans([], final_output="x", session_id="s"))
    summary = load_cassette_summary(p)
    assert summary["session"] == "s"
    assert summary["spans"] == 0


def test_run_command_invokes_pytest(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # write a trivial passing test in a sandbox dir, then chdir there
    (tmp_path / "test_ok.py").write_text("def test_a():\n    assert True\n")
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["run", "test_ok.py", "-q", "-p", "no:cacheprovider"])
    assert r.exit_code in (0, 5)  # 5 = no tests collected on some setups
