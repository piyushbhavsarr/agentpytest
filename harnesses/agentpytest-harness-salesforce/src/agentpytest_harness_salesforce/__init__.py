"""Salesforce sales harness for agentpytest (spec §3.3, §5.7).

Ground truth: past closed-won opportunities — the lead context is the
prompt, the recorded touch sequence is the target outcome. Scoring is
judge-based semantic equivalence.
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


class OpportunityRecord(BaseModel):
    """A single closed-won opportunity used as a ground-truth task.

    Args:
        opportunity_id: Salesforce Opportunity id.
        name: Opportunity / deal name.
        lead_context: Account, contact, and lead context surfaced to the
            agent as its prompt.
        touches: Recorded sequence of activities that converted the deal,
            joined into a single human-readable string.
        stage: Stage at capture (typically ``"Closed Won"``).
        attrs: Optional free-form metadata.
    """

    model_config = ConfigDict(extra="forbid")

    opportunity_id: str
    name: str = ""
    lead_context: str = ""
    touches: str = ""
    stage: str = "Closed Won"
    attrs: dict[str, str] = Field(default_factory=dict)


AgentFn = Callable[[Task], str]
"""Agent signature: receives a :class:`Task` and returns a touch sequence."""


_RUBRIC = """\
You are scoring an autonomous sales agent's proposed next-best-action
sequence for converting a lead, against the actually-recorded sequence of
touches that closed the same deal.

The agent was shown the lead context. Its proposed sequence is in the
trajectory's final_output as `agent_output`. The recorded converting
sequence is in `ground_truth`.

