# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-02

### Added

- One-command installer for Antigravity 2.0 and Antigravity IDE on Fedora.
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

[0.1.0]: https://github.com/snaplyze/antigravity-fedora/releases/tag/v0.1.0
