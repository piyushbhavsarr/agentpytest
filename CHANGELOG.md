# Changelog

All notable changes to `agentpytest` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0a0] — 2026-04-29

Fourth alpha. Implements the v0.4.0 row of the spec roadmap (spec §8):
domain harnesses for the four reference domains, each shipping as a
separate package under `harnesses/`.

### Added

- **Domain harnesses (separate packages)** — each implements the
  `Harness` Protocol from `agentpytest.harnesses.base` and exposes a
  convenience `evaluate_on_*` function. All four use the judge-based
  semantic-equivalence pattern established by the v0.2 repo harness:
  the agent's output is scored against recorded ground truth via the
  configured `Judge`, not byte equality. Each declares
  `agentpytest>=0.3.0a0` and lazy-imports its domain SDK behind a
  `[live]` extra so importing one harness doesn't require installing
  any of the others.
  - `agentpytest-harness-pagerduty` (SRE) — `PagerDutyHarness` /
    `evaluate_on_pagerduty(...)`. Ground truth: past resolved incidents
    (alert payload → recorded resolution actions / post-mortem). Lazy
    `pdpyras` import.
  - `agentpytest-harness-salesforce` (sales) — `SalesforceHarness` /
    `evaluate_on_salesforce(...)`. Ground truth: past closed-won
    opportunities (lead context → recorded touch sequence). Lazy
    `simple-salesforce` import.
  - `agentpytest-harness-netsuite` (finance) — `NetSuiteHarness` /
    `evaluate_on_netsuite(...)`. Ground truth: audited transactions
    (source context → recorded journal entry). Lazy `netsuitesdk`
    import; the base install ships `httpx` for direct SuiteQL/REST.
  - `agentpytest-harness-fhir` (healthcare) — `FHIRHarness` /
    `evaluate_on_fhir(...)`. Ground truth: past completed encounters
    (patient context → recorded outcome). Per spec §9 risks, the FHIR
    harness leads with **no-egress defaults**: `no_egress=True` refuses
    any non-localhost FHIR endpoint unless explicitly disabled. Lazy
    `fhirclient` import.
- `py.typed` marker shipped on the `agentpytest` core package so
  downstream harness packages get strict typing across the public
  surface.
- New `ci-harnesses.yml` workflow — matrix over the four packages ×
  py 3.10 – 3.13. Runs `ruff format --check`, `ruff check`,
  `mypy --strict`, and `pytest` with `coverage --fail-under=85` for
  each package.

### Changed

- Bumped core version to `0.4.0a0`. No functional change in core; the
  bump aligns the roadmap row with the release tag and signals that
  the `Harness` Protocol surface is now consumed by external packages,
  so future changes to it are breaking changes for those packages.

## [0.3.0a0] — 2026-04-29

Third alpha. Implements the v0.3.0 row of the spec roadmap (spec §8):
TRAIL failure-mode detectors and local-judge defaults.

### Added

- `trail` module (spec §5.6) — port of the TRAIL taxonomy as 20 detectors,
  all driven by the `Judge` abstraction. Each detector ships a tuned rubric,
  a structured-output schema (flag + reasoning + evidence + span_ids), runs
  against a windowed span subset (not always the full trajectory), and emits
  `Failure(kind, span_ids, evidence, severity, judge_reasoning)`.
  - Reasoning failures: `hallucination`, `misinterpretation`,
    `wrong_problem_identification`, `goal_deviation`, `poor_retrieval`,
    `format_error`, `instruction_noncompliance`, `redundant_reasoning`.
  - Execution failures: `bad_tool_definition`, `env_setup_failure`,
    `http_loop`, `resource_exhaustion`, `timeout_loop`,
    `tool_arg_hallucination`, `unnecessary_escalation`.
  - Planning failures: `context_handling`, `orchestration_error`,
    `tool_call_repetition`, `dropped_subtask`, `premature_termination`.
  - `trail.detect_<name>(trajectory, *, judge=None, tier="local") -> list[Failure]`
    for each detector.
  - `trail.detect_all(trajectory, *, judge=None, tier="local", categories=None)`
    issues a single batched judge call covering every detector, falling back
    to per-detector judging if the batched response cannot be parsed. Verdicts
    are cached on the trajectory under content-addressed keys, so re-runs are
    free.
  - `trail.DETECTORS` registry (name -> callable) for plugin discovery.
  - Two judging tiers: `tier="local"` (cheap, always-on default) vs
    `tier="frontier"` (CI gates). The tier picks a default model when no
    `judge=` is supplied; users override per call.
- `scorers.trail_check(trajectory, *, judge, tier, severity_floor)` —
  pytest-friendly wrapper returning a `Score` whose value is `1.0` iff no
  failure at-or-above `severity_floor` (default `"high"`) was detected.
- CLI: `agentpytest trail run --cassette X [--tier local|frontier]
  [--judge model] [--fail-on high]` — runs all detectors, prints a
  severity-grouped table, exits non-zero on blocking failures.

### Changed

- `Failure.severity` now accepts `"critical"` in addition to `"low"`,
  `"medium"`, `"high"` (spec §10 engineering bar).
- Public `agentpytest` namespace exports the `trail` submodule.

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
