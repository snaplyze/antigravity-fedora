# Antigravity Fedora

[![CI](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml/badge.svg)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml)
[![CodeQL](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml/badge.svg)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/snaplyze/antigravity-fedora?display_name=tag)](https://github.com/snaplyze/antigravity-fedora/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)

Unofficial installer and updater for **Antigravity 2.0** and **Antigravity IDE** on Fedora, including Atomic desktops such as Silverblue and Kinoite. Everything stays in your home directory — no `sudo`, no RPMs, and no reboot for normal installs.

> This is a community project and is not affiliated with Google. The Antigravity binaries are proprietary and subject to Google's terms.

## Features

- **User-local install** under `~/.local/share/antigravity-fedora` with launchers in `~/.local/bin`.
- **Fedora Atomic ready** — no `rpm-ostree` layering and no system-wide changes.
- **One-command setup** for Antigravity 2.0 and Antigravity IDE.
- **Safe updates** with staged extraction, atomic symlink swaps, and SHA-256 verification where upstream provides checksums.
- **Background update checks** through a systemd user timer with clickable desktop notifications.
- **Legacy migration** for prior `/opt` installs, legacy RPM packages, and Antigravity 1.x coexistence.
- **Clean uninstall** for one or both variants, with optional CLI removal.

## Requirements

- A current Fedora release (Workstation, Silverblue, Kinoite, or another Fedora desktop) on `x86_64` or `aarch64`.
- Python 3.10 or newer.
- `curl`, `sha256sum`, and `stat` (for the bootstrap shell shims).
- `~/.local/bin` on your `PATH`.
- A systemd user session for the background timer and notifications (optional).

## Install

```bash
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh)
```

Or from a local clone:

```bash
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
./install.sh
```

`install.sh` installs `antigravity-update` into `~/.local/bin` and runs `antigravity-update install`. Common flags:

- `--mode app|ide`: install Antigravity 2.0 or Antigravity IDE (`agent` is an alias for `app`).
- `--dry-run`: preview actions without making changes.
- `-y`, `--yes`: accept prompts automatically.
- `--no-timer`: skip enabling the systemd user update timer.

Run `./install.sh --help` or `antigravity-update install --help` for every option.

## Usage

```bash
antigravity-update --help
antigravity-update status       # Installed versions, paths, and running PIDs
antigravity-update check        # Check upstream for newer releases
antigravity-update update       # Update installed variants
antigravity-update self-update  # Update antigravity-update itself
antigravity-update uninstall    # Interactive uninstall
```

Update a single variant:

```bash
antigravity-update update --mode app
antigravity-update update --mode ide
```

## Updating

Installation enables `antigravity-update.timer` by default. It checks for updates in the background and shows a desktop notification when a new release is available. You can also right-click the app launcher and choose **Check for Updates**.

```bash
antigravity-update timer status
antigravity-update timer enable
antigravity-update timer disable
antigravity-update config --auto-update on|off
```

Auto-update is opt-in. The default is notification-only.

## Configuration

The bootstrap scripts and `antigravity-update` understand these environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANTIGRAVITY_RELEASE_REPO` | `snaplyze/antigravity-fedora` | GitHub repository for `install.sh`, `uninstall.sh`, and `antigravity-update self-update`. |
| `ANTIGRAVITY_RELEASE_BASE_URL` | derived from the repository | Override the release download base URL for `install.sh` and `uninstall.sh` (bypasses a local sibling CLI; useful for mirrors and testing). |
| `ANTIGRAVITY_RELEASE_API_URL` | `https://api.github.com/repos/<ANTIGRAVITY_RELEASE_REPO>/releases/latest` | Override the GitHub Releases API endpoint (HTTPS only) used by `antigravity-update self-update`. |

`antigravity-update` also respects `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, and `XDG_STATE_HOME` (launchers are still placed in `~/.local/bin`).

## Troubleshooting

If `antigravity-update status` reports the latest version but the app still opens an older build, force a clean reinstall:

```bash
antigravity-update install --mode app --force
```

Use `--mode ide` for Antigravity IDE.

If the launcher is not found, add `~/.local/bin` to your `PATH`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Check the background timer with:

```bash
systemctl --user status antigravity-update.timer
```

## Migrating from Legacy Installs

- **Legacy `/opt` or RPM installs**: `antigravity-update install` detects prior `/opt` installs and legacy RPM packages and walks through migrating to `~/.local`.
- **Antigravity 1.x coexistence**: if Antigravity 1.x is installed, its launcher is kept as `<name>-legacy.desktop` so both versions remain available side by side.

For a legacy RPM install, remove the old packages first.

On traditional Fedora:

```bash
sudo dnf remove antigravity2 antigravity2-ide
```

On Fedora Atomic:

```bash
rpm-ostree uninstall antigravity2 antigravity2-ide
```

## Uninstall

```bash
antigravity-update uninstall
./uninstall.sh --app
./uninstall.sh --ide
./uninstall.sh --both
```

Pass `--self` to also remove `~/.local/bin/antigravity-update`. Run `antigravity-update uninstall --help` or `./uninstall.sh --help` for all options.

## Development

```bash
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --require-hashes -r requirements-dev.txt
make check
```

`make check` runs linting, shell syntax checks, and the offline test suite. Individual targets:

```bash
make lint
make test
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full workflow.

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — components, install layout, and update flow.
- [Releasing](docs/RELEASING.md) — versioning and the release workflow.
- [Changelog](CHANGELOG.md) — release history.
- [Contributing](CONTRIBUTING.md) — development setup and pull request process.
- [Security policy](SECURITY.md) — how to report vulnerabilities.

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Security

Please report vulnerabilities privately through GitHub Security Advisories. See [SECURITY.md](SECURITY.md) for scope and response expectations.

## License

This project is released under the [MIT License](LICENSE). The upstream Antigravity binaries it installs are proprietary and subject to Google's terms.

Maintained by [@snaplyze](https://github.com/snaplyze).
