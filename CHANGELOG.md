# Changelog

All notable changes to `agentpytest` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0a0] — 2026-04-29

Second alpha. Implements the v0.2.0 row of the spec roadmap (spec §8):
the repo harness, GitHub Actions CI integration, and baseline storage.

### Added

- `harnesses` (spec §5.7)
  - `Harness` runtime-checkable Protocol in core.
  - Shared shapes `Task`, `Context`, `PerTaskResult`, `HarnessReport`.
  - `harnesses.repo.RepoHarness` — past merged PRs as ground truth, git
    worktree isolation. Never mutates the user's working tree, never
    pushes, never tags.
  - `harnesses.repo.evaluate_on_repo(repo, prs, agent_fn, judge=...)` —
    end-to-end driver. Captures the agent's diff after running it inside a
    parent-commit worktree, then asks the configured `Judge` whether the
    agent's diff is semantically equivalent to the merged PR's diff.
  - `PRRecord` and `AgentInvocation` data shapes.
- `init` (spec §5.10)
  - `init.github.run_github_init(plan)` — writes
    `.github/workflows/agentpytest.yml` and a starter `tests/conftest.py`.
    Detects existing files and refuses to overwrite without `--force`.
    Returns copy-pasteable `gh secret set` commands.
  - `init.comment.format_pr_comment(...)` — markdown PR comment with the
    regression verdict, effect size + 95% CI, p-value (never bare),
    optional per-scorer table, run link, and a hidden idempotency marker.
  - Workflow template under `agentpytest/templates/agentpytest.yml.tmpl`,
    pinned action versions (no `@main`), minimum permissions
    (`contents: read`, `pull-requests: write`, `actions: write`), uses
    `actions/cache@v4` for the baseline, runs on PR + main push, uploads a
    run artifact for reproducibility.
- `baselines`
  - `ActionsCacheBaselineStore` — file-backed store mirroring the GitHub
    Actions cache layout. Default mode per spec §5.10.
  - `open_baseline_store(mode, ...)` factory. `git_branch` and `s3` modes
    raise typed `NotImplementedError` (planned for v0.3 and v0.4).
- CLI
  - `agentpytest init github [--repo-root --default-branch
    --python-version --secret --force --non-interactive]`.
  - `agentpytest harness repo --repo --pr-list --agent --judge --out`.
  - `agentpytest regress --comment-out PATH --run-url URL` writes the PR
    comment alongside the existing tabular output.

### Changed

- Bumped version to `0.2.0a0`. Classifier remains `3 - Alpha`.
- New optional extra: `agentpytest[harness]` pulls in `gitpython>=3.1`
  (the in-tree harness uses subprocess `git`; the extra is reserved for
  third-party harness packages that want a higher-level API).

### Stubbed / out of scope (planned for later releases)

- `baselines.open_baseline_store("git_branch")` — raises
  `NotImplementedError("planned for v0.3")`.
- `baselines.open_baseline_store("s3")` — raises
  `NotImplementedError("planned for v0.4")`.
- `evaluate_on_repo(..., isolation="container")` — raises
  `NotImplementedError("planned for v0.4")`.
- `init {gitlab, circleci, bitbucket, jenkins}` — not yet implemented;
  planned for v0.3+ once the `init github` UX is validated.

## [0.1.0a0] — 2026-04-29

First functional alpha. Implements the v0.1.0-alpha row of the spec roadmap
(spec §8): `core`, `record`, `scorers`, `stats`, `replay`, `export`, plus the
`run | regress | replay | probe` CLI.

### Added

- `core`
  - `AgentClient`, `AsyncAgentClient`, `LocalAgentClient` base classes with
    retries, timeouts, transport injection, and session-id generation.
  - `@trajectory_test(cassette=..., epochs=N, tolerance=...)` decorator.
  - Pytest plugin: `--update-trajectories` and `--live` cmdline options;
    `frozen_clock` and `seeded_rng` fixtures; `live`, `flaky_trajectory`,
    `cost_budget` markers.
