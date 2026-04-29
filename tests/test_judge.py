from __future__ import annotations

from typing import Any

import pytest

from agentpytest.errors import JudgeError
from agentpytest.judge import Judge
from agentpytest.models import Trajectory

from .conftest import make_canned_judge


def _traj() -> Trajectory:
    return Trajectory.from_otel_spans([], final_output="x", session_id="s")


def test_score_caches_verdict() -> None:
    judge = make_canned_judge(0.8)
    t = _traj()
    v1 = judge.score_trajectory(t, rubric="r")
    v2 = judge.score_trajectory(t, rubric="r")
    assert v1.cache_key == v2.cache_key
    assert len(t.judge_verdicts) == 1
    assert v1.score == 0.8


def test_invalid_max_retries() -> None:
    with pytest.raises(ValueError):
        Judge("m", max_retries=0)


def test_completion_returns_non_string_content() -> None:
    def fn(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": 123}}]}

    j = Judge("m", completion_fn=fn, max_retries=1)
    with pytest.raises(JudgeError):
        j.score_trajectory(_traj(), rubric="r", cache=False)


def test_no_json_in_content_falls_back_to_fallback() -> None:
    def bad(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": "no json here"}}]}

    fallback = make_canned_judge(0.42)
    j = Judge("m", completion_fn=bad, max_retries=2, fallback=fallback)
    v = j.score_trajectory(_traj(), rubric="r", cache=False)
    assert v.score == 0.42


def test_no_json_no_fallback_raises() -> None:
    def bad(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": "no json"}}]}

    j = Judge("m", completion_fn=bad, max_retries=2)
    with pytest.raises(JudgeError):
        j.score_trajectory(_traj(), rubric="r", cache=False)


def test_fenced_json_is_parsed() -> None:
    def fenced(**_: Any) -> dict[str, Any]:
        body = '```json\n{"score": 0.55, "reasoning": "x"}\n```'
        return {"choices": [{"message": {"content": body}}]}

    j = Judge("m", completion_fn=fenced)
    v = j.score_trajectory(_traj(), rubric="r", cache=False)
    assert v.score == 0.55


def test_ensemble_median_majority_worst_mean() -> None:
    a = make_canned_judge(0.2)
    b = make_canned_judge(0.6)
    c = make_canned_judge(0.9)
    for agg, expected in [
        ("median", 0.6),
        ("worst", 0.2),
    ]:
        ens = Judge.ensemble([a, b, c], aggregation=agg)  # type: ignore[arg-type]
        v = ens.score_trajectory(_traj(), rubric="r", cache=False)
        assert v.score == expected
    ens_mean = Judge.ensemble([a, b, c], aggregation="mean")
    v = ens_mean.score_trajectory(_traj(), rubric="r", cache=False)
    assert abs(v.score - (0.2 + 0.6 + 0.9) / 3) < 1e-6
    ens_maj = Judge.ensemble([a, b, c], aggregation="majority")
    v = ens_maj.score_trajectory(_traj(), rubric="r", cache=False)
    assert v.score == 0.75  # mean of {0.6, 0.9}
    assert v.raw["judge_variance"] >= 0


def test_ensemble_empty_raises() -> None:
    with pytest.raises(ValueError):
        Judge.ensemble([])


def test_ensemble_unknown_aggregation_raises() -> None:
    ens = Judge.ensemble([make_canned_judge(0.5)], aggregation="median")
    ens.aggregation = "nope"  # type: ignore[assignment]
    with pytest.raises(ValueError):
        ens.score_trajectory(_traj(), rubric="r", cache=False)
