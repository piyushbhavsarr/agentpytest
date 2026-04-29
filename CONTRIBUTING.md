# Contributing to agentpytest

Thank you for considering a contribution. This file is short on purpose — read it once, you're good.

## The one rule

**No PR that adds a server, dashboard, hosted feature, telemetry, or signup flow** will be merged. `agentpytest` is a library you vendor into your repo. That's the whole product. PRs that drift toward "platform" are closed without review.

Everything else is fair game.

## What we love

- Bug reports with a minimal reproducer
- New scorers (with a tuned rubric and at least one test)
- New domain harness adapters (as separate `agentpytest-harness-*` packages)
- Performance improvements with before/after benchmarks
- Documentation fixes — typos, clarifications, missing examples
- New cookbook entries for domains we don't cover yet

## What needs an issue first

- New public API surface
- New required dependency
- Behavior changes to existing scorers
- Anything that touches the cassette format

Open a GitHub issue with `[proposal]` in the title; we'll respond within a few days.

## Development setup

```bash
git clone https://github.com/agentpytest/agentpytest
cd agentpytest
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

CI runs on Python 3.10–3.13. Your PR must pass on all four.

## Code style

- `ruff format` and `ruff check` are run in CI. Configure your editor to do the same.
- `mypy --strict` on `src/agentpytest/`.
- One thing per PR. No drive-by refactors.

## Tests

- Every new scorer needs at least one test of "happy path returns 1.0" and one of "broken trajectory returns < 0.5".
- New CLI flags need a CLI test.
- Cassette-format changes need a migration test from the previous version.

## Commit messages

Conventional commits, but loose:

```
feat(scorers): add tool_arg_drift scorer
fix(cassette): handle empty span list
docs: clarify Judge.ensemble aggregation modes
```

## Releasing (maintainers only)

```bash
hatch version <bump>      # patch / minor / major / alpha
git tag v$(hatch version)
git push --tags
```

GitHub Actions takes it from there.

## Code of conduct

Be a good citizen. Disagree civilly. Assume good faith in others. The maintainers reserve the right to ask anyone to leave who can't.

## License

MIT. By submitting a PR you agree that your contribution is MIT-licensed. No CLA. No copyright assignment.
