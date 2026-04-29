# Quickstart

From zero to your first regression-tested agent in five minutes.

!!! warning "Status"
    `agentpytest` is currently at `v0.0.0` (placeholder). The API shown below lands at `v0.1.0-alpha`. The shape is stable; install commands work today, runtime behavior arrives with the alpha.

## 1. Install

```bash
pip install agentpytest
```

Set an API key for whichever judge model you want to use:

=== "Anthropic"

    ```bash
    export ANTHROPIC_API_KEY=sk-ant-...
    ```

=== "OpenAI"

    ```bash
    export OPENAI_API_KEY=sk-...
    ```

=== "Gemini"

    ```bash
    export GEMINI_API_KEY=...
    ```

=== "Local (Ollama)"

    ```bash
    # No key needed; just point at a running Ollama instance
    ollama run qwen2.5:32b
    ```

## 2. Define your agent client

Subclass `AgentClient` to tell `agentpytest` how to talk to your agent. Two methods. That's the whole contract.

```python
# tests/conftest.py
import os
import httpx
from agentpytest import AgentClient, Trajectory


class MyAgent(AgentClient):
    url = "http://localhost:8000/agent/run"
    timeout = 120

    def build_request(self, task: str, session_id: str) -> dict:
        return {
            "json": {"input": task, "session_id": session_id},
            "headers": {"Authorization": f"Bearer {os.environ['MY_AGENT_KEY']}"},
        }

    def parse_response(self, response: httpx.Response, session_id: str) -> Trajectory:
        body = response.json()
        return Trajectory.from_otel_spans(
            spans=body["trace"],
            final_output=body["result"]["message"],
            session_id=session_id,
        )
```

!!! tip "Don't have a trace endpoint?"
    `parse_response` can return a minimal `Trajectory` with just `final_output`. You'll lose access to scorers that walk tool calls (`right_tool`, `dependency_order`), but `goal_completion` still works. Adding a `/trace/{session_id}` endpoint to your agent later unlocks the rest.

## 3. Validate the integration

Before any test runs, sanity-check your client.

```bash
agentpytest probe MyAgent
```

```
✓ endpoint reachable, auth OK
✓ output extracted: "Hello! How can I help?"
✓ 7 spans captured via /trace/{session_id}
✓ tools detected: kubectl_get, datadog_query, loki_search
✓ scorers available: right_tool, dependency_order, redundant_call, goal_completion
```

## 4. Write your first test

```python
# tests/test_my_agent.py
from agentpytest import trajectory_test, Judge
from agentpytest.scorers import goal_completion, right_tool, redundant_call

agent = MyAgent()
judge = Judge("anthropic/claude-sonnet-4-6")


@trajectory_test(cassette="cassettes/hello.json", epochs=3)
def test_hello():
    result = agent.run("greet the user politely")
    assert goal_completion(result, judge=judge).value > 0.8
    assert right_tool(result, judge=judge).value > 0.9
    assert redundant_call(result).value < 0.2
```

## 5. Run it

```bash
pytest tests/test_my_agent.py
```

The first run records a cassette. Subsequent runs diff against it.

```
tests/test_my_agent.py::test_hello PASSED
  recorded cassette: cassettes/hello.json
  goal_completion: 0.91 (judge: claude-sonnet-4-6)
  right_tool: 0.95
  redundant_call: 0.08
  3 epochs · cost $0.04 · 12s
```

## 6. Catch a regression

Change something in your agent. Re-run.

```
tests/test_my_agent.py::test_hello FAILED
  goal_completion: 0.74 (was 0.91, Δ -0.17)
  redundant_call: 0.31 (was 0.08, Δ +0.23)
  cassette diff: tool_call sequence changed at span 4
```

The test fails because behavior diverged from the cassette baseline.

If the change is intentional, regenerate the cassette:

```bash
pytest tests/test_my_agent.py --update-trajectories
```

If it's not intentional, fix your code and rerun.

## 7. Gate every PR (CI integration)

```bash
agentpytest init github
```

Generates `.github/workflows/agentpytest.yml`. Commit it. Every PR now runs the eval suite, computes a paired-permutation regression test against `main`, and posts a markdown comment with the report. Failed regressions block the merge.

See [CI integration](#) for details.

## What's next

- **[Concepts](concepts.md)** — trajectories, cassettes, scorers, judges, statistical regression
- **[Cookbooks](cookbooks/index.md)** — domain-specific worked examples
- **[Spec](spec.md)** — full architectural reference
