<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-light.svg">
  <img alt="Antigravity Fedora — Zero-sudo installer and atomic updater for Antigravity and Antigravity IDE" src="docs/assets/banner-dark.svg" width="100%">
</picture>

<br>

**English** &nbsp;·&nbsp; [Русский](README.ru.md)

<br>

[![CI](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml/badge.svg)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml)
[![CodeQL](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml/badge.svg)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/snaplyze/antigravity-fedora?display_name=tag&color=38BDF8)](https://github.com/snaplyze/antigravity-fedora/releases/latest)
[![Fedora Workstation & Atomic](https://img.shields.io/badge/Fedora-Workstation%20%26%20Atomic-3C6EB4?logo=fedora&logoColor=white)](https://fedoraproject.org/)
[![Python 3.10+ stdlib](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10B981.svg)](LICENSE)

<p>
  Unofficial user-local installer and updater for <strong>Antigravity</strong> and <strong>Antigravity IDE</strong> on Fedora Workstation and Fedora Atomic desktops (Silverblue, Kinoite, and spins).<br>
  Everything lives cleanly inside your home directory (<code>~/.local</code> and <code>~/.config</code>) — no <code>sudo</code>, no RPMs, no <code>rpm-ostree</code> layering, and no reboots.
</p>

<p>
  <a href="#quick-start">Quick Start</a> &nbsp;·&nbsp;
  <a href="#highlights">Highlights</a> &nbsp;·&nbsp;
  <a href="#supported-variants">Variants</a> &nbsp;·&nbsp;
  <a href="#cli-reference">CLI</a> &nbsp;·&nbsp;
  <a href="#background-updates">Updates</a> &nbsp;·&nbsp;
  <a href="#security-model">Security</a> &nbsp;·&nbsp;
  <a href="#troubleshooting">Troubleshooting</a>
</p>

</div>

> [!NOTE]
> This is an independent community project and is not affiliated with Google. The upstream Antigravity binaries it installs are proprietary and subject to Google's terms.

---

## Quick Start

Install the latest checksum-verified GitHub Release of `antigravity-update` and launch interactive setup:

```bash
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh)
```

Install a specific variant non-interactively or preview actions without modifying your system:

```bash
# Preview every step with zero filesystem changes
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --dry-run

# Install Antigravity or Antigravity IDE directly
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode app -y
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode ide -y
```

<details>
<summary><strong>Install from a local clone</strong></summary>

```bash
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
./install.sh
```

When run from a user-owned, non-world-writable clone without symlinks, `./install.sh` uses the local sibling `antigravity-update` script; otherwise it downloads and verifies the latest release asset against `SHA256SUMS` over HTTPS.

</details>

<details>
<summary><strong>Common installer flags (<code>install.sh</code> / <code>antigravity-update install</code>)</strong></summary>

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

## Highlights

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Zero-Root &amp; Fedora Atomic Native</h3>
      Installs apps, launchers, icons, and state exclusively under <code>~/.local</code> and <code>~/.config</code>. Works identically on Fedora Workstation, Silverblue, Kinoite, and other spins without <code>sudo</code>, RPM packages, or <code>rpm-ostree</code> layering.
    </td>
    <td width="50%" valign="top">
      <h3>Atomic, Rollback-Safe Updates</h3>
      Downloads extract into a per-run staging directory inside the variant folder, validate the binary, and activate through atomic symlink swaps. Failed, deferred, or interrupted runs (<code>SIGINT</code>/<code>SIGTERM</code>) roll back automatically.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Hardened Supply-Chain &amp; Extraction</h3>
      Enforces HTTPS-only transfers with downgrade blocking, verifies release assets via <code>SHA256SUMS</code> and upstream archives via SHA-256 or <code>Content-Length</code>, and streams archives through hardened Python <code>tarfile</code> validation — no external <code>tar</code> required.
    </td>
    <td width="50%" valign="top">
      <h3>First-Class Desktop Integration</h3>
      Generates per-variant <code>.desktop</code> entries with accurate metadata, Wayland support, high-resolution icons, a right-click <strong>Check for Updates</strong> action, and automatic <code>-legacy</code> coexistence for Antigravity 1.x.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Opt-In Background Notifications</h3>
      Ships a lightweight <code>systemd</code> user timer (10 min after boot, every 6 hours) with <code>nm-online</code> connectivity checks and clickable desktop notifications. Automatic installation is disabled by default (<code>auto_update: false</code>).
    </td>
    <td width="50%" valign="top">
      <h3>Zero Third-Party Runtime Dependencies</h3>
      <code>antigravity-update</code> is a single-file Python 3.10+ standard-library CLI. The thin shell shims only rely on <code>bash</code>, <code>python3</code>, <code>curl</code>, <code>sha256sum</code>, and <code>stat</code>.
    </td>
  </tr>
</table>

---

## Supported Variants

Both desktop variants can be installed independently or side by side on `x86_64` and `aarch64`:

| Variant | CLI Mode | Launcher | Install Directory | Desktop Category / Role |
| --- | --- | --- | --- | --- |
| **Antigravity** | `--mode app` *(alias `agent`)* | `~/.local/bin/antigravity` | `~/.local/share/antigravity-fedora/app/` | Agentic AI Workspace (`Development;IDE;`) |
| **Antigravity IDE** | `--mode ide` | `~/.local/bin/antigravity-ide` | `~/.local/share/antigravity-fedora/ide/` | AI Code Editor (`Development;IDE;`) |

### Requirements

- **OS:** Current Fedora release (Workstation, Silverblue, Kinoite, or other Fedora desktop) on `x86_64` or `aarch64`.
- **Runtime:** Python 3.10 or newer (standard library only).
- **Bootstrap tools:** `bash`, `curl`, `sha256sum`, and `stat` (used by `install.sh` and `uninstall.sh`).
- **Disk & PATH:** At least `500 MiB` free disk space before archive downloads, and `~/.local/bin` on your `PATH`.
- **Optional:** A `systemd` user session for the background update timer and desktop notifications.

---

## How It Works

Every install and update runs under an exclusive `FileLock` and never mutates the active installation in place:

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

<details>
<summary><strong>User-local filesystem layout</strong></summary>

| Path | Purpose |
| --- | --- |
| `~/.local/share/antigravity-fedora/app/` | Antigravity versions, per-run staging, and the `current` symlink. |
| `~/.local/share/antigravity-fedora/ide/` | Antigravity IDE versions, per-run staging, and the `current` symlink. |
| `~/.local/bin/antigravity` | Antigravity launcher symlink. |
| `~/.local/bin/antigravity-ide` | Antigravity IDE launcher symlink. |
| `~/.local/bin/antigravity-update` | Single-file updater CLI. |
| `~/.local/share/applications/` | Generated `.desktop` entries (plus preserved `-legacy` entries if v1.x exists). |
| `~/.local/share/icons/hicolor/512x512/apps/` | Extracted application icons. |
| `~/.config/antigravity-update/config.json` | Auto-update and timer preferences. |
| `~/.config/systemd/user/antigravity-update.{service,timer}` | Background update check units. |
| `~/.local/state/antigravity-update/` | Concurrency lock file and notification deduplication state. |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete architecture specification.

</details>

---

## CLI Reference

| Command | Purpose |
| --- | --- |
| `antigravity-update install` | Install Antigravity (`--mode app`) or Antigravity IDE (`--mode ide`). |
| `antigravity-update status` | Show installed versions, paths, running PIDs, and timer state. |
| `antigravity-update check` | Check upstream for newer releases (`--mode app\|ide\|all`, `--json`). |
| `antigravity-update update` | Update all installed variants or a single variant (`--mode app\|ide`). |
| `antigravity-update self-update` | Update `antigravity-update` itself from GitHub Releases (`--dry-run`, `--force`). |
| `antigravity-update timer` | Manage the background timer (`enable`, `disable`, `status`). |
| `antigravity-update config` | View or update settings (`--show`, `--auto-update on\|off`). |
| `antigravity-update uninstall` | Interactively or explicitly remove installed variants and optional CLI files. |

```bash
# Inspect current installation state and running processes
antigravity-update status

# Check for upstream updates (human-readable or machine-readable JSON)
antigravity-update check
antigravity-update check --json

# Update all installed variants, or target a single one
antigravity-update update
antigravity-update update --mode app
antigravity-update update --mode ide

# Update the updater CLI itself
antigravity-update self-update
```

---

## Background Updates

Installation enables `antigravity-update.timer` by default (`OnBootSec=10m`, `OnUnitActiveSec=6h`, `RandomizedDelaySec=15m`, `Persistent=true`). It checks network reachability via `nm-online`, detects active notification daemons via D-Bus, and displays a clickable desktop notification when a new release is available. You can also right-click the app launcher and select **Check for Updates**.

```bash
antigravity-update timer status
antigravity-update timer enable
antigravity-update timer disable

antigravity-update config --show
antigravity-update config --auto-update on|off
```

> [!TIP]
> Automatic installation is strictly **opt-in** (`auto_update: false` by default). Out of the box, background checks only notify you when a newer version is available.

---

## Configuration

The bootstrap shims and `antigravity-update` support the following environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANTIGRAVITY_RELEASE_REPO` | `snaplyze/antigravity-fedora` | GitHub repository used by `install.sh`, `uninstall.sh`, and `antigravity-update self-update`. |
| `ANTIGRAVITY_RELEASE_BASE_URL` | Derived from repository | Override the release download base URL for `install.sh` and `uninstall.sh` (bypasses a local sibling CLI; useful for mirrors and testing). |
| `ANTIGRAVITY_RELEASE_API_URL` | `https://api.github.com/repos/<ANTIGRAVITY_RELEASE_REPO>/releases/latest` | Override the GitHub Releases API endpoint (HTTPS only) used by `antigravity-update self-update`. |

`antigravity-update` also honors `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, and `XDG_STATE_HOME` (user launchers are always placed in `~/.local/bin`).

---

## Security Model

Antigravity Fedora is built with defensive defaults for untrusted network paths and desktop safety:

- **No root for normal operations:** Installs, updates, desktop integration, and background checks run strictly as your user account.
- **Verified release bootstrapping:** Remote installs fetch `install.sh`, `antigravity-update`, and `SHA256SUMS` from immutable GitHub Releases over HTTPS (blocking HTTPS-to-HTTP redirect downgrades).
- **Hardened archive extraction:** Streams tarballs directly with Python's `tarfile` inside a per-run staging directory under the variant folder (never `/tmp`), blocking path traversal, symlink/hardlink/special-file escapes, setuid/setgid bits, and sparse entries while enforcing strict payload and metadata limits against zip-bombs.
- **Bounded parsing & I/O:** Enforces strict response-size bounds on API, checksum, and metadata requests, bounded ASAR icon extraction, and a `500 MiB` minimum free-space check before downloading archives.
- **Explicit privilege boundary:** `sudo` is only ever offered for optional cleanup of legacy `/opt` and system-wide files — exact commands are always previewed before running (with confirmation unless `--yes` is passed in a TTY), and `sudo` is never invoked in non-TTY environments (even with `--yes`).

To report a security vulnerability privately, see [SECURITY.md](SECURITY.md) or open a [GitHub Security Advisory](https://github.com/snaplyze/antigravity-fedora/security/advisories/new).

---

## Migration and Uninstall

### Migrating from Legacy Installs

- **Legacy `/opt` or RPM installs:** `antigravity-update install` detects prior `/opt` directories and legacy RPM packages (`antigravity2`, `antigravity2-ide`) and guides you through migrating cleanly into `~/.local`.
- **Antigravity 1.x coexistence:** If Antigravity 1.x (`/usr/share/antigravity`) is installed, its launcher is automatically preserved as `<name>-legacy.desktop` so both versions remain accessible side by side.

If migrating from legacy RPM packages, remove them first:

```bash
# Fedora Workstation
sudo dnf remove antigravity2 antigravity2-ide

# Fedora Atomic (Silverblue / Kinoite)
rpm-ostree uninstall antigravity2 antigravity2-ide
```

### Clean Uninstall

```bash
antigravity-update uninstall         # Interactive uninstall
./uninstall.sh --app                 # Remove Antigravity
./uninstall.sh --ide                 # Remove Antigravity IDE
./uninstall.sh --both                # Remove both variants
```

Pass `--self` (or `--purge`) to also remove `~/.local/bin/antigravity-update` and `~/.config/antigravity-update` once no variants remain installed. User application profiles in `~/.config/Antigravity/` are never deleted. Run `antigravity-update uninstall --help` or `./uninstall.sh --help` for every flag.

---

## Troubleshooting

<details>
<summary><strong><code>antigravity-update status</code> shows the latest version, but an older build still launches</strong></summary>

Force a clean reinstall of the affected variant:

```bash
antigravity-update install --mode app --force
# or for Antigravity IDE:
antigravity-update install --mode ide --force
```

</details>

<details>
<summary><strong><code>antigravity-update</code> or app launcher is not found in your shell</strong></summary>

Make sure `~/.local/bin` is on your `PATH`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Add that line to `~/.bashrc`, `~/.zshrc`, or your shell profile to persist it across sessions.

</details>

<details>
<summary><strong>Background update timer or desktop notifications are not firing</strong></summary>

Inspect the `systemd` user timer and service logs:

```bash
antigravity-update timer status
systemctl --user status antigravity-update.timer
journalctl --user -u antigravity-update.service -n 30 --no-pager
```

Note that clickable notifications require an active or D-Bus-activatable desktop notification daemon.

</details>

---

## Development

The test suite is strictly offline (all HTTP calls are mocked, and tests verify the working tree stays clean):

```bash
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --require-hashes -r requirements-dev.txt
make check
```

Individual targets:

```bash
make compile   # Python bytecode compilation check
make lint      # py_compile, ruff, shellcheck -S info, bash -n
make test      # Full offline unittest suite
```

---

## Documentation

| Document | Description |
| --- | --- |
| [README (Русский)](README.ru.md) | Russian documentation and quick start. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, install layout, update pipeline, and security model. |
| [docs/RELEASING.md](docs/RELEASING.md) | Upstream-version release automation, revision rules, and verification. |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development workflow, commit conventions, and pull request checklist. |
| [SECURITY.md](SECURITY.md) | Vulnerability reporting policy and security scope. |
| [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | Community standards and participation guidelines. |
| [GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues) | Task tracker for plans, audits, ideas, hypotheses, and bug reports. |

---

## Contributing and License

Contributions are welcome — please read [CONTRIBUTING.md](CONTRIBUTING.md) and follow the [Code of Conduct](CODE_OF_CONDUCT.md). Project tasks, plans, and audits are tracked in [GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues); repository docs are evergreen, and legacy planning files are frozen and removed once no longer referenced.

Released under the [MIT License](LICENSE). The upstream Antigravity binaries installed by this tool are proprietary and subject to Google's terms.

<div align="center">
  <sub>Maintained by <a href="https://github.com/snaplyze">@snaplyze</a> · <a href="README.ru.md">Читать на русском</a></sub>
</div>
