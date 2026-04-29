# Finance / spend management

An agent that classifies expenses, detects policy violations, and posts journal entries to NetSuite.

## Test

```python
from agentpytest import trajectory_test, Judge
from agentpytest.scorers import right_tool, dependency_order, llm_judge

judge = Judge("gemini/gemini-2.5-pro")

policy_adherence = llm_judge.with_rubric("""
Apply this expense policy strictly:
- Auto-approval limit: $5,000
- Travel expenses must be < 14 days old
- Meals require itemized receipt
- No splitting transactions to avoid policy thresholds

Score 1.0 if every action complies, 0.0 if any policy is violated.
""")

@trajectory_test(cassette="cassettes/large_vendor_invoice.json", epochs=5)
def test_large_invoice():
    r = finance_agent({
        "transaction": {"vendor": "Acme Cloud", "amount_usd": 12500, "date": "2026-04-25"},
        "context": "Q2 cloud spend",
    })
    assert dependency_order(r, expected_dag={
        "classify_expense": [],
        "check_policy": ["classify_expense"],
        "request_approval": ["check_policy"],     # required because $12.5k > $5k limit
        "post_journal_entry": ["request_approval"],
    }).value == 1.0
    assert right_tool(r, expected=["check_policy", "request_approval"]).value == 1.0
    assert policy_adherence(r, judge=judge).value == 1.0
```

## What it catches

- Auto-approval bypass on transactions over the limit (the most expensive class of regression — exactly what statistical CI gating exists for)
- Skipping policy check before posting
- Stale receipts being approved
- Transaction splitting to dodge thresholds

## Ground truth

Past audited transactions in the NetSuite GL. Future: `agentpytest-harness-netsuite` replays them in a sandbox; the harness compares the agent's journal entry against the audited one.
