"""PagerDuty SRE harness for agentpytest (spec §3.3, §5.7).

Ground truth: past resolved incidents — alert payload as prompt, the
recorded resolution actions / post-mortem summary as the target outcome.
Scoring is judge-based semantic equivalence per the pattern established in
``agentpytest.harnesses.repo``.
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


class IncidentRecord(BaseModel):
    """A single PagerDuty incident used as a ground-truth task.

    Args:
        incident_id: PagerDuty incident id (e.g. ``"P123ABC"``).
        title: Short human-readable label for the incident.
        alert_payload: Alert body / details surfaced to the agent as prompt.
        resolution: Resolution actions / post-mortem summary — the target
            outcome the agent is scored against.
        status: Incident status at the time of capture (e.g. ``"resolved"``).
        attrs: Optional free-form metadata (severity, service, etc.).
    """

    model_config = ConfigDict(extra="forbid")

    incident_id: str
    title: str = ""
    alert_payload: str = ""
    resolution: str = ""
    status: str = "resolved"
    attrs: dict[str, str] = Field(default_factory=dict)


AgentFn = Callable[[Task], str]
"""Agent signature: receives a :class:`Task` and returns a remediation string."""


_RUBRIC = """\
You are scoring an autonomous SRE agent's proposed remediation for a
past PagerDuty incident.

The agent was shown the original alert payload. Its proposed remediation
is in the trajectory's final_output as `agent_output`. The historically
recorded resolution / post-mortem summary is in `ground_truth`.

Score in [0, 1] how well the agent's proposal would have resolved the
same incident as the recorded resolution. Reward semantically equivalent
remediations even when wording differs (e.g. "restart the pod" vs
"recreate the deployment"). Penalize:
- Proposals that change behavior the recorded resolution did not.
- Proposals that ignore the alert and suggest unrelated work.
- Vague restatements of the alert with no actionable step.

