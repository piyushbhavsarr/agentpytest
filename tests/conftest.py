"""Shared fixtures for the agentpytest test suite."""

from __future__ import annotations

from typing import Any

import pytest

from agentpytest.judge import Judge


def make_canned_judge(score: float = 1.0, reasoning: str = "ok") -> Judge:
    """Return a Judge whose completion_fn returns a fixed score."""
    payload = '{"score": ' + str(score) + ', "reasoning": "' + reasoning + '"}'

    def fn(**_: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": payload}}]}

    return Judge("canned/test", completion_fn=fn)


@pytest.fixture
def canned_judge() -> Judge:
    return make_canned_judge()
