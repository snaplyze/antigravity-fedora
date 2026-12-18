# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/).

## [0.2.3] - 2026-12-18

### Fixed

- Support upstream Antigravity 2.42.0+ Linux archives that renamed the app
  executable from `antigravity` to `antigravity-app`: the updater and scheduled
  upstream smoke test now locate the bundle binary from ordered candidates
  (`antigravity-app`, then legacy `antigravity` for older or custom archives),
  keep the `~/.local/bin/antigravity` launcher symlink and desktop entry, and
  repoint it at the actual executable name on install and upgrade.

## [0.2.2] - 2026-12-03

### Changed

- Replace the hardcoded `GenericName=Text Editor`, `Categories`, and `Keywords`
  fields in generated `.desktop` entries with per-variant metadata:
  - **Antigravity (`app`):** `GenericName=Agentic AI Workspace`,
    `Comment=Agentic desktop application for AI-assisted development`,
    `Categories=Development;IDE;`, and
    `Keywords=antigravity;ai;agent;workspace;development;`.
  - **Antigravity IDE (`ide`):** `GenericName=AI Code Editor`,
    `Comment=Agentic code editor and integrated development environment`,
    `Categories=Development;IDE;`, and
    `Keywords=antigravity;ide;editor;vscode;ai;development;`.

## [0.2.1] - 2026-12-03

### Changed

- Rename the application display name to **Antigravity** (dropping the `2.0`
  suffix) across the generated `.desktop` entry (`Name=Antigravity`), CLI
  output, interactive prompts, help text, desktop notifications, `install.sh` /
  `uninstall.sh`, and documentation.

## [0.2.0] - 2026-12-02

### Added

- Publish `install.sh` alongside `antigravity-update` and `SHA256SUMS` in
  GitHub Releases, with draft-first verification and atomic promotion in
  `.github/workflows/release.yml`.
- Detect active or D-Bus-activatable desktop notification daemons via
  `busctl` before dispatching update notifications (`notify-send -A`),
  avoiding hanging action-wait processes and premature `last_notified` state
  writes in headless or minimal sessions.

### Changed

- Replace external `tar` subprocess extraction with safe streaming Python
  stdlib `tarfile` extraction (removing the external `tar` runtime dependency).
- Parallelize variant metadata checks in `check` and `background-check`,
  consolidate idempotent `systemctl --user` checks, batch desktop/icon cache
  refreshes and legacy RPM queries across multi-variant runs, and optimize
  `/proc` process scans and streaming archive downloads.
- Canonicalize the one-line installation command in `README.md` to download
  `install.sh` from `releases/latest/download/install.sh`.
- Pin all GitHub Actions workflows by full commit SHA and install CI/release
  Python tools with `--require-hashes` from split `requirements-test.txt` and
  `requirements-lint.txt`.

### Fixed

- Harden `FileLock`, staged installation rollback, pre-swap running-process
  guards, and `SIGINT`/`SIGTERM` cleanup so failed, deferred, or interrupted
  installs and updates leave the active variant and launchers intact.
- Fix numeric `execution_id` tie-breaking for equal Antigravity versions
  and strict semantic version tag validation.
- Harden uninstall teardown across Fedora Workstation and Fedora Atomic:
  `--self`/`--purge` now also removes `~/.config/antigravity-update` without
  touching app profiles (`~/.config/Antigravity/`) and refuses CLI removal
  while another variant remains installed; removing the last variant cleans up
  updater state and stops `antigravity-notify.service`; legacy `/opt` and RPM
  cleanup paths are hardened.
- Enforce HTTPS-only atomic `curl` downloads, safe `mktemp` handling, and CLI
  flag parity in `install.sh` and `uninstall.sh`.

### Security

- Enforce strict tar archive containment during streaming extraction: block
  path traversal, symlink/hardlink/special-file escapes, setuid/setgid bits,
  sparse entries, and oversized PAX/GNU extended headers, and enforce zip-bomb
  payload and metadata limits.
- Enforce bounded parsing and path-containment validation when reading Electron
  ASAR headers and extracting application icons.
- Require local sibling `antigravity-update` binaries used by `install.sh` and
  `uninstall.sh` to reside in a user-owned, non-symlink, non-world-writable
  directory and file, falling back to verified HTTPS downloads with `SHA256SUMS`.
- Enforce strict response-size bounds on GitHub API, checksum, and upstream
  metadata requests, plus HTTPS-only redirect pinning in the upstream smoke
  test.

## [0.1.0] - 2026-12-02

### Added

- One-command installer for Antigravity and Antigravity IDE on Fedora.
- User-local installation under `~/.local/share/antigravity-fedora`.
- `antigravity-update` CLI with `check`, `status`, `update`, `self-update`,
  `install`, `uninstall`, `timer`, and `config` commands.
- Staged extraction and atomic symlink updates.
- SHA-256 verification for release assets and upstream checksums where
  available.
- Systemd user timer with clickable desktop notifications for available updates.
- Fedora Atomic support without `rpm-ostree` layering.
- Migration from legacy `/opt` installs, legacy RPM packages, and Antigravity
  1.x coexistence.
- Offline test suite, CI, CodeQL analysis, and contributor documentation.

[0.2.3]: https://github.com/snaplyze/antigravity-fedora/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/snaplyze/antigravity-fedora/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/snaplyze/antigravity-fedora/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/snaplyze/antigravity-fedora/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/snaplyze/antigravity-fedora/releases/tag/v0.1.0