- `record`
  - Cassette schema v1 (`{schema, meta, tools_lock, spans, final_state, cost,
    judge_verdicts}`) with `read_cassette`/`write_cassette`.
  - `tools_lock_hash` (sha256 over canonicalized manifest).
  - Coarse `diff_trajectories` for pytest-plugin diffs.
- `judge`
  - `Judge` over LiteLLM with structured-JSON output, retries, fallback, and
    in-cassette verdict caching keyed on
    `sha256(model + rubric + trajectory_excerpt)`.
  - `Judge.ensemble([...], aggregation=median|majority|mean|worst)` with
    `judge_variance` exposed in `Verdict.raw`.
- `scorers`
  - `right_tool` (judge-driven; or strict via `expected=[...]`).
  - `right_args` (judge-driven).
  - `redundant_call` (heuristic on `(name, args)` signature).
  - `dependency_order` (heuristic over an `expected_dag`).
  - `goal_completion` (judge-driven).
  - `llm_judge` generic rubric runner (`.with_rubric(...)`).
  - `composite([...], weights=[...])` weighted-mean composer.
- `stats`
  - `regression_test(method="paired_permutation"|"bootstrap")` with paired
    Cohen's d, bootstrap CI, and `is_regression` boolean.
- `replay`
  - `fork_from(cassette, at_span=..., mutate=..., agent_fn=...)` returning
    `(new_trajectory, diff)`.
- `export`
  - `to_otlp(trajectory)` helper that emits an OTLP/JSON resource-spans dict
    consumable by Phoenix/Langfuse/Weave.
- `errors`
  - Typed errors: `AgentPytestError`, `ConfigError`, `JudgeError`,
    `CassetteError`, `RegressionError`, `ReplayError`, `ScorerError`.
- CLI (`agentpytest`)
  - `run` — forwards args to pytest.
  - `regress --baseline X --candidate Y` — always shows effect size + CI;
    refuses to print bare p-values; non-zero exit on regression.
  - `replay --cassette X --at-span Y` — minimal happy-path fork+emit.
  - `probe module:Class` — imports an `AgentClient` subclass and reports
    scorer feasibility.

### Changed

- Bumped `Development Status` classifier from `1 - Planning` to `3 - Alpha`.
- Added real runtime deps: `pytest`, `litellm`, `pydantic>=2`, `httpx`,
  `numpy`, `opentelemetry-sdk`, `rich`, `typer`.
- Registered pytest plugin via `pytest11` entry point and CLI via
  `[project.scripts]`.

### Stubbed / out of scope (planned for later releases)

- `trail.detect_*` failure-mode detectors — planned for v0.3.0.
- `harnesses.{repo, pagerduty, salesforce, netsuite, fhir}` — planned for
  v0.2.0 (repo harness) and v0.4.0 (the rest).
- `scaffold {capture, proxy, import, analyze, generate, refine}` — planned
  for v0.5.0.
- `init {github, gitlab, ...}` wizards — planned for v0.2.0 alongside the
  repo harness.
- `agent-vcr` wire-level integration — record/replay in v0.1.0a0 operates at
  the trajectory layer only; HTTP-level cassetting will land later.

## [0.0.0] — 2026-04-29

Initial placeholder release. Reserves the project name on PyPI and
publishes the architectural spec and roadmap. No functional code.

[Unreleased]: https://github.com/piyushbhavsarr/agentpytest/compare/v0.2.0a0...HEAD
[0.2.0a0]: https://github.com/piyushbhavsarr/agentpytest/compare/v0.1.0a0...v0.2.0a0
[0.1.0a0]: https://github.com/piyushbhavsarr/agentpytest/compare/v0.0.0...v0.1.0a0
[0.0.0]: https://github.com/piyushbhavsarr/agentpytest/releases/tag/v0.0.0
