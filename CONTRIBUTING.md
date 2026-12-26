# Contributing

Thanks for taking the time to improve Antigravity Fedora. This project is a small, user-local installer and updater, so changes should stay focused, testable, and easy to review.

## Code of Conduct

By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md). Be respectful and constructive.

## Issue tracking and documentation

[GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues) is the single registry for tasks, audits, ideas, hypotheses, priorities, and progress. Do not add local plans, audits, TODO lists, roadmaps, coverage matrices, or progress journals to the repository; keep repository docs evergreen (`README.md`, `README.ru.md`, `AGENTS.md`, `CONTRIBUTING.md`, `docs/ARCHITECTURE.md`, `docs/RELEASING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `LICENSE`).

- Use GitHub issue types (`Task`, `Bug`, `Feature`) and existing labels: standard GitHub labels (`bug`, `enhancement`, `documentation`, `question`, `duplicate`, `invalid`, `wontfix`, `good first issue`, `help wanted`, `accessibility`) and project labels (`dependencies`, `python`, `github-actions`; `upstream-breakage` is managed by the smoke-test workflow).
- Record priority as `Priority: P1/P2/P3` in the issue body, and mark `idea`, `hypothesis`, or `BLOCKED: <condition>` in the body or a comment when no dedicated label is configured. Express dependencies with `blocked-by`/`blocking` or a dependency line in the issue body.
- Milestones describe stage outcomes; due dates are set only by the owner. Closing a milestone or changing labels does not trigger a release: `.github/workflows/release.yml` runs on schedule, `workflow_dispatch`, and pushes to `main` touching release inputs (see [docs/RELEASING.md](docs/RELEASING.md)). A scheduled upstream smoke-test failure creates or updates an issue labeled `upstream-breakage`, and the next successful scheduled run closes it.
- Link pull requests to a tracker issue and use `Closes #N` only when acceptance criteria are fully met.

## Requirements

- Python 3.10 or newer.
- `make`, `bash`, `shellcheck`, and the tools listed in the README.
- `ruff` and `PyYAML` from `requirements-dev.txt` (required for `make check`).

## Development setup

```bash
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --require-hashes -r requirements-dev.txt
```

## Checks

Run the full local gate before opening a pull request:

```bash
make check
```

The individual commands are:

```bash
python3 -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py .github/scripts/auto-release.py .github/scripts/build-site.py
ruff check .
shellcheck -S info install.sh uninstall.sh
bash -n install.sh uninstall.sh
python3 -m unittest discover -s tests -v
```

The test suite is intentionally offline. Network behavior is mocked; no real downloads or installs are performed.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/):

- `feat:` new user-facing behavior
- `fix:` bug fix
- `docs:` documentation only
- `test:` tests only
- `ci:` workflow or automation changes
- `refactor:` behavior-preserving restructuring
- `chore:` maintenance

Keep the subject imperative and under ~72 characters.

## Pull requests

1. Open or reuse a GitHub issue for the task; all plans and audits live in the tracker, not in repository files.
2. Fork the repository and create a topic branch from `main`.
3. Add or update tests for behavior changes.
4. Keep the diff focused; avoid unrelated formatting churn.
5. Update the README or evergreen docs when user-facing behavior, structure, or process changes; do not add local plan or audit files.
6. Make sure `make check` passes.
7. Fill in the pull request template and link the related issue.

Small fixes can go straight to a pull request once tracked by an issue. For larger changes, discuss the approach in an issue first.

## Releases

Releases are published automatically by `.github/workflows/release.yml` from upstream Antigravity versions. See [docs/RELEASING.md](docs/RELEASING.md) for the release workflow and revision rules.
