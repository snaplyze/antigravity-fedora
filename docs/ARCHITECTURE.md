# Architecture

## Goals

Antigravity Fedora is designed around four constraints:

- **No root for normal use.** Apps, launchers, icons, and state live in the user's home.
- **Fedora Atomic friendly.** Nothing is layered with `rpm-ostree`.
- **Safe updates.** Downloads are staged, verified where possible, and activated
  with atomic symlink swaps.
- **Small dependency surface.** The CLI uses only the Python standard library
  (including streaming archive extraction via `tarfile`); the shell shims use
  `bash`, `curl`, `sha256sum`, `stat`, and `python3` (to invoke the CLI).

## Repository layout

The tracked repository is intentionally small (`git ls-files`):

| Path | Purpose |
| --- | --- |
| `antigravity-update` | Single-file Python 3.10+ CLI (`install`, `update`, `check`, `status`, `self-update`, `timer`, `config`, `uninstall`, `background-check`, `notify-wait`, `launch-update`). |
| `install.sh`, `uninstall.sh` | Bootstrap shell shims. |
| `.github/scripts/auto-release.py` | Upstream version resolution and release planning/staging. |
| `.github/scripts/build-site.py` | Stdlib-only generator for the static GitHub Pages portal (`site/` → `_site/`). |
| `.github/scripts/upstream-smoke-test.py` | Scheduled upstream release/archive smoke checks. |
| `.github/workflows/` | `ci.yml`, `codeql.yml`, `pages.yml`, `release.yml`, `upstream-smoke-test.yml`. |
| `.github/ISSUE_TEMPLATE/`, `.github/PULL_REQUEST_TEMPLATE.md` | Issue and pull-request templates. |
| `site/` | Static GitHub Pages portal (`index.html.in`, `styles.css`, `app.js`, `assets/favicon.svg`). |
| `tests/` | Offline unittest suite: `__init__.py`, `support.py`, and five test modules (`test_core_updater.py`, `test_day2_ux.py`, `test_shims_and_transition.py`, `test_uninstall_and_migrations.py`, `test_workflows_and_smoke_test.py`). |
| `docs/` | `ARCHITECTURE.md`, `RELEASING.md`, and official-logo README hero banners under `docs/assets/`. |
| Root docs | `README.md`, `README.ru.md`, `AGENTS.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `LICENSE`. |
| Build/config | `Makefile`, `pyproject.toml`, `requirements-{dev,test,lint}.txt`, `.editorconfig`, `.gitattributes`, `.gitignore`. |
| GitHub config | `.github/CODEOWNERS`, `.github/dependabot.yml`. |

## Task tracking

[GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues) is the
single registry for tasks, audits, ideas, hypotheses, and plans. Repository
documentation is evergreen: architecture, release process, and
user/contributor/security docs. Local plan, audit, TODO, roadmap, matrix, or
progress-journal files are not added to the repository; completed work stays in
Git history and linked issues/closed milestones.

## Components

### Bootstrap shims

`install.sh` and `uninstall.sh` are small bootstrapping wrappers.

- `install.sh` is published as a GitHub Release asset (and covered by
  `SHA256SUMS`), so the canonical remote one-liner fetches it from GitHub
  Releases rather than a mutable branch. When invoked from a trusted local clone
  (a user-owned, non-symlink, non-world-writable directory containing a
  user-owned non-symlink `antigravity-update`), `install.sh` uses the sibling
  `antigravity-update`; otherwise it resolves the latest release tag, downloads
  `antigravity-update` and `SHA256SUMS` over HTTPS, verifies the checksum,
  installs the CLI in `~/.local/bin`, and runs `antigravity-update install`.
  `--dry-run` never persists the downloaded CLI.
- `uninstall.sh` prefers the installed CLI in `~/.local/bin`, then a trusted
  sibling CLI from a clone (verified with the same ownership and permission
  checks), then an `antigravity-update` found on `PATH`. If none exists, it
  downloads and verifies the CLI in a temporary directory and runs
  `antigravity-update uninstall` without persisting it.
- Both wrappers remove temporary downloads on exit and surface checksum
  failures before executing the downloaded CLI.

### `antigravity-update`

`antigravity-update` is a single-file Python CLI. It handles variant resolution,
downloads, extraction, desktop integration, systemd units, notifications,
updates, migration, and uninstall.

The two variants are:

- `app`: Antigravity, launcher `antigravity`.
- `ide`: Antigravity IDE, launcher `antigravity-ide`.

`agent` is accepted as an alias for `app`.

## Install layout

| Path | Purpose |
| --- | --- |
| `~/.local/share/antigravity-fedora/app/` | App versions, staging, and the `current` symlink. |
| `~/.local/share/antigravity-fedora/ide/` | IDE versions, staging, and the `current` symlink. |
| `~/.local/bin/antigravity` | App launcher symlink. |
| `~/.local/bin/antigravity-ide` | IDE launcher symlink. |
| `~/.local/bin/antigravity-update` | The updater CLI. |
| `~/.local/share/applications/` | Desktop entries. |
| `~/.local/share/icons/hicolor/512x512/apps/` | App icons. |
| `~/.config/antigravity-update/config.json` | Auto-update and timer preferences. |
| `~/.config/systemd/user/antigravity-update.service` | Background check service. |
| `~/.config/systemd/user/antigravity-update.timer` | Background check timer. |
| `~/.local/state/antigravity-update/` | Lock file and notification state. |

## Install and update flow

1. Resolve the upstream release metadata for the selected architecture.
2. Download the archive into a per-run staging directory.
3. Verify the checksum when upstream exposes one; otherwise enforce the
   advertised content length.
4. Extract into staging and validate the expected executable (`antigravity-app`
   or legacy `antigravity` for the app; `antigravity-ide` for the IDE).
5. Install the version into `versions/<version>`.
6. Atomically swap the `current` symlink and the user launcher symlinks.
7. Rebuild desktop entries and migrate icons when needed.
8. Prune old versions only after a successful activation, and always remove
   the per-run staging directory on exit.

A failed download or extraction leaves the existing `current` installation
untouched. An update lock in the state directory prevents concurrent runs.

## Desktop integration

Desktop entries are generated locally. They point at the user-local launcher,
use the upstream window class, and enable Wayland flags when appropriate. A
right-click action exposes **Check for Updates**. If Antigravity 1.x is present,
its launcher is preserved with a `-legacy` suffix so both versions can coexist.

## Background updates

The systemd user timer runs the internal `antigravity-update background-check`
subcommand on a schedule (checking network reachability via `nm-online` and
deduplicating alerts via `state.json`). When a new release is available, the CLI
sends a clickable desktop notification and can offer to launch the updater in a
terminal. Automatic installation is opt-in via
`antigravity-update config --auto-update on`.

## Security model

- Normal installs and updates never require root.
- Release assets are verified against `SHA256SUMS`.
- Upstream checksums are used when provided.
- Archives are streamed and validated with Python's `tarfile` inside a dedicated
  staging directory (enforcing relative containment, symlink/hardlink checks,
  safe permissions, and member/size limits), and activation is a separate atomic
  step.
- State and configuration files are written with restricted permissions where
  they contain user-specific data.
- Legacy system cleanup is the only path that may invoke `sudo`, and it always
  shows the exact commands first.
- CI, CodeQL, release, and smoke-test workflows use top-level `permissions: {}`
  with minimal job-level permissions, 40-hex commit SHA pins on every action,
  `persist-credentials: false` on checkouts, and hash-pinned Python dev/CI
  dependencies (`pip install --require-hashes`).

## Release flow

The automatic release workflow is described in [RELEASING.md](RELEASING.md). In
short:

1. The workflow runs on a four-hour schedule, `workflow_dispatch`, and pushes
   to `main` touching runtime release inputs. It resolves the current upstream
   Antigravity and Antigravity IDE versions and chooses a tag `v<Antigravity>`
   or a numeric revision `v<Antigravity>.<N>` when the updater payload or IDE
   version changed while Antigravity stayed the same.
2. A read-only `verify` matrix across Python `3.10`–`3.14` installs hash-pinned
   dependencies (`--require-hashes`), runs `make check`, stages
   `antigravity-update` with `VERSION` stamped to the planned tag, copies
   `install.sh`, and verifies `SHA256SUMS`.
3. The serialized `publish` job (`contents: write`) generates release notes with
   upstream versions and the payload fingerprint, creates a draft GitHub Release,
   verifies all three assets, and atomically promotes it to `Latest` with
   `gh release edit --draft=false --latest`.
4. Remote bootstrapping downloads `install.sh`, `antigravity-update`, and
   `SHA256SUMS` from GitHub Releases (or `ANTIGRAVITY_RELEASE_BASE_URL`), never
   a mutable branch copy.

## Testing

The test suite is offline. It mocks HTTP responses, uses temporary homes, and
exercises the CLI, shell shims, desktop integration, systemd unit rendering, and
workflow definitions. Run `make test` for the suite and `make lint` for static
checks.
