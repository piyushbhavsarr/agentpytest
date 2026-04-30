"""FHIR healthcare harness for agentpytest (spec §3.3, §5.7, §9).

Ground truth: past completed encounters from an EHR — patient context as
prompt, recorded outcome (scheduled disposition / discharge note) as
target. Defaults to no-egress mode: refuses to talk to any non-localhost
FHIR endpoint unless ``no_egress=False`` is explicitly passed.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlparse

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

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class EncounterRecord(BaseModel):
    """A single completed encounter used as a ground-truth task.

    Args:
        encounter_id: FHIR Encounter resource id.
        title: Short human label (e.g. ``"f/u diabetes"``).
        patient_context: Demographics + relevant history surfaced to the
            agent as prompt. PHI MUST be de-identified before storage.
        outcome: Recorded outcome (disposition, follow-up, prescription).
        attrs: Optional free-form metadata.
    """

    model_config = ConfigDict(extra="forbid")

    encounter_id: str
    title: str = ""
    patient_context: str = ""
    outcome: str = ""
    attrs: dict[str, str] = Field(default_factory=dict)


AgentFn = Callable[[Task], str]
"""Agent signature: receives a :class:`Task` and returns a clinical plan."""


_RUBRIC = """\
You are scoring an autonomous clinical / scheduling agent's proposed
plan for a patient encounter, against the recorded outcome of the same
encounter from the EHR.

The agent was shown the patient context. Its proposal is in the
trajectory's final_output as `agent_output`. The recorded outcome is in
`ground_truth`.

