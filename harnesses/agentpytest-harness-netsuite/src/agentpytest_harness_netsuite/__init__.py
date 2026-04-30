"""NetSuite finance harness for agentpytest (spec §3.3, §5.7).

Ground truth: audited journal entries / approved transactions — the
transaction context is the prompt, the audited result is the target.
Scoring is judge-based semantic equivalence.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from agentpytest.errors import ConfigError
from agentpytest.harnesses.base import (
    Context,
    HarnessReport,
    PerTaskResult,
    Task,
)
from agentpytest.judge import Judge
from agentpytest.models import FinalState, Score, Trajectory
from pydantic import BaseModel, ConfigDict, Field


class TransactionRecord(BaseModel):
    """A single audited NetSuite transaction used as a ground-truth task.

    Args:
        transaction_id: NetSuite transaction id.
        title: Short label (e.g. ``"AP Invoice 12345"``).
        context: Source-document context surfaced to the agent as prompt.
        booking: Audited journal entry / booked result — the ground truth.
        approver: Recorded approver, if available.
        policy: Recorded policy applied (e.g. revenue recognition rule).
        attrs: Optional free-form metadata.
    """

    model_config = ConfigDict(extra="forbid")

    transaction_id: str
    title: str = ""
    context: str = ""
    booking: str = ""
    approver: str = ""
    policy: str = ""
    attrs: dict[str, str] = Field(default_factory=dict)


AgentFn = Callable[[Task], str]
"""Agent signature: receives a :class:`Task` and returns a proposed booking."""


_RUBRIC = """\
You are scoring an autonomous finance agent's proposed journal entry /
booking for a transaction, against the audited entry that was actually
recorded.

The agent was shown the transaction context. Its proposal is in the
trajectory's final_output as `agent_output`. The audited booking is in
`ground_truth`.

Score in [0, 1] how well the agent's booking matches the audited one
*economically*. Reward equivalent entries that use different account
labels or wording for the same effect (e.g. "Dr Prepaid Expense / Cr AP"
vs "debit prepaid, credit accounts payable"). Penalize:
- Bookings with wrong direction (swapped debit/credit).
- Wrong amounts.
- Missing or wrong policy / approver when supplied in ground truth.
- Bookings to materially different account categories.

