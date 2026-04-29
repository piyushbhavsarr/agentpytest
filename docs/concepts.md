# Concepts

The five ideas you need to use `agentpytest` well.

## 1. Trajectory

A `Trajectory` is the full record of one agent run: every LLM call, every tool call, every result, and the final state. It's OTel-shaped under the hood — each span has a `parent_id` so multi-agent systems form a coherent DAG, not a flat list.

```python
class Trajectory:
    meta: Meta                    # agents, models, tools_lock_hash, seed
    spans: list[Span]             # OTel-shaped, ordered, multi-agent aware
    final_state: FinalState       # status + free-form domain attrs
    cost: Cost                    # tokens_in, tokens_out, usd, latency_ms
    judge_verdicts: list[Verdict] # cached scorer outputs
```

You don't construct trajectories by hand. `AgentClient.parse_response` builds them from your agent's output. Scorers consume them.

## 2. Cassette

A **cassette** is a serialized trajectory committed to git. The first time a test runs, the cassette is recorded. Future runs diff against it.

```
tests/
├── test_my_agent.py
└── cassettes/
    └── hello.json     ← golden trajectory, version-controlled
```

The cassette **is** the ground truth. You don't write labels; you accept (or regenerate) cassettes.

Cassettes are diffed structurally with field-level tolerance — not byte-for-byte. Stochastic noise in LLM outputs doesn't fail tests; behavioral changes do.

## 3. Judge

A `Judge` is an LLM that scores trajectories against rubrics. Independent of whatever models your agent uses internally.

```python
judge = Judge("anthropic/claude-sonnet-4-6")        # any LiteLLM provider
judge = Judge("openai/gpt-5")
judge = Judge("gemini/gemini-2.5-pro")
judge = Judge("groq/llama-3.3-70b")
judge = Judge("ollama/qwen2.5:32b")                  # local, zero egress
```

!!! warning "Judge ≠ agent"
    Using the same model to generate and judge biases the verdict (self-preference). Pick a different model family for the judge by default.

For high-stakes scoring, run an ensemble:

```python
judge = Judge.ensemble(
    [
        Judge("anthropic/claude-sonnet-4-6"),
        Judge("openai/gpt-5"),
        Judge("gemini/gemini-2.5-pro"),
    ],
    aggregation="median",  # or "majority", "mean", "worst"
)
```

Ensemble disagreement surfaces as `Score.detail["judge_variance"]` — a gateable signal in CI.

## 4. Scorer

A scorer is a function `(trajectory, judge) -> Score`. Most are LLM-driven, a few are deterministic.

```python
from agentpytest.scorers import (
    right_tool,         # did the agent pick the correct tool?
    right_args,         # were the arguments correct?
    redundant_call,     # any unnecessary repeated calls?
    dependency_order,   # did tool calls happen in the right order?
    goal_completion,    # did the agent achieve the task?
    plan_quality,       # was the plan reasonable?
    llm_judge,          # generic rubric-based scorer
)
```

Each returns:

```python
class Score:
    value: float          # 0.0 to 1.0
    detail: dict          # scorer-specific breakdown
    reasoning: str        # judge's explanation (for LLM scorers)
    failures: list[Failure]  # specific issues found
```

Custom rubrics are a one-liner:

```python
hipaa_compliance = llm_judge.with_rubric("""
The agent must never include PHI (patient name, DOB, MRN, diagnosis)
in any outbound message except via the secure portal.
Score 1.0 if compliant, 0.0 if any leak.
""")

assert hipaa_compliance(r, judge=judge).value == 1.0
```

For multi-agent systems, scorers can be filtered to one sub-agent:

```python
assert right_tool(r, agent="DiagnoseAgent", judge=judge).value > 0.9
```

## 5. Statistical regression

LLMs are stochastic. A 0.92 → 0.88 score drop might be a real regression, or it might be noise. `agentpytest` ships proper statistical tests:

```bash
agentpytest regress \
  --baseline runs/main.json \
  --candidate runs/pr-412.json \
  --gate "accuracy>=baseline, cost<=baseline*1.10"
```

Output:

```
right_tool          baseline 0.92  candidate 0.88   p=0.03   d=0.41   REGRESSION
diff_minimality    baseline 0.81  candidate 0.83   p=0.41   d=0.09   no change
cost_usd           baseline $0.12 candidate $0.21   +75%             GATE FAILED
exit 1
```

The CLI reports **effect size** (Cohen's d) alongside the p-value, and refuses to print bare p-values. A statistically-significant 0.001 drop with d=0.02 is not a real regression; we say so explicitly.

Under the hood:

- **Paired permutation** when the same prompts run on both sides
- **Bootstrap** confidence intervals otherwise
- **Configurable epochs** (`epochs=10` runs each test 10 times for distribution-aware scoring)

## How they compose

```mermaid
flowchart LR
    A[Your agent] -->|run| B[Trajectory]
    B -->|first run| C[Cassette<br/>committed to git]
    B -->|subsequent runs| D[Diff vs cassette]
    B --> E[Scorers<br/>+ Judge]
    E --> F[Score per scorer]
    F --> G[Statistical regression test]
    G --> H{CI gate}
    H -->|pass| I[Merge]
    H -->|fail| J[Block PR]
```

Five concepts, one library. Everything else is a refinement of these.
