"""Harness protocol and reference implementations.

A *harness* maps a domain-specific source of past behavior (merged PRs,
incidents, closed-won deals, audited transactions, EHR audit logs) into a
common shape — a list of :class:`Task` objects with a ``setup``,
``teardown``, and ``ground_truth`` for each. The pytest-side scoring code
treats every domain identically once the harness has produced a task and a
trajectory.

The repo harness ships in-tree as the v0.2 reference implementation; other
harnesses (PagerDuty, Salesforce, NetSuite, FHIR) are planned as separate
packages per spec §5.7.
"""

from __future__ import annotations

from .base import Context, Harness, HarnessReport, PerTaskResult, Task

__all__ = [
    "Context",
    "Harness",
    "HarnessReport",
    "PerTaskResult",
    "Task",
]
