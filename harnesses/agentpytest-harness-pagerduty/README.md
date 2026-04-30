# agentpytest-harness-pagerduty

PagerDuty SRE harness for [agentpytest](https://github.com/piyushbhavsarr/agentpytest).

## What it covers

This harness scores autonomous SRE / on-call agents against **past resolved
incidents** in your PagerDuty account. Ground truth is the resolution actions
and post-mortem summary attached to each incident: for every incident the
agent is shown the original alert payload as its prompt, then its proposed
remediation is judged for semantic equivalence against the historically
recorded resolution.

Like every agentpytest harness, scoring uses the configured `Judge` (any
LiteLLM-compatible model) — not byte equality — so an agent that proposes
"restart the pod and roll back the bad config" still scores well against a
post-mortem that resolved the incident by "recreated the deployment and
reverted the config map."

## Usage

```python
from agentpytest.judge import Judge
from agentpytest_harness_pagerduty import evaluate_on_pagerduty

def my_agent(invocation):
    # Read invocation.description (the alert payload) and propose a fix.
    return "restart the affected pod and revert the bad config"

report = evaluate_on_pagerduty(
    incident_ids=["P123ABC", "P456DEF"],
    agent_fn=my_agent,
    judge=Judge("openai/gpt-4o-mini"),
    api_token="your-pagerduty-token",  # or omit for fixture-only mode
)
print(report.mean_score)
```

For tests / CI without live API access, pass `incidents=` directly with a
list of `IncidentRecord` objects loaded from a JSON fixture.

Install live extras with `pip install agentpytest-harness-pagerduty[live]`
to pull in `pdpyras`. The base install is fixture-only.