Score in [0, 1] how well the agent's plan matches the structure and
substance of the recorded plan. Reward equivalent strategies expressed
differently (e.g. "value-prop email then discovery call" vs "outreach
email then qualifying meeting"). Penalize:
- Plans that skip critical touches the recorded sequence relied on.
- Plans that propose unrelated activities.
- Single-step plans where the recorded sequence required multiple touches.

Return JSON: {"score": float in [0, 1], "reasoning": short string}.
"""


def _fetch_via_simple_salesforce(
    opportunity_ids: Sequence[str],
    *,
    instance_url: str,
    access_token: str,
) -> list[OpportunityRecord]:
    """Fetch opportunities via the live API; lazy-imports simple-salesforce."""
    try:
        from simple_salesforce import Salesforce
    except ImportError as exc:  # pragma: no cover - exercised via unit test mock
        raise ConfigError(
            "simple-salesforce is required for live access; "
            "install with `pip install agentpytest-harness-salesforce[live]`"
        ) from exc

    sf = Salesforce(instance_url=instance_url, session_id=access_token)
    out: list[OpportunityRecord] = []
    for oid in opportunity_ids:
        raw: dict[str, Any] = sf.Opportunity.get(oid)
        out.append(_opportunity_from_api(oid, raw))
    return out


def _opportunity_from_api(opportunity_id: str, raw: dict[str, Any]) -> OpportunityRecord:
    """Map a Salesforce REST payload to :class:`OpportunityRecord`."""
    name = str(raw.get("Name", "") or "")
    lead = str(raw.get("Description", "") or raw.get("LeadSource", ""))
    touches = str(raw.get("ActivityHistory", "") or raw.get("Touches", ""))
    stage = str(raw.get("StageName", "Closed Won"))
    return OpportunityRecord(
        opportunity_id=opportunity_id,
        name=name,
        lead_context=lead,
        touches=touches,
        stage=stage,
    )


class SalesforceHarness:
    """Concrete :class:`Harness` over a list of Salesforce opportunities.

    Args:
        opportunities: Pre-loaded :class:`OpportunityRecord` objects.

    Example:
        >>> SalesforceHarness([]).list_tasks()
        []
    """

    def __init__(self, opportunities: Sequence[OpportunityRecord]) -> None:
        self.opportunities = list(opportunities)

    def list_tasks(self) -> list[Task]:
        """Return one :class:`Task` per opportunity."""
        return [
            Task(
                task_id=op.opportunity_id,
                title=op.name,
                description=_task_prompt(op),
                attrs={"stage": op.stage},
            )
            for op in self.opportunities
        ]

    def setup(self, task: Task) -> Context:
        """Return a :class:`Context` carrying the lead context as prompt."""
        return Context(task_id=task.task_id, workdir="", attrs={"prompt": task.description})

    def teardown(self, ctx: Context) -> None:
        """No-op — Salesforce harness allocates no per-task resources."""
        return None

    def ground_truth(self, task: Task) -> FinalState:
        """Return the recorded touch sequence as the ground-truth final state."""
        rec = self._lookup(task.task_id)
        return FinalState(
            status="success",
            attrs={"touches": rec.touches, "opportunity_id": rec.opportunity_id},
        )

    def _lookup(self, opportunity_id: str) -> OpportunityRecord:
        for op in self.opportunities:
            if op.opportunity_id == opportunity_id:
                return op
        raise ConfigError(f"unknown opportunity_id: {opportunity_id!r}")


def _task_prompt(op: OpportunityRecord) -> str:
    """Build the prompt the agent will see for ``op``."""
    parts: list[str] = []
    if op.name:
        parts.append(f"# Opportunity: {op.name}")
    if op.lead_context:
        parts.append(f"## Lead context\n{op.lead_context}")
    parts.append("Propose the next-best-action sequence to close this deal.")
    return "\n\n".join(parts)


def _build_trajectory(*, task_id: str, agent_output: str, ground_truth: str) -> Trajectory:
    """Wrap agent output and ground truth in a :class:`Trajectory` for judging."""
    return Trajectory.from_otel_spans(
        [],
        final_output={"agent_output": agent_output, "ground_truth": ground_truth},
        session_id=f"salesforce-harness-{task_id}",
    )


def evaluate_on_salesforce(
    opportunity_ids: Sequence[str] | None = None,
    agent_fn: AgentFn | None = None,
    *,
    judge: Judge,
    instance_url: str | None = None,
    access_token: str | None = None,
    opportunities: Sequence[OpportunityRecord] | None = None,
) -> HarnessReport:
    """Evaluate ``agent_fn`` against past closed-won Salesforce opportunities.

    Either ``opportunities`` (pre-loaded fixture data) or
    ``opportunity_ids`` plus ``instance_url`` and ``access_token`` (live
    fetch) must be supplied.

    Args:
        opportunity_ids: Opportunity ids for live fetch.
        agent_fn: Callable that receives a :class:`Task` and returns the
            proposed touch sequence.
        judge: A configured :class:`Judge`.
        instance_url: Salesforce instance URL for live fetch.
        access_token: Session id / OAuth bearer for live fetch.
        opportunities: Pre-loaded :class:`OpportunityRecord` objects.
            Preferred for tests and CI.

    Returns:
        A :class:`HarnessReport` with per-opportunity scores.

    Raises:
        ConfigError: If the data source is incomplete or ``agent_fn`` is None.

    Example:
        >>> evaluate_on_salesforce.__name__
        'evaluate_on_salesforce'
    """
    if agent_fn is None:
        raise ConfigError("agent_fn is required")
    records = _resolve_opportunities(opportunity_ids, instance_url, access_token, opportunities)
    harness = SalesforceHarness(records)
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
                ground_truth=str(gt.attrs.get("touches", "")),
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
        harness="salesforce",
        n_tasks=len(results),
        n_errors=n_err,
        mean_score=mean,
        per_task=results,
    )


def _resolve_opportunities(
    opportunity_ids: Sequence[str] | None,
    instance_url: str | None,
    access_token: str | None,
    opportunities: Sequence[OpportunityRecord] | None,
) -> list[OpportunityRecord]:
    """Pick the opportunity source: explicit records or live fetch."""
    if opportunities is not None:
        return list(opportunities)
    if not opportunity_ids:
        raise ConfigError("either opportunities or opportunity_ids must be provided")
    if not instance_url or not access_token:
        raise ConfigError("instance_url and access_token are required for live fetch")
    return _fetch_via_simple_salesforce(
        opportunity_ids, instance_url=instance_url, access_token=access_token
    )


__all__ = [
    "AgentFn",
    "OpportunityRecord",
    "SalesforceHarness",
    "evaluate_on_salesforce",
]
