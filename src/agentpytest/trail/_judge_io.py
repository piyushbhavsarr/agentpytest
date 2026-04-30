"""Bridge between TRAIL detectors and the :class:`Judge` abstraction.

We do not reuse :meth:`Judge.score_trajectory` because TRAIL needs a different
structured-output schema (``flag/reasoning/evidence/span_ids``) plus a batched
mode. Instead we drive the judge's underlying completion call directly. The
batched path asks one question per detector in a single LLM round-trip.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any

from ..errors import JudgeError
from ..judge import Judge, JudgeEnsemble, _extract_content
from ..models import Trajectory, Verdict
from ._base import (
    DetectorSpec,
    JudgedAnswer,
    JudgeLike,
    _parse_batch,
    _parse_single,
)


def _resolve_judge(judge: JudgeLike) -> Judge:
    """Pick a single :class:`Judge` to call.

    For ensembles, we use the first member: TRAIL detectors are intentionally
    cheap and the user opts into ensembling by passing one explicitly per call.
    """
    if isinstance(judge, JudgeEnsemble):
        if not judge.judges:
            raise JudgeError("ensemble has no judges")
        return judge.judges[0]
    return judge


def _model_id(judge: JudgeLike) -> str:
    return judge.model


def _detector_cache_key(model: str, spec: DetectorSpec, excerpt: str) -> str:
    h = hashlib.sha256()
    h.update(b"trail|")
    h.update(model.encode("utf-8"))
    h.update(b"|")
    h.update(spec.name.encode("utf-8"))
    h.update(b"|")
    h.update(spec.rubric_version.encode("utf-8"))
    h.update(b"|")
    h.update(spec.rubric.encode("utf-8"))
    h.update(b"|")
    h.update(excerpt.encode("utf-8"))
    return h.hexdigest()


def _batch_cache_key(model: str, specs: Sequence[DetectorSpec], excerpt: str) -> str:
    h = hashlib.sha256()
    h.update(b"trail-batch|")
    h.update(model.encode("utf-8"))
    h.update(b"|")
    for s in specs:
        h.update(s.name.encode("utf-8"))
        h.update(b"=")
        h.update(s.rubric_version.encode("utf-8"))
        h.update(b";")
    h.update(b"|")
    h.update(excerpt.encode("utf-8"))
    return h.hexdigest()


def _system_single() -> str:
    return (
        "You are a strict failure-mode detector for AI-agent trajectories. "
        "You will be given a rubric and a trajectory excerpt. Decide whether "
        "the named failure is present. Respond with a JSON object only, with "
        "keys: flag (0 or 1), reasoning (short string), evidence (short "
        "quoted string from the trajectory or empty), span_ids (list of span "
        "ids supporting the flag). Output JSON only, no prose."
    )


def _system_batch() -> str:
    return (
        "You are a strict failure-mode detector for AI-agent trajectories. "
        "You will be given a trajectory excerpt and a numbered list of yes/no "
        "questions, each with a name and a rubric. For each, decide whether "
        "the failure is present. Respond with a JSON object: {\"results\": "
        "{name: {flag: 0|1, reasoning: str, evidence: str, span_ids: [str]}}}. "
        "Output JSON only, no prose."
    )


def _user_single(spec: DetectorSpec, excerpt: str) -> str:
    return (
        f"# Detector\n{spec.name}\n\n"
        f"# Question\n{spec.question}\n\n"
        f"# Rubric\n{spec.rubric}\n\n"
        f"# Trajectory excerpt\n{excerpt}"
    )


def _user_batch(specs: Sequence[DetectorSpec], excerpt: str) -> str:
    sections = []
    for i, s in enumerate(specs, 1):
        sections.append(
            f"## {i}. {s.name}\nQuestion: {s.question}\nRubric: {s.rubric}"
        )
    return (
        "# Detectors\n" + "\n\n".join(sections)
        + f"\n\n# Trajectory excerpt\n{excerpt}"
    )


def call_single(judge: JudgeLike, spec: DetectorSpec, excerpt: str) -> JudgedAnswer:
    """Call the judge once for a single detector.

    Args:
        judge: The judge or ensemble.
        spec: Detector spec.
        excerpt: Pre-rendered window excerpt.

    Returns:
        A :class:`JudgedAnswer`.

    Raises:
        JudgeError: If the call fails after retries.
    """
    j = _resolve_judge(judge)
    fn = j._completion()
    last_err: Exception | None = None
    for _ in range(j.max_retries):
        try:
            kwargs: dict[str, Any] = {
                "model": j.model,
                "temperature": j.temperature,
                "messages": [
                    {"role": "system", "content": _system_single()},
                    {"role": "user", "content": _user_single(spec, excerpt)},
                ],
            }
            resp = fn(**kwargs)
            return _parse_single(_extract_content(resp))
        except JudgeError as exc:
            last_err = exc
            continue
        except Exception as exc:
            last_err = exc
            continue
    if j.fallback is not None:
        return call_single(j.fallback, spec, excerpt)
    raise JudgeError(f"trail judge {j.model} failed after retries: {last_err!r}")


def call_batch(
    judge: JudgeLike, specs: Sequence[DetectorSpec], excerpt: str
) -> dict[str, JudgedAnswer]:
    """Ask all detectors in one round-trip; fall back to per-detector on error.

    Args:
        judge: The judge.
        specs: Detector specs (deduplicated by name).
        excerpt: The shared trajectory excerpt.

    Returns:
        Mapping ``name -> JudgedAnswer``. Missing entries are silently treated
        as ``flag=0`` by callers.

    Raises:
        JudgeError: If both the batched and per-detector paths fail.
    """
    j = _resolve_judge(judge)
    fn = j._completion()
    try:
        kwargs: dict[str, Any] = {
            "model": j.model,
            "temperature": j.temperature,
            "messages": [
                {"role": "system", "content": _system_batch()},
                {"role": "user", "content": _user_batch(specs, excerpt)},
            ],
        }
        resp = fn(**kwargs)
        return _parse_batch(_extract_content(resp), [s.name for s in specs])
    except Exception:
        # fall back to per-detector
        results: dict[str, JudgedAnswer] = {}
        for spec in specs:
            try:
                results[spec.name] = call_single(judge, spec, excerpt)
            except JudgeError:
                continue
        return results


def find_cached_verdict(traj: Trajectory, cache_key: str) -> Verdict | None:
    """Return a cached :class:`Verdict` matching ``cache_key`` or ``None``."""
    for v in traj.judge_verdicts:
        if v.cache_key == cache_key:
            return v
    return None


def store_verdict(
    traj: Trajectory,
    *,
    cache_key: str,
    model: str,
    rubric: str,
    rubric_version: str,
    answer: JudgedAnswer,
    detector_name: str,
) -> Verdict:
    """Persist a detector's answer as a :class:`Verdict` on the trajectory.

    The verdict's ``score`` field is ``1 - flag`` so that a "no failure" reads
    as a passing 1.0 in the cassette. ``raw`` carries the full detector output.
    """
    rubric_hash = hashlib.sha256(
        (detector_name + "@" + rubric_version + "\n" + rubric).encode("utf-8")
    ).hexdigest()
    verdict = Verdict(
        cache_key=cache_key,
        judge_model=model,
        rubric_hash=rubric_hash,
        score=float(1 - answer.flag),
        reasoning=answer.reasoning,
        raw={
            "detector": detector_name,
            "flag": answer.flag,
            "evidence": answer.evidence,
            "span_ids": answer.span_ids,
            "rubric_version": rubric_version,
        },
    )
    traj.judge_verdicts.append(verdict)
    return verdict


def verdict_to_answer(v: Verdict) -> JudgedAnswer:
    """Reconstruct a :class:`JudgedAnswer` from a cached :class:`Verdict`."""
    raw = v.raw
    return JudgedAnswer(
        flag=int(raw.get("flag", 0)),
        reasoning=v.reasoning,
        evidence=str(raw.get("evidence", "") or ""),
        span_ids=list(raw.get("span_ids", []) or []),
    )


__all__ = [
    "_batch_cache_key",
    "_detector_cache_key",
    "_model_id",
    "call_batch",
    "call_single",
    "find_cached_verdict",
    "store_verdict",
    "verdict_to_answer",
]
