# Contributing

Thanks for taking the time to improve Antigravity Fedora. This project is a small, user-local installer and updater, so changes should stay focused, testable, and easy to review.

## Code of Conduct

By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md). Be respectful and constructive.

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
python3 -m pip install -r requirements-dev.txt
```

## Checks

Run the full local gate before opening a pull request:

```bash
make check
```

The individual commands are:

```bash
python3 -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py .github/scripts/auto-release.py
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

1. Fork the repository and create a topic branch from `main`.
2. Add or update tests for behavior changes.
3. Keep the diff focused; avoid unrelated formatting churn.
4. Update the README or docs when user-facing behavior changes.
5. Make sure `make check` passes.
6. Fill in the pull request template and link the related issue.

Small fixes can go straight to a pull request. For larger changes, open an issue first so the approach can be agreed on.

## Releases

Releases are published automatically by `.github/workflows/release.yml` from upstream Antigravity versions. See [docs/RELEASING.md](docs/RELEASING.md) for the release workflow and revision rules.