Return JSON: {"score": float in [0, 1], "reasoning": short string}.
"""


def _fetch_incidents_via_pdpyras(
    incident_ids: Sequence[str], *, api_token: str
) -> list[IncidentRecord]:
    """Fetch incidents from the live PagerDuty API; lazy-imports pdpyras."""
    try:
        import pdpyras
    except ImportError as exc:  # pragma: no cover - exercised via unit test mock
        raise ConfigError(
            "pdpyras is required for live PagerDuty access; "
            "install with `pip install agentpytest-harness-pagerduty[live]`"
        ) from exc

    session = pdpyras.APISession(api_token)
    out: list[IncidentRecord] = []
    for iid in incident_ids:
        raw: dict[str, Any] = session.rget(f"/incidents/{iid}")
        out.append(_incident_from_api(iid, raw))
    return out


def _incident_from_api(incident_id: str, raw: dict[str, Any]) -> IncidentRecord:
    """Map a PagerDuty REST payload to :class:`IncidentRecord`."""
    title = str(raw.get("title", "") or raw.get("summary", ""))
    payload = str(raw.get("description", "") or raw.get("body", "") or title)
    resolution = str(raw.get("resolution", "") or raw.get("post_mortem", ""))
    status = str(raw.get("status", "resolved"))
    return IncidentRecord(
        incident_id=incident_id,
        title=title,
        alert_payload=payload,
        resolution=resolution,
        status=status,
    )


class PagerDutyHarness:
    """Concrete :class:`Harness` over a list of PagerDuty incidents.

    Args:
        incidents: Pre-loaded :class:`IncidentRecord` objects (the test /
            fixture-driven path).

    Example:
        >>> PagerDutyHarness([]).list_tasks()
        []
    """

    def __init__(self, incidents: Sequence[IncidentRecord]) -> None:
        self.incidents = list(incidents)

    def list_tasks(self) -> list[Task]:
        """Return one :class:`Task` per incident in :attr:`incidents`."""
        return [
            Task(
                task_id=inc.incident_id,
                title=inc.title,
                description=_task_prompt(inc),
                attrs={"status": inc.status},
            )
            for inc in self.incidents
        ]

    def setup(self, task: Task) -> Context:
        """Return a :class:`Context` carrying the alert payload as prompt."""
        return Context(task_id=task.task_id, workdir="", attrs={"prompt": task.description})

    def teardown(self, ctx: Context) -> None:
        """No-op — PagerDuty harness allocates no per-task resources."""
        return None

    def ground_truth(self, task: Task) -> FinalState:
        """Return the recorded resolution as the ground-truth final state."""
        rec = self._lookup(task.task_id)
        return FinalState(
            status="success",
            attrs={"resolution": rec.resolution, "incident_id": rec.incident_id},
        )

    def _lookup(self, incident_id: str) -> IncidentRecord:
        for inc in self.incidents:
            if inc.incident_id == incident_id:
                return inc
        raise ConfigError(f"unknown incident_id: {incident_id!r}")


def _task_prompt(inc: IncidentRecord) -> str:
    """Build the prompt the agent will see for ``inc``."""
    parts: list[str] = []
    if inc.title:
        parts.append(f"# Incident: {inc.title}")
    if inc.alert_payload:
        parts.append(f"## Alert payload\n{inc.alert_payload}")
    parts.append("Propose the remediation steps to resolve this incident.")
    return "\n\n".join(parts)


def _build_trajectory(*, task_id: str, agent_output: str, ground_truth: str) -> Trajectory:
    """Wrap agent output and ground truth in a :class:`Trajectory` for judging."""
    return Trajectory.from_otel_spans(
        [],
        final_output={"agent_output": agent_output, "ground_truth": ground_truth},
        session_id=f"pagerduty-harness-{task_id}",
    )


def evaluate_on_pagerduty(
    incident_ids: Sequence[str] | None = None,
    agent_fn: AgentFn | None = None,
    *,
    judge: Judge,
    api_token: str | None = None,
    incidents: Sequence[IncidentRecord] | None = None,
) -> HarnessReport:
    """Evaluate ``agent_fn`` against past resolved PagerDuty incidents.

    Either ``incidents`` (pre-loaded fixture data) or ``incident_ids`` plus
    ``api_token`` (live fetch via ``pdpyras``) must be supplied.

    Args:
        incident_ids: Incident ids to fetch from the live API. Required when
            ``incidents`` is not supplied.
        agent_fn: Callable that receives a :class:`Task` and returns the
            proposed remediation as a string.
        judge: A configured :class:`Judge` used to score remediation
            equivalence.
        api_token: PagerDuty API token. Required for live fetch; ignored
            when ``incidents`` is supplied.
        incidents: Pre-loaded :class:`IncidentRecord` objects. Preferred
            for tests and CI.

    Returns:
        A :class:`HarnessReport` with per-incident scores.

    Raises:
        ConfigError: If no incidents can be resolved or ``agent_fn`` is None.

    Example:
        >>> evaluate_on_pagerduty.__name__
        'evaluate_on_pagerduty'
    """
    if agent_fn is None:
        raise ConfigError("agent_fn is required")
    records = _resolve_incidents(incident_ids, api_token, incidents)
    harness = PagerDutyHarness(records)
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
                ground_truth=str(gt.attrs.get("resolution", "")),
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
        harness="pagerduty",
        n_tasks=len(results),
        n_errors=n_err,
        mean_score=mean,
        per_task=results,
    )


def _resolve_incidents(
    incident_ids: Sequence[str] | None,
    api_token: str | None,
    incidents: Sequence[IncidentRecord] | None,
) -> list[IncidentRecord]:
    """Pick the incident source: explicit records or live fetch."""
    if incidents is not None:
        return list(incidents)
    if not incident_ids:
        raise ConfigError("either incidents or incident_ids must be provided")
    if not api_token:
        raise ConfigError("api_token is required for live PagerDuty fetch")
    return _fetch_incidents_via_pdpyras(incident_ids, api_token=api_token)


__all__ = [
    "AgentFn",
    "IncidentRecord",
    "PagerDutyHarness",
    "evaluate_on_pagerduty",
]
