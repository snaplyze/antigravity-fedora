<div align="center">

**English** · [Русский](README.ru.md)

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-en-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-en-light.png">
  <img src="docs/assets/hero-en-light.png" alt="Antigravity for Fedora — Zero-sudo installer and atomic updater for Antigravity and Antigravity IDE" width="100%">
</picture>

<h1 align="center">Antigravity for Fedora</h1>

<p align="center"><sub>Unofficial user-local installer and atomic updater for <strong>Antigravity</strong> and <strong>Antigravity IDE</strong> on Fedora Workstation &amp; Atomic (<code>x86_64</code> / <code>aarch64</code>)</sub></p>

[![Latest release](https://img.shields.io/github/v/release/snaplyze/antigravity-fedora?style=for-the-badge&label=Release&color=3c6eb4)](https://github.com/snaplyze/antigravity-fedora/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/snaplyze/antigravity-fedora/ci.yml?branch=main&style=for-the-badge&label=CI)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/snaplyze/antigravity-fedora/codeql.yml?branch=main&style=for-the-badge&label=CodeQL)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml)
[![Fedora Workstation & Atomic](https://img.shields.io/badge/Fedora-Workstation%20%26%20Atomic-3c6eb4?style=for-the-badge&logo=fedora&logoColor=white)](https://snaplyze.github.io/antigravity-fedora/)
[![Python 3.10+ stdlib](https://img.shields.io/badge/Python-3.10%2B%20stdlib-2ea043?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![MIT License](https://img.shields.io/badge/License-MIT-6e7681?style=for-the-badge)](LICENSE)

<br>

**[Quick Start](#quick-start)** · **[Features](#features)** · **[Variants](#supported-variants)** · **[Security](#security-and-verification)** · **[Updates & Diagnostics](#updates-and-diagnostics)** · **[Development](#development-and-releases)** · **[Portal](https://snaplyze.github.io/antigravity-fedora/)**

</div>

---

## Quick Start

| Step | Action |
| :---: | --- |
| **1** | Run the checksum-verified installer script from GitHub Releases (no `sudo`, no RPM, no reboot). |
| **2** | Choose **Antigravity** (`app`) or **Antigravity IDE** (`ide`) interactively, or pass `--mode app` / `--mode ide`. |
| **3** | Launch from your application menu or run `antigravity` / `antigravity-ide` from `~/.local/bin`. |

```sh
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh)
```

Preview every action without modifying your system, or install a variant directly:

```sh
# Preview with zero filesystem changes
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --dry-run

# Non-interactive install
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode app -y
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode ide -y
```

> [!NOTE]
> This is an independent community project and is not affiliated with or endorsed by Google. The upstream Antigravity binaries it installs are proprietary and subject to Google's terms.

<details>
<summary>Alternative: install from a local clone &amp; installer flags</summary>

```sh
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
./install.sh
```

When run from a user-owned, non-world-writable clone without symlinks, `./install.sh` uses the local sibling `antigravity-update` script; otherwise it downloads and verifies the latest release asset against `SHA256SUMS` over HTTPS.

| Flag | Description |
| --- | --- |
| `--mode app\|ide\|agent` | Choose **Antigravity** (`app`, alias `agent`) or **Antigravity IDE** (`ide`). Prompts interactively when omitted. |
| `--dry-run` | Preview all actions without persisting files or changing symlinks. |
| `-y`, `--yes` | Accept interactive prompts automatically. |
| `--force` | Reinstall even if the installed version is already current. |
| `--defer-if-running` | Skip install or update if the target app is currently running. |
| `--no-timer` | Skip enabling the `systemd` user update timer. |
| `--url URL` | Override the upstream tarball URL. |

Run `./install.sh --help` or `antigravity-update install --help` for the full option list.

</details>

---

## Features

| Area | What it provides |
| --- | --- |
| **Zero-root & Fedora Atomic** | Installs apps, launchers, icons, and state strictly under `~/.local` and `~/.config`. Works identically on Workstation, Silverblue, Kinoite, and spins with zero `sudo`, RPMs, or `rpm-ostree` layering. |
| **Atomic, rollback-safe updates** | Extracts under an exclusive `FileLock` into per-variant staging, validates the executable, and swaps symlinks atomically. Failed, deferred, or interrupted runs (`SIGINT`/`SIGTERM`) roll back automatically. |
| **Hardened supply chain & tarfile** | Enforces HTTPS-only transfers (blocking HTTPS → HTTP downgrades), checks `SHA256SUMS` for releases and SHA-256 or `Content-Length` for upstream archives, and streams tarballs via Python `tarfile` with zero external `tar`. |
| **First-class desktop integration** | Generates per-variant `.desktop` entries with accurate metadata, Wayland support, extracted high-resolution icons, right-click **Check for Updates**, and `-legacy` coexistence for Antigravity 1.x. |
| **Opt-in background checks** | Ships a lightweight `systemd` user timer (10 min after boot, every 6 hours) with `nm-online` checks, D-Bus notification daemon detection, and clickable alerts. Automatic installation is disabled by default (`auto_update: false`). |
| **Zero third-party runtime deps** | `antigravity-update` is a single-file Python 3.10+ stdlib CLI. Shell shims (`install.sh`, `uninstall.sh`) only rely on `bash`, `python3`, `curl`, `sha256sum`, and `stat`. |

---

## Supported Variants

Both desktop variants can be installed independently or side by side on `x86_64` and `aarch64`:

| Variant | CLI Mode | Launcher | Install Directory | Desktop Role |
| --- | --- | --- | --- | --- |
| **Antigravity** | `--mode app` *(alias `agent`)* | `~/.local/bin/antigravity` | `~/.local/share/antigravity-fedora/app/` | Agentic AI Workspace (`Development;IDE;`) |
| **Antigravity IDE** | `--mode ide` | `~/.local/bin/antigravity-ide` | `~/.local/share/antigravity-fedora/ide/` | AI Code Editor (`Development;IDE;`) |

**Requirements:** current Fedora (Workstation, Silverblue, Kinoite, or spin), Python 3.10+ (stdlib only), `bash`, `curl`, `sha256sum`, `stat`, at least `500 MiB` free disk space before archive downloads, `~/.local/bin` on `PATH`, and an optional `systemd` user session for the background timer.

<details>
<summary>Architecture: update pipeline &amp; user-local layout</summary>

```mermaid
flowchart LR
  A["HTTPS Metadata + Disk Check"] --> B["Download + SHA-256 / Size Check"]
  B --> C["Hardened tarfile Staging"]
  C --> D["Stage in versions/release"]
  D --> E["Atomic Symlink Swap"]
  E --> F["Desktop Refresh + Prune"]
  C -.->|"Failure or Signal"| R["Clean Staging + Rollback"]
  E -.->|"Failure or Signal"| R
```

| Path | Purpose |
| --- | --- |
| `~/.local/share/antigravity-fedora/app/` | Antigravity versions, per-run staging, and the `current` symlink. |
| `~/.local/share/antigravity-fedora/ide/` | Antigravity IDE versions, per-run staging, and the `current` symlink. |
| `~/.local/bin/antigravity`, `antigravity-ide` | Launcher symlinks. |
| `~/.local/bin/antigravity-update` | Single-file updater CLI. |
| `~/.local/share/applications/` | Generated `.desktop` entries (plus preserved `-legacy` entries if v1.x exists). |
| `~/.local/share/icons/hicolor/512x512/apps/` | Extracted official application icons. |
| `~/.config/antigravity-update/config.json` | Auto-update and timer preferences. |
| `~/.config/systemd/user/antigravity-update.{service,timer}` | Background update check units. |
| `~/.local/state/antigravity-update/` | Concurrency lock file and notification deduplication state. |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete architecture specification.

</details>

---

## Security and Verification

Every release is published by an immutable, draft-first GitHub Actions pipeline:

- **No root for normal operations:** installs, updates, desktop entries, and background checks run strictly as your user account. `sudo` is offered only for optional cleanup of legacy `/opt` and system-wide files — exact commands are previewed first and never run in non-TTY environments (even with `--yes`).
- **Verified release bootstrapping:** remote installs fetch `install.sh`, `antigravity-update`, and `SHA256SUMS` from immutable GitHub Release tags over HTTPS (blocking HTTPS → HTTP redirect downgrades), never a mutable branch.
- **Hardened archive extraction & I/O:** streams tarballs directly with Python's `tarfile` inside a per-run staging directory under the variant folder (never `/tmp`), blocking path traversal, symlink/hardlink/special-file escapes, and sparse entries while stripping setuid/setgid and group/other-write bits and enforcing zip-bomb limits, bounded API/checksum/ASAR reads, and a `500 MiB` free-space guard.
- **Hardened CI/CD:** workflows run with top-level `permissions: {}`, minimal job-level permissions, 40-hex commit SHA pins on every action, `persist-credentials: false` on checkouts, and `--require-hashes` on Python dev/CI dependencies.

To report a security vulnerability privately, see [SECURITY.md](SECURITY.md) or open a [GitHub Security Advisory](https://github.com/snaplyze/antigravity-fedora/security/advisories/new).

<details>
<summary>Verify release assets independently</summary>

```sh
curl -fsSLO https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh
curl -fsSLO https://github.com/snaplyze/antigravity-fedora/releases/latest/download/antigravity-update
curl -fsSLO https://github.com/snaplyze/antigravity-fedora/releases/latest/download/SHA256SUMS
sha256sum -c --strict SHA256SUMS
```

</details>

---

## Updates and Diagnostics

Installation enables `antigravity-update.timer` by default (`OnBootSec=10m`, `OnUnitActiveSec=6h`, `RandomizedDelaySec=15m`, `Persistent=true`). It checks connectivity via `nm-online`, detects active/activatable notification daemons via D-Bus, and displays a clickable alert when a newer release exists. Automatic installation is strictly **opt-in** (`auto_update: false` by default).

### CLI reference

| Command | Purpose |
| --- | --- |
| `antigravity-update status` | Show installed versions, paths, running PIDs, and timer state. |
| `antigravity-update check [--mode app\|ide\|all] [--json]` | Check upstream for newer releases. |
| `antigravity-update update [--mode app\|ide]` | Update all installed variants or a single variant. |
| `antigravity-update self-update [--dry-run] [--force]` | Update `antigravity-update` itself from GitHub Releases. |
| `antigravity-update timer enable\|disable\|status` | Manage the background `systemd` user timer. |
| `antigravity-update config --show \| --auto-update on\|off` | View or toggle opt-in automatic updates. |
| `antigravity-update uninstall` | Interactively or explicitly remove installed variants. |

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANTIGRAVITY_RELEASE_REPO` | `snaplyze/antigravity-fedora` | GitHub repository for `install.sh`, `uninstall.sh`, and `self-update`. |
| `ANTIGRAVITY_RELEASE_BASE_URL` | Derived from repository | Override download base URL for `install.sh` / `uninstall.sh` (bypasses sibling CLI). |
| `ANTIGRAVITY_RELEASE_API_URL` | `https://api.github.com/repos/<REPO>/releases/latest` | Override HTTPS GitHub Releases API endpoint for `self-update`. |

`antigravity-update` also honors `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, and `XDG_STATE_HOME` (launchers are always placed in `~/.local/bin`).

<details>
<summary>Troubleshooting</summary>

- **Old build still launches after update:** run `antigravity-update install --mode app --force` (or `--mode ide --force`).
- **Command not found in shell:** ensure `~/.local/bin` is on `PATH` (`export PATH="$HOME/.local/bin:$PATH"`).
- **Notifications or timer not firing:** inspect `antigravity-update timer status`, `systemctl --user status antigravity-update.timer`, and `journalctl --user -u antigravity-update.service -n 30 --no-pager`.

</details>

---

## Migration and Uninstall

- **Legacy `/opt` or RPM installs:** `antigravity-update install` detects prior `/opt` directories and legacy RPM packages (`antigravity2`, `antigravity2-ide`). Remove legacy RPMs first (`sudo dnf remove antigravity2 antigravity2-ide` on Workstation, or `rpm-ostree uninstall antigravity2 antigravity2-ide` on Atomic).
- **Antigravity 1.x coexistence:** if `/usr/share/antigravity` is present, its launcher is preserved with a `-legacy.desktop` suffix so both versions remain accessible side by side.

```sh
./uninstall.sh --app            # Remove Antigravity
./uninstall.sh --ide            # Remove Antigravity IDE
./uninstall.sh --both --purge   # Remove both variants, CLI, and updater config
```

User application profiles in `~/.config/Antigravity/` are never deleted.

---

## Development and Releases

### Local checks

The test suite is strictly offline (HTTP calls are mocked, and tests assert the working tree remains unmodified):

```sh
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --require-hashes -r requirements-dev.txt
make check
```

Individual targets: `make compile` (bytecode compilation), `make lint` (`py_compile`, `ruff`, `shellcheck -S info`, `bash -n`), and `make test` (offline `unittest` suite).

### Automated releases and portal

- **Releases (`.github/workflows/release.yml`):** runs every 4 hours, on `workflow_dispatch`, and on pushes to `main` touching runtime release inputs. It resolves upstream Antigravity & IDE versions, tests across Python `3.10`–`3.14`, stamps `VERSION`, checks `SHA256SUMS`, and publishes draft-first releases (`v<X.Y.Z>` or revision `v<X.Y.Z>.<N>`). See [docs/RELEASING.md](docs/RELEASING.md).
- **Web portal (`.github/workflows/pages.yml`):** builds `site/` with `.github/scripts/build-site.py` (stdlib only) and deploys to [GitHub Pages](https://snaplyze.github.io/antigravity-fedora/) on portal edits, manual dispatch, and successful releases.

---

## Contributing and Tracking

Tasks, audits, ideas, hypotheses, and planning are tracked exclusively in [GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues); see [CONTRIBUTING.md](CONTRIBUTING.md) for the issue/PR workflow, [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) for community standards, and [AGENTS.md](AGENTS.md) for repository invariants and structure. Evergreen documentation lives in this README, [README.ru.md](README.ru.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/RELEASING.md](docs/RELEASING.md), and `AGENTS.md` — local plan or audit files are not used.

---

## License

This project is an unofficial community tool maintained by [snaplyze](https://github.com/snaplyze) and is **not** affiliated with or endorsed by Google.

- Repository scripts, tests, documentation, and the static portal (`site/`, excluding the embedded official Antigravity logo) are licensed under the **MIT License** — see [LICENSE](LICENSE).
- The upstream Antigravity / Antigravity IDE binaries and the official Antigravity logo artwork (used in `site/assets/favicon.svg` and `docs/assets/hero-*.png`) remain proprietary software and trademarks of Google.
