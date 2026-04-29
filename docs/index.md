---
hide:
  - navigation
---

# agentpytest

**Pytest for AI agents.** Record trajectories, score them with any LLM judge, replay counterfactuals, and gate your CI with statistical rigor — no server, no SaaS, no vendor lock.

<div class="grid cards" markdown>

-   :material-rocket-launch:{ .lg .middle } **5-minute quickstart**

    ---

    `pip install agentpytest`, write one test, run `pytest`. Done.

    [:octicons-arrow-right-24: Get started](quickstart.md)

-   :material-book-open-page-variant:{ .lg .middle } **Concepts**

    ---

    Trajectories, cassettes, scorers, judges, statistical regression.

    [:octicons-arrow-right-24: Learn the model](concepts.md)

-   :material-package-variant-closed:{ .lg .middle } **Cookbooks**

    ---

    Worked examples for SRE, sales, healthcare, finance, coding.

    [:octicons-arrow-right-24: See examples](cookbooks/index.md)

-   :material-source-branch:{ .lg .middle } **Architecture**

    ---

    Full spec, modules, data model, engineering standards.

    [:octicons-arrow-right-24: Read the spec](spec.md)

</div>

## Why it exists

The agent-eval ecosystem has converged everywhere except the test layer:

| Layer | Owned by |
|---|---|
| Model abstraction | LiteLLM |
| Trace storage + UI | Phoenix, Langfuse, Weave |
| Benchmarks / leaderboards | Inspect AI, SWE-bench, τ-bench |
| Hosted eval platforms | Braintrust, LangSmith, Patronus |
| **The pytest layer in your repo** | **agentpytest** |

`agentpytest` fills the missing slot. It's the thing you `pip install` and run locally — like `pytest`, like `mypy`, like any other dev tool you'd commit alongside your code.

## 60-second example

```python
from agentpytest import trajectory_test, Judge
from agentpytest.scorers import goal_completion, right_tool, redundant_call

judge = Judge("gemini/gemini-2.5-pro")

@trajectory_test(cassette="cassettes/refactor.json", epochs=5)
def test_refactor():
    result = my_agent("Refactor auth.py to use TokenStore")
    assert goal_completion(result, judge=judge).value > 0.8
    assert right_tool(result, judge=judge).value > 0.9
    assert redundant_call(result).value < 0.1
```

```bash
pytest                           # diffs against cassette, fails on regression
pytest --update-trajectories     # regenerate cassette after intentional changes
agentpytest regress \
  --baseline runs/main.json \
  --candidate runs/pr-412.json   # CI gate with p-value + effect size
```

## What makes it different

- **Pytest-native, vendorable, no server.** `pip install`, write tests, commit cassettes to git. No telemetry, no account, runs offline.
- **Any judge model.** Anthropic, OpenAI, Gemini, Groq, xAI, DeepSeek, Mistral, local vLLM/Ollama — swap with one config line. Ensembles supported.
- **Agent-model decoupled from judge-model.** Your agent runs OpenAI; judge it with Gemini or local Qwen. Independent configs by design.
- **Statistical regression detection in core.** Bootstrap and paired-permutation tests with effect size + CI ship in the OSS library, not behind a paywall.
- **Counterfactual replay.** `fork_from(cassette, span_id, mutate)` replays a trajectory up to step N, mutates one tool response, runs forward. Debug "what if this tool had failed?" without rerunning the whole trace.
- **Repo harness — eval on YOUR PRs.** Point at your repo and a list of past merged PRs; the agent attempts each one, the lib scores its diff against what your team actually shipped.
- **TRAIL failure-mode detectors.** ~20 named failure modes (tool-call repetition, goal deviation, format error, retry storms, hallucinated tool output...) shipped as scorers.

## Works for any domain

Same library, different rubrics — see the [cookbooks](cookbooks/index.md):

| Domain | Example test |
|---|---|
| **Coding agents** | `assert diff_minimality(r, judge=judge).value > 0.8` |
| **SRE / incident response** | `assert dependency_order(r, expected_dag=runbook).value == 1.0` |
| **Outbound sales** | `assert can_spam_compliance(r, judge=judge).value > 0.95` |
| **Healthcare scheduling** | `assert phi_leak_check(r, judge=judge).value == 1.0` |
| **Finance / spend** | `assert policy_adherence(r, judge=judge, policy=spend_policy).value > 0.99` |

## Status

`v0.0.0` is a placeholder release reserving the PyPI name. The functional library lands at **`v0.1.0-alpha`**.

Track progress: [Roadmap](roadmap.md) · [GitHub](https://github.com/piyushbhavsarr/agentpytest) · [PyPI](https://pypi.org/project/agentpytest/)

## License

[MIT](https://github.com/piyushbhavsarr/agentpytest/blob/main/LICENSE). No CLA. Fork freely.