Return JSON: {"score": float in [0, 1], "reasoning": short string}.
"""


def _fetch_via_httpx(
    transaction_ids: Sequence[str],
    *,
    account_id: str,
    token: str,
) -> list[TransactionRecord]:
    """Fetch transactions via the NetSuite REST endpoint using httpx."""
    import httpx

    base = f"https://{account_id}.suitetalk.api.netsuite.com/services/rest/record/v1"
    headers = {"Authorization": f"Bearer {token}"}
    out: list[TransactionRecord] = []
    with httpx.Client(headers=headers, timeout=30.0) as client:
        for tid in transaction_ids:
            resp = client.get(f"{base}/transaction/{tid}")
            resp.raise_for_status()
            raw: dict[str, Any] = resp.json()
            out.append(_transaction_from_api(tid, raw))
    return out


def _transaction_from_api(transaction_id: str, raw: dict[str, Any]) -> TransactionRecord:
    """Map a NetSuite REST payload to :class:`TransactionRecord`."""
    return TransactionRecord(
        transaction_id=transaction_id,
        title=str(raw.get("tranId", "") or raw.get("title", "")),
        context=str(raw.get("memo", "") or raw.get("context", "")),
        booking=str(raw.get("booking", "") or raw.get("journal", "")),
        approver=str(raw.get("approver", "")),
        policy=str(raw.get("policy", "")),
    )


class NetSuiteHarness:
    """Concrete :class:`Harness` over a list of NetSuite transactions.

    Args:
        transactions: Pre-loaded :class:`TransactionRecord` objects.

    Example:
        >>> NetSuiteHarness([]).list_tasks()
        []
    """

    def __init__(self, transactions: Sequence[TransactionRecord]) -> None:
        self.transactions = list(transactions)

    def list_tasks(self) -> list[Task]:
        """Return one :class:`Task` per transaction."""
        return [
            Task(
                task_id=tx.transaction_id,
                title=tx.title,
                description=_task_prompt(tx),
                attrs={"approver": tx.approver, "policy": tx.policy},
            )
            for tx in self.transactions
        ]

    def setup(self, task: Task) -> Context:
        """Return a :class:`Context` carrying the transaction context as prompt."""
        return Context(task_id=task.task_id, workdir="", attrs={"prompt": task.description})

    def teardown(self, ctx: Context) -> None:
        """No-op — NetSuite harness allocates no per-task resources."""
        return None

    def ground_truth(self, task: Task) -> FinalState:
        """Return the audited booking as the ground-truth final state."""
        rec = self._lookup(task.task_id)
        return FinalState(
            status="success",
            attrs={
                "booking": rec.booking,
                "approver": rec.approver,
                "policy": rec.policy,
                "transaction_id": rec.transaction_id,
            },
        )

    def _lookup(self, transaction_id: str) -> TransactionRecord:
        for tx in self.transactions:
            if tx.transaction_id == transaction_id:
                return tx
        raise ConfigError(f"unknown transaction_id: {transaction_id!r}")


def _task_prompt(tx: TransactionRecord) -> str:
    """Build the prompt the agent will see for ``tx``."""
    parts: list[str] = []
    if tx.title:
        parts.append(f"# Transaction: {tx.title}")
    if tx.context:
        parts.append(f"## Source document\n{tx.context}")
    if tx.policy:
        parts.append(f"Applicable policy: {tx.policy}")
    parts.append("Propose the journal entry / booking for this transaction.")
    return "\n\n".join(parts)


def _build_trajectory(*, task_id: str, agent_output: str, ground_truth: str) -> Trajectory:
    """Wrap agent output and ground truth in a :class:`Trajectory` for judging."""
    return Trajectory.from_otel_spans(
        [],
        final_output={"agent_output": agent_output, "ground_truth": ground_truth},
        session_id=f"netsuite-harness-{task_id}",
    )


def evaluate_on_netsuite(
    transaction_ids: Sequence[str] | None = None,
    agent_fn: AgentFn | None = None,
    *,
    judge: Judge,
    account_id: str | None = None,
    token: str | None = None,
    transactions: Sequence[TransactionRecord] | None = None,
) -> HarnessReport:
    """Evaluate ``agent_fn`` against audited NetSuite transactions.

    Either ``transactions`` (pre-loaded fixture data) or
    ``transaction_ids`` plus ``account_id`` and ``token`` (live fetch)
    must be supplied.

    Args:
        transaction_ids: Transaction ids for live fetch.
        agent_fn: Callable that receives a :class:`Task` and returns the
            proposed booking as a string.
        judge: A configured :class:`Judge`.
        account_id: NetSuite account id (subdomain) for live fetch.
        token: OAuth bearer token for live fetch.
        transactions: Pre-loaded :class:`TransactionRecord` objects.

    Returns:
        A :class:`HarnessReport` with per-transaction scores.

    Raises:
        ConfigError: If the data source is incomplete or ``agent_fn`` is None.

    Example:
        >>> evaluate_on_netsuite.__name__
        'evaluate_on_netsuite'
    """
    if agent_fn is None:
        raise ConfigError("agent_fn is required")
    records = _resolve_transactions(transaction_ids, account_id, token, transactions)
    harness = NetSuiteHarness(records)
    tasks = harness.list_tasks()
    results: list[PerTaskResult] = []

    for task in tasks:
        ctx = harness.setup(task)
        err = ""
        score = Score(value=0.0, reasoning="not run")
        try:
            agent_output = agent_fn(task)
            gt = harness.ground_truth(task)
            traj = _build_trajectory(
                task_id=task.task_id,
                agent_output=str(agent_output),
                ground_truth=str(gt.attrs.get("booking", "")),
            )
            verdict = judge.score_trajectory(traj, rubric=_RUBRIC, cache=False)
            score = Score(
                value=verdict.score,
                reasoning=verdict.reasoning,
                detail={"judge_model": verdict.judge_model},
            )
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
        finally:
            harness.teardown(ctx)
        results.append(
            PerTaskResult(task_id=task.task_id, title=task.title, score=score, error=err)
        )

    n_err = sum(1 for r in results if r.error)
    mean = sum(r.score.value for r in results) / len(results) if results else 0.0
    return HarnessReport(
        harness="netsuite",
        n_tasks=len(results),
        n_errors=n_err,
        mean_score=mean,
        per_task=results,
    )


def _resolve_transactions(
    transaction_ids: Sequence[str] | None,
    account_id: str | None,
    token: str | None,
    transactions: Sequence[TransactionRecord] | None,
) -> list[TransactionRecord]:
    """Pick the transaction source: explicit records or live fetch."""
    if transactions is not None:
        return list(transactions)
    if not transaction_ids:
        raise ConfigError("either transactions or transaction_ids must be provided")
    if not account_id or not token:
        raise ConfigError("account_id and token are required for live fetch")
    return _fetch_via_httpx(transaction_ids, account_id=account_id, token=token)


__all__ = [
    "AgentFn",
    "NetSuiteHarness",
    "TransactionRecord",
    "evaluate_on_netsuite",
]
