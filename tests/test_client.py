from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from agentpytest.client import AgentClient, AsyncAgentClient, LocalAgentClient
from agentpytest.errors import ConfigError
from agentpytest.models import Trajectory


def _ok_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"trace": [], "result": {"message": "hi"}})


class _DummyClient(AgentClient):
    url = "http://test/run"

    def build_request(self, task: str, session_id: str) -> dict[str, Any]:
        return {"json": {"task": task, "session_id": session_id}}

    def parse_response(self, response: httpx.Response, session_id: str) -> Trajectory:
        body = response.json()
        return Trajectory.from_otel_spans(
            body["trace"], final_output=body["result"]["message"], session_id=session_id
        )


def test_agent_client_runs() -> None:
    transport = httpx.MockTransport(_ok_handler)
    c = _DummyClient(transport=transport)
    t = c.run("hello")
    assert t.final_state.attrs["final_output"] == "hi"
    assert t.cost.latency_ms >= 0


def test_agent_client_url_required() -> None:
    class Bad(AgentClient):
        url = ""

        def build_request(self, task: str, session_id: str) -> dict[str, Any]:
            return {}

        def parse_response(self, response: httpx.Response, session_id: str) -> Trajectory:
            return Trajectory.from_otel_spans([], final_output="", session_id=session_id)

    with pytest.raises(ConfigError):
        Bad().run("x")


def test_agent_client_http_error_after_retries() -> None:
    def fail(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    c = _DummyClient(transport=httpx.MockTransport(fail))
    c.max_retries = 1
    with pytest.raises(httpx.HTTPError):
        c.run("hello")


class _AsyncDummy(AsyncAgentClient):
    url = "http://test/run"

    def build_request(self, task: str, session_id: str) -> dict[str, Any]:
        return {"json": {"task": task}}

    def parse_response(self, response: httpx.Response, session_id: str) -> Trajectory:
        return Trajectory.from_otel_spans(
            [], final_output=response.json()["result"]["message"], session_id=session_id
        )


def test_async_client_runs() -> None:
    transport = httpx.MockTransport(_ok_handler)
    c = _AsyncDummy(transport=transport)
    t = (
        asyncio.get_event_loop().run_until_complete(c.run("hi"))
        if False
        else (asyncio.run(c.run("hi")))
    )
    assert t.final_state.attrs["final_output"] == "hi"


def test_async_client_url_required() -> None:
    class Bad(AsyncAgentClient):
        url = ""

        def build_request(self, task: str, session_id: str) -> dict[str, Any]:
            return {}

        def parse_response(self, response: httpx.Response, session_id: str) -> Trajectory:
            return Trajectory.from_otel_spans([], final_output="", session_id=session_id)

    with pytest.raises(ConfigError):
        asyncio.run(Bad().run("x"))


def test_local_client_with_trajectory() -> None:
    def fn(task: str) -> Trajectory:
        return Trajectory.from_otel_spans([], final_output=task, session_id="s")

    t = LocalAgentClient(fn).run("hello")
    assert t.final_state.attrs["final_output"] == "hello"


def test_local_client_with_tuple() -> None:
    def fn(task: str) -> tuple[list[dict[str, Any]], str]:
        return ([], task)

    t = LocalAgentClient(fn).run("hi")
    assert t.final_state.attrs["final_output"] == "hi"


def test_local_client_bad_return() -> None:
    def fn(_: str) -> str:
        return "nope"

    with pytest.raises(ConfigError):
        LocalAgentClient(fn).run("hi")  # type: ignore[arg-type]
