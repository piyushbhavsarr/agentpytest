# Changelog

All notable changes to `agentpytest` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/piyushbhavsarr/agentpytest/compare/v0.1.0a0...HEAD
[0.1.0a0]: https://github.com/piyushbhavsarr/agentpytest/compare/v0.0.0...v0.1.0a0
[0.0.0]: https://github.com/piyushbhavsarr/agentpytest/releases/tag/v0.0.0
