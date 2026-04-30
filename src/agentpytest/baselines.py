"""Baseline storage backends for regression tests (spec §5.10).

Three modes are specified; v0.2 ships ``actions_cache`` (the default — free
and ephemeral, restored via ``actions/cache`` in the generated workflow) and
typed-:class:`NotImplementedError` stubs for the other two.

* ``actions_cache`` — local file under ``$BASELINE_DIR``; the generated
  workflow restores/saves this dir via ``actions/cache``. From the library's
  point of view this is just a content-addressed file store.
* ``git_branch`` — dedicated ``agentpytest-baselines`` branch (planned v0.3).
* ``s3`` — S3/R2/GCS object store (planned v0.4).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from .errors import ConfigError

BaselineMode = Literal["actions_cache", "git_branch", "s3"]


class ActionsCacheBaselineStore:
    """File-backed baseline store mirroring the GitHub Actions cache layout.

    The generated workflow restores ``$BASELINE_DIR`` from
    ``actions/cache@v4`` before running the eval, then saves it on main
    pushes. From Python's side the store is just a directory of JSON files
    named ``<key>.json``; the workflow handles the upload/download.

    Args:
        root: Directory used for baselines. Created if missing.

    Example:
        >>> import tempfile, pathlib
        >>> with tempfile.TemporaryDirectory() as d:
        ...     s = ActionsCacheBaselineStore(pathlib.Path(d))
        ...     _ = s.save("main", [0.7, 0.8, 0.9])
        ...     s.load("main")
        [0.7, 0.8, 0.9]
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not key or "/" in key or ".." in key:
            raise ConfigError(f"invalid baseline key: {key!r}")
        return self.root / f"{key}.json"

    def save(self, key: str, scores: list[float]) -> Path:
        """Persist ``scores`` under ``key``. Returns the on-disk path."""
        path = self._path(key)
        payload = {"key": key, "scores": [float(s) for s in scores]}
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        return path

    def load(self, key: str) -> list[float]:
        """Load scores previously stored under ``key``.

        Raises:
            ConfigError: If the key is missing or the file is malformed.
        """
        path = self._path(key)
        if not path.exists():
            raise ConfigError(f"baseline {key!r} not found at {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"baseline {key!r} unreadable: {exc}") from exc
        scores = data.get("scores") if isinstance(data, dict) else None
        if not isinstance(scores, list):
            raise ConfigError(f"baseline {key!r} missing 'scores' list")
        return [float(s) for s in scores]

    def has(self, key: str) -> bool:
        """Return whether a baseline for ``key`` exists."""
        return self._path(key).exists()


def open_baseline_store(
    mode: BaselineMode,
    *,
    root: str | Path | None = None,
) -> ActionsCacheBaselineStore:
    """Open a baseline store for ``mode``.

    Args:
        mode: One of ``"actions_cache"`` (implemented), ``"git_branch"``
            (planned v0.3), ``"s3"`` (planned v0.4).
        root: Local directory for the ``actions_cache`` mode.

    Returns:
        A configured store instance.

    Raises:
        NotImplementedError: For modes whose implementation is deferred.
        ConfigError: If ``mode`` is unknown or required args missing.

    Example:
        >>> open_baseline_store.__name__
        'open_baseline_store'
    """
    if mode == "actions_cache":
        if root is None:
            raise ConfigError("actions_cache mode requires root=<dir>")
        return ActionsCacheBaselineStore(root)
    if mode == "git_branch":
        raise NotImplementedError("git_branch baseline store is planned for v0.3")
    if mode == "s3":
        raise NotImplementedError("s3 baseline store is planned for v0.4")
    raise ConfigError(f"unknown baseline mode: {mode!r}")


__all__ = [
    "ActionsCacheBaselineStore",
    "BaselineMode",
    "open_baseline_store",
]
