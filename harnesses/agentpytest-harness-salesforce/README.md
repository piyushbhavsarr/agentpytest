# agentpytest-harness-salesforce

Salesforce sales harness for [agentpytest](https://github.com/piyushbhavsarr/agentpytest).

## What it covers

This harness scores autonomous sales agents (BDR / AE assistants) against
**past closed-won opportunities** in your Salesforce instance. Ground truth
is the sequence of touches (calls, emails, meetings) that led to each deal
closing: the agent is shown the lead context as its prompt, then its
proposed next-best-action sequence is scored for semantic equivalence
against the recorded touch history.

Scoring uses the configured `Judge` rather than byte equality — an agent
that proposes "send a value-prop email then book a 30-min discovery call"
scores well against a recorded sequence of "outreach email, then qualifying
call" even when the wording differs.

## Usage

```python
from agentpytest.judge import Judge
from agentpytest_harness_salesforce import evaluate_on_salesforce

def my_agent(invocation):
    return "send intro email; follow up with discovery call in 3 days"

report = evaluate_on_salesforce(
    opportunity_ids=["006xx00000ABCDE"],
    agent_fn=my_agent,
    judge=Judge("openai/gpt-4o-mini"),
    instance_url="https://myorg.my.salesforce.com",
    access_token="...",
)
```

For tests / CI without live API access, pass `opportunities=` directly with
a list of `OpportunityRecord` objects loaded from a JSON fixture.

Install live extras with `pip install agentpytest-harness-salesforce[live]`
to pull in `simple-salesforce`.
