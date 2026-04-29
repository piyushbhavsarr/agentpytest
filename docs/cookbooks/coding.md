# Coding agent

A Claude Code-style agent: given a task description, reads files, edits code, runs tests.

## Test

```python
from agentpytest import trajectory_test, Judge
from agentpytest.scorers import (
    goal_completion, redundant_call, diff_minimality, files_read_efficiency,
)

judge = Judge("anthropic/claude-sonnet-4-6")

@trajectory_test(cassette="cassettes/refactor_auth.json", epochs=5)
def test_refactor_auth():
    r = my_coding_agent("Refactor src/auth.py to use the new TokenStore class")
    assert goal_completion(r, judge=judge).value > 0.85
    assert diff_minimality(r, judge=judge).value > 0.75
    assert files_read_efficiency(r).value > 0.6
    assert redundant_call(r).value < 0.1
```

## What it catches

- Prompt regressions that make the agent over-edit
- Reading too many files before starting work
- Calling the same tool repeatedly (a common Claude failure mode)
- Model-version drift detected by the statistical regression test in CI

## Ground truth

Past merged PRs. The `evaluate_on_repo` harness replays them automatically:

```python
from agentpytest.harnesses.repo import evaluate_on_repo

report = evaluate_on_repo(
    repo="/path/to/myrepo",
    pr_list=["#412", "#418", "#431"],
    agent_fn=my_coding_agent,
    isolation="git_worktree",
)
```

The agent attempts each PR's task starting from the parent commit; the lib scores its diff against the merged diff using semantic equivalence (judge-based), not byte equality.
