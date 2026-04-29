# Cookbooks

Five worked examples — one per domain. Each shows the same five-line `agentpytest` pattern applied to a different industry.

The pattern is always:

1. Pick a `Judge` (frontier for safety-critical, local for privacy-sensitive).
2. Define one or two domain rubrics via `llm_judge.with_rubric(...)`.
3. Use `dependency_order` to enforce the right workflow.
4. Use `goal_completion` for end-to-end correctness.
5. Wrap in `@trajectory_test` with cassette and epochs.

## Pick your domain

<div class="grid cards" markdown>

-   :material-code-tags:{ .lg } **[Coding agents](coding.md)**

    Refactor, edit churn, diff minimality, file-read efficiency.

-   :material-server-network:{ .lg } **[SRE / incident response](sre.md)**

    Tool-use safety, destructive-op approval gates, runbook adherence.

-   :material-email-fast:{ .lg } **[Outbound sales](sales.md)**

    Personalization quality, CAN-SPAM compliance, meeting-booking rate.

-   :material-hospital-box:{ .lg } **[Healthcare scheduling](healthcare.md)**

    PHI-leak prevention, insurance verification, appointment workflows.

-   :material-currency-usd:{ .lg } **[Finance / spend](finance.md)**

    Policy adherence, approval thresholds, journal-entry accuracy.

</div>

Don't see your domain? The same pattern works. Open a [GitHub discussion](https://github.com/piyushbhavsarr/agentpytest/discussions) and we'll add it.
