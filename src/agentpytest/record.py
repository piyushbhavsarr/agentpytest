"""Cassette read/write, tools.lock hashing, and frozen-clock / seeded-rng fixtures.

Cassette schema v1::

    {
      "schema": 1,
      "meta": {...},
      "tools_lock": {...},
      "spans": [...],
      "final_state": {...},
      "cost": {...},
      "judge_verdicts": [...]
    }
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from .errors import CassetteError
from .models import Trajectory

SCHEMA_VERSION = 1


def write_cassette(
    path: str | Path, trajectory: Trajectory, *, tools_lock: Mapping[str, Any] | None = None
) -> Path:
    """Write a trajectory to ``path`` in cassette schema v1.

    Args:
        path: Destination JSON file.
        trajectory: Trajectory to serialize.
        tools_lock: Optional tool-version manifest dict.

    Returns:
        The :class:`pathlib.Path` written to.

    Raises:
        CassetteError: If serialization fails.

    Example:
        >>> import tempfile, os
        >>> from agentpytest.models import Trajectory
        >>> traj = Trajectory.from_otel_spans([], final_output="x", session_id="s")
        >>> p = os.path.join(tempfile.gettempdir(), "c.json")
        >>> _ = write_cassette(p, traj)
        >>> Path(p).exists()
        True
    """
    p = Path(path)
    payload: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "meta": trajectory.meta.model_dump(),
        "tools_lock": dict(tools_lock) if tools_lock else {},
        "spans": [s.model_dump() for s in trajectory.spans],
        "final_state": trajectory.final_state.model_dump(),
        "cost": trajectory.cost.model_dump(),
        "judge_verdicts": [v.model_dump() for v in trajectory.judge_verdicts],
    }
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    except OSError as exc:
        raise CassetteError(f"could not write cassette {p}: {exc}") from exc
    return p


def read_cassette(path: str | Path) -> Trajectory:
    """Read a cassette and return a :class:`Trajectory`.

    Args:
        path: Source JSON file.

    Returns:
        The deserialized :class:`Trajectory`.

    Raises:
        CassetteError: If the file is missing, malformed, or version-incompatible.

    Example:
        >>> import tempfile, os
        >>> from agentpytest.models import Trajectory
        >>> traj = Trajectory.from_otel_spans([], final_output="x", session_id="s")
        >>> p = os.path.join(tempfile.gettempdir(), "c2.json")
        >>> _ = write_cassette(p, traj)
        >>> read_cassette(p).meta.session_id
        's'
    """
    p = Path(path)
    if not p.exists():
        raise CassetteError(f"cassette not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CassetteError(f"could not parse cassette {p}: {exc}") from exc
    schema = data.get("schema")
    if schema != SCHEMA_VERSION:
        raise CassetteError(f"cassette schema {schema!r} != supported {SCHEMA_VERSION}")
    try:
        traj = Trajectory.model_validate(
            {
                "meta": data["meta"],
                "spans": data.get("spans", []),
                "final_state": data.get("final_state", {"status": "success", "attrs": {}}),
                "cost": data.get("cost", {}),
                "judge_verdicts": data.get("judge_verdicts", []),
            }
        )
    except Exception as exc:
        raise CassetteError(f"cassette payload invalid: {exc}") from exc
    return traj


def tools_lock_hash(tools_lock: Mapping[str, Any]) -> str:
    """Return a stable sha256 hash of a tools-lock manifest.

    Example:
        >>> tools_lock_hash({"a": 1}) == tools_lock_hash({"a": 1})
        True
    """
    blob = json.dumps(tools_lock, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def diff_trajectories(baseline: Trajectory, candidate: Trajectory) -> dict[str, Any]:
    """Return a coarse structural diff between two trajectories.

    The diff is intentionally shallow (counts + status); semantic comparison
    is the judge's job.

    Example:
        >>> from agentpytest.models import Trajectory
        >>> a = Trajectory.from_otel_spans([], final_output="x", session_id="s")
        >>> b = Trajectory.from_otel_spans([], final_output="x", session_id="s")
        >>> diff_trajectories(a, b)["span_count_delta"]
        0
    """
    return {
        "span_count_delta": len(candidate.spans) - len(baseline.spans),
        "status_changed": baseline.final_state.status != candidate.final_state.status,
        "baseline_status": baseline.final_state.status,
        "candidate_status": candidate.final_state.status,
        "baseline_hash": baseline.content_hash(),
        "candidate_hash": candidate.content_hash(),
    }


@contextlib.contextmanager
def frozen_clock(epoch_ns: int = 0) -> Iterator[int]:
    """Context manager that yields a frozen integer clock value.

    Note: this does not patch :mod:`time`; tests that need wall-clock control
    should use the ``frozen_clock`` pytest fixture (see :mod:`agentpytest.plugin`)
    which patches a clock callable in the test's scope.

    Example:
        >>> with frozen_clock(42) as t:
        ...     t
        42
    """
    yield epoch_ns


__all__ = [
    "SCHEMA_VERSION",
    "diff_trajectories",
    "frozen_clock",
    "read_cassette",
    "tools_lock_hash",
    "write_cassette",
]
