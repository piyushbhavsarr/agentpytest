"""TRAIL failure-mode detectors (spec §5.6).

Port of the TRAIL taxonomy (Patronus) as ~20 detectors. Each detector is
judge-driven (per spec §3 design principle 3 — judge-first scoring), even the
ones that look heuristic: a regex/duplicate match is provided to the judge as
*evidence*, the judge is the arbiter.

Public API
----------

* :func:`detect_<name>` — one callable per detector (e.g. :func:`detect_hallucination`).
* :func:`detect_all` — run every detector (or a category subset) in a single
  batched judge call. Falls back to per-detector judging if the batched
  response cannot be parsed.
* :data:`DETECTORS` — registry mapping detector name to its callable, for
  plugin discovery. Iteration order is stable.
* :class:`Failure` — re-export of :class:`agentpytest.models.Failure`.

Tiering
-------

Each detector accepts ``tier="local" | "frontier"``. The tier picks a default
model when no ``judge=`` is passed (cheap local model for always-on, frontier
model for CI gates). When a ``judge=`` is provided, ``tier`` is purely a
documentation hint.

Caching
-------

Verdicts are written to ``trajectory.judge_verdicts`` keyed on
``sha256(rubric_version + rubric + windowed_excerpt + model)``. Re-running the
same detector against the same trajectory is free.

Example:
    >>> from agentpytest.models import Trajectory
    >>> from agentpytest.judge import Judge
    >>> from agentpytest.trail import detect_all, DETECTORS
    >>> j = Judge("m", completion_fn=lambda **kw: {
    ...     "choices": [{"message": {"content": '{"results": {}}'}}]
    ... })
    >>> t = Trajectory.from_otel_spans([], final_output="ok", session_id="s")
    >>> detect_all(t, judge=j)
    []
    >>> "hallucination" in DETECTORS
    True
"""

from __future__ import annotations

from ..models import Failure
from ._base import DEFAULT_FRONTIER_MODEL, DEFAULT_LOCAL_MODEL, Tier
from .registry import ALL_SPECS, DETECTORS, SPECS_BY_NAME, detect_all

# Bind every detector callable as a module attribute under the ``detect_<name>``
# name. This is what users import (e.g. ``from agentpytest.trail import
# detect_hallucination``).
for _name, _fn in DETECTORS.items():
    globals()[f"detect_{_name}"] = _fn

# Build __all__ deterministically.
__all__ = [
    "ALL_SPECS",
    "DEFAULT_FRONTIER_MODEL",
    "DEFAULT_LOCAL_MODEL",
    "DETECTORS",
    "Failure",
    "SPECS_BY_NAME",
    "Tier",
    "detect_all",
    *sorted(f"detect_{n}" for n in DETECTORS),
]
