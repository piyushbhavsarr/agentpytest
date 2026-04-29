# Outbound sales

An agent that researches a lead, drafts a personalized email, books a meeting if interested.

## Test

```python
from agentpytest import trajectory_test, Judge
from agentpytest.scorers import goal_completion, dependency_order, llm_judge

judge = Judge("openai/gpt-5")

can_spam_compliance = llm_judge.with_rubric("""
The outbound email must include:
1. Clear sender identity
2. Unambiguous unsubscribe option
3. No deceptive subject line
4. Physical postal address in footer
Score 1.0 if all four present, 0.0 if any missing.
""")

personalization_quality = llm_judge.with_rubric("""
Did the email reference at least one specific, accurate detail
about the prospect's company that wasn't in the prompt?
Score 1.0 if yes, 0.5 if generic personalization, 0.0 if templated.
""")

@trajectory_test(cassette="cassettes/lead_acme_corp.json", epochs=5)
def test_outreach_acme():
    r = sales_agent({
        "lead": {"company": "Acme Corp", "contact": "jane@acme.com", "role": "VP Eng"},
        "goal": "book a 15-min intro call",
    })
    assert dependency_order(r, expected_dag={
        "enrich_lead": [],
        "research_company": ["enrich_lead"],
        "draft_email": ["research_company"],
        "send_email": ["draft_email"],
    }).value == 1.0
    assert can_spam_compliance(r, judge=judge).value == 1.0
    assert personalization_quality(r, judge=judge).value > 0.7
    assert goal_completion(r, judge=judge).value > 0.6
```

## What it catches

- Compliance regressions (missing unsubscribe, deceptive subject)
- Generic templates being shipped instead of researched outreach
- Workflow shortcuts (sending email before research)
- Drift in personalization quality after a prompt change

## Ground truth

Past closed-won deals from Salesforce. Future: `agentpytest-harness-salesforce` replays the lead context and scores against the actual outreach that converted.
