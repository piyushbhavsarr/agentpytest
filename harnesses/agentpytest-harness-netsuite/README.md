# agentpytest-harness-netsuite

NetSuite finance harness for [agentpytest](https://github.com/piyushbhavsarr/agentpytest).

## What it covers

This harness scores autonomous finance / accounting agents against
**audited journal entries and approved transactions** in your NetSuite
account. Ground truth is the recorded transaction state — approver,
account coding, applied policy — captured at audit time. The agent is
shown the transaction context as its prompt, then its proposed booking is
scored for semantic equivalence against the audited result.

Scoring uses the configured `Judge` rather than byte equality so an agent
that proposes "debit 6300 prepaid expenses, credit 2000 AP" still scores
well against an audited entry that booked the same economic event with a
different account label.

## Usage

```python
from agentpytest.judge import Judge
from agentpytest_harness_netsuite import evaluate_on_netsuite

def my_agent(invocation):
    return "Dr Prepaid Expense 12000 / Cr Accounts Payable 12000"

report = evaluate_on_netsuite(
    transaction_ids=["TXN-001", "TXN-002"],
    agent_fn=my_agent,
    judge=Judge("openai/gpt-4o-mini"),
    account_id="my-account",
    token="oauth-bearer",
)
```

For tests / CI without live API access, pass `transactions=` directly with
a list of `TransactionRecord` objects loaded from a JSON fixture.

Install live extras with `pip install agentpytest-harness-netsuite[live]`
to pull in `netsuitesdk`. The base install ships only `httpx` for direct
SuiteQL/REST calls.
