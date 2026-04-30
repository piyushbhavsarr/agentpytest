"""Baseline storage backends."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentpytest.baselines import ActionsCacheBaselineStore, open_baseline_store
from agentpytest.errors import ConfigError


def test_actions_cache_save_load(tmp_path: Path) -> None:
    store = ActionsCacheBaselineStore(tmp_path)
    store.save("main", [0.1, 0.2, 0.3])
    assert store.has("main")
    assert store.load("main") == [0.1, 0.2, 0.3]


def test_actions_cache_missing_key(tmp_path: Path) -> None:
    store = ActionsCacheBaselineStore(tmp_path)
    with pytest.raises(ConfigError):
        store.load("nope")


def test_actions_cache_invalid_key(tmp_path: Path) -> None:
    store = ActionsCacheBaselineStore(tmp_path)
    with pytest.raises(ConfigError):
        store.save("../escape", [0.0])
    with pytest.raises(ConfigError):
        store.load("a/b")


def test_actions_cache_malformed(tmp_path: Path) -> None:
    store = ActionsCacheBaselineStore(tmp_path)
    (tmp_path / "main.json").write_text("not json", encoding="utf-8")
    with pytest.raises(ConfigError):
        store.load("main")


def test_actions_cache_missing_scores_field(tmp_path: Path) -> None:
    store = ActionsCacheBaselineStore(tmp_path)
    (tmp_path / "main.json").write_text('{"key": "main"}', encoding="utf-8")
    with pytest.raises(ConfigError):
        store.load("main")


def test_open_baseline_store_actions_cache(tmp_path: Path) -> None:
    store = open_baseline_store("actions_cache", root=tmp_path)
    assert isinstance(store, ActionsCacheBaselineStore)


def test_open_baseline_store_requires_root() -> None:
    with pytest.raises(ConfigError):
        open_baseline_store("actions_cache")


def test_open_baseline_store_git_branch_stub() -> None:
    with pytest.raises(NotImplementedError, match=r"v0\.3"):
        open_baseline_store("git_branch")


def test_open_baseline_store_s3_stub() -> None:
    with pytest.raises(NotImplementedError, match=r"v0\.4"):
        open_baseline_store("s3")


def test_open_baseline_store_unknown() -> None:
    with pytest.raises(ConfigError):
        open_baseline_store("bogus")  # type: ignore[arg-type]