Score in [0, 1] how well the agent's plan matches the recorded outcome.
Reward equivalent plans expressed differently (e.g. "telehealth f/u in
2 weeks" vs "telemedicine follow-up, 14 days"). Penalize:
- Plans that change the disposition (e.g. discharge home vs admit).
- Plans that miss critical follow-up items present in the outcome.
- Plans that propose unsafe medications or doses.

Return JSON: {"score": float in [0, 1], "reasoning": short string}.
"""


def _is_local(url: str) -> bool:
    """Return True iff ``url`` points at localhost (no-egress safe)."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host in _LOCAL_HOSTS


def _fetch_via_fhirclient(
    encounter_ids: Sequence[str], *, fhir_base_url: str
) -> list[EncounterRecord]:
    """Fetch encounters via fhirclient; lazy-imports the SDK."""
    try:
        from fhirclient import client as fc
        from fhirclient.models import encounter as enc_mod
    except ImportError as exc:  # pragma: no cover - exercised via unit test mock
        raise ConfigError(
            "fhirclient is required for live FHIR access; "
            "install with `pip install agentpytest-harness-fhir[live]`"
        ) from exc

    settings = {"app_id": "agentpytest", "api_base": fhir_base_url}
    smart = fc.FHIRClient(settings=settings)
    out: list[EncounterRecord] = []
    for eid in encounter_ids:
        raw = enc_mod.Encounter.read(eid, smart.server)
        out.append(_encounter_from_resource(eid, raw))
    return out


def _encounter_from_resource(encounter_id: str, raw: Any) -> EncounterRecord:
    """Map a fhirclient Encounter resource (or dict) to :class:`EncounterRecord`."""
    as_dict: dict[str, Any]
    if hasattr(raw, "as_json"):
        as_dict = dict(raw.as_json())
    elif isinstance(raw, dict):
        as_dict = raw
    else:
        as_dict = {}
    title = str(as_dict.get("type", "") or as_dict.get("reasonCode", "") or "")
    ctx = str(as_dict.get("subject", "") or as_dict.get("patient_context", ""))
    outcome = str(as_dict.get("hospitalization", "") or as_dict.get("outcome", ""))
    return EncounterRecord(
        encounter_id=encounter_id,
        title=title,
        patient_context=ctx,
        outcome=outcome,
    )


class FHIRHarness:
    """Concrete :class:`Harness` over a list of FHIR encounters.

    Args:
        encounters: Pre-loaded :class:`EncounterRecord` objects.

    Example:
        >>> FHIRHarness([]).list_tasks()
        []
    """

    def __init__(self, encounters: Sequence[EncounterRecord]) -> None:
        self.encounters = list(encounters)

    def list_tasks(self) -> list[Task]:
        """Return one :class:`Task` per encounter."""
        return [
            Task(
                task_id=e.encounter_id,
                title=e.title,
                description=_task_prompt(e),
                attrs={},
            )
            for e in self.encounters
        ]

    def setup(self, task: Task) -> Context:
        """Return a :class:`Context` carrying the patient context as prompt."""
        return Context(task_id=task.task_id, workdir="", attrs={"prompt": task.description})

    def teardown(self, ctx: Context) -> None:
        """No-op — FHIR harness allocates no per-task resources."""
        return None

    def ground_truth(self, task: Task) -> FinalState:
        """Return the recorded outcome as the ground-truth final state."""
        rec = self._lookup(task.task_id)
        return FinalState(
            status="success",
            attrs={"outcome": rec.outcome, "encounter_id": rec.encounter_id},
        )

    def _lookup(self, encounter_id: str) -> EncounterRecord:
        for e in self.encounters:
            if e.encounter_id == encounter_id:
                return e
        raise ConfigError(f"unknown encounter_id: {encounter_id!r}")


def _task_prompt(e: EncounterRecord) -> str:
    """Build the prompt the agent will see for ``e``."""
    parts: list[str] = []
    if e.title:
        parts.append(f"# Encounter: {e.title}")
    if e.patient_context:
        parts.append(f"## Patient context\n{e.patient_context}")
    parts.append("Propose the clinical plan / disposition for this encounter.")
    return "\n\n".join(parts)


def _build_trajectory(*, task_id: str, agent_output: str, ground_truth: str) -> Trajectory:
    """Wrap agent output and ground truth in a :class:`Trajectory` for judging."""
    return Trajectory.from_otel_spans(
        [],
        final_output={"agent_output": agent_output, "ground_truth": ground_truth},
        session_id=f"fhir-harness-{task_id}",
    )


def evaluate_on_fhir(
    encounter_ids: Sequence[str] | None = None,
    agent_fn: AgentFn | None = None,
    *,
    judge: Judge,
    fhir_base_url: str | None = None,
    no_egress: bool = True,
    encounters: Sequence[EncounterRecord] | None = None,
) -> HarnessReport:
    """Evaluate ``agent_fn`` against past completed FHIR encounters.

    By default ``no_egress=True``: the harness refuses to talk to any
    non-``localhost`` FHIR endpoint. Pass ``no_egress=False`` only with
    explicit data-handling clearance.

    Args:
        encounter_ids: Encounter ids for live fetch.
        agent_fn: Callable that receives a :class:`Task` and returns the
            proposed clinical plan as a string.
        judge: A configured :class:`Judge`. A local-first judge (Ollama /
            vLLM behind a localhost URL) is strongly recommended.
        fhir_base_url: FHIR server base URL for live fetch.
        no_egress: When True (default), refuse non-localhost FHIR URLs.
        encounters: Pre-loaded :class:`EncounterRecord` objects. Preferred
            for tests and CI.

    Returns:
        A :class:`HarnessReport` with per-encounter scores.

    Raises:
        ConfigError: If the data source is incomplete, ``agent_fn`` is
            None, or ``no_egress=True`` and the URL is not local.

    Example:
        >>> evaluate_on_fhir.__name__
        'evaluate_on_fhir'
    """
    if agent_fn is None:
        raise ConfigError("agent_fn is required")
    records = _resolve_encounters(encounter_ids, fhir_base_url, no_egress, encounters)
    harness = FHIRHarness(records)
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
                ground_truth=str(gt.attrs.get("outcome", "")),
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
        harness="fhir",
        n_tasks=len(results),
        n_errors=n_err,
        mean_score=mean,
        per_task=results,
    )


def _resolve_encounters(
    encounter_ids: Sequence[str] | None,
    fhir_base_url: str | None,
    no_egress: bool,
    encounters: Sequence[EncounterRecord] | None,
) -> list[EncounterRecord]:
    """Pick the encounter source: explicit records or live fetch (no-egress checked)."""
    if encounters is not None:
        return list(encounters)
    if not encounter_ids:
        raise ConfigError("either encounters or encounter_ids must be provided")
    if not fhir_base_url:
        raise ConfigError("fhir_base_url is required for live fetch")
    if no_egress and not _is_local(fhir_base_url):
        raise ConfigError(
            f"no_egress=True refuses non-localhost FHIR URL {fhir_base_url!r}; "
            "pass no_egress=False only with explicit data-handling clearance"
        )
    return _fetch_via_fhirclient(encounter_ids, fhir_base_url=fhir_base_url)


__all__ = [
    "AgentFn",
    "EncounterRecord",
    "FHIRHarness",
    "evaluate_on_fhir",
]
