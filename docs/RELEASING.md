# Releasing

Releases are automated and driven by upstream Antigravity versions. The
`.github/workflows/release.yml` workflow runs every four hours, on
`workflow_dispatch`, and on pushes to `main` that touch runtime release inputs
(`antigravity-update`, `install.sh`, `.github/scripts/auto-release.py`, or the
workflow itself). Closing a milestone, changing labels, or editing issues does
not trigger a release; only these workflow triggers do.

## Versioning

Release tags follow the upstream Antigravity (Hub) version:

- `v<X.Y.Z>` — first release for an upstream Antigravity version (for example
  `v2.42.0`).
- `v<X.Y.Z>.<N>` — revision `N` for the same upstream Antigravity version when
  the updater payload or the upstream Antigravity IDE version changes
  (for example `v2.42.0.1`).

The release title includes both upstream versions, for example
`Antigravity 2.42.0 (IDE 2.10.0)`. The `VERSION` constant in the published
`antigravity-update` asset is stamped to the release tag without the leading
`v` (`2.42.0` or `2.42.0.1`) so `--version` and `self-update` match the tag.

There is no manual `VERSION` bump, `CHANGELOG.md` entry, or tag push step.

## What the workflow does

- **`plan`** (`contents: read`):
  - Resolves the current upstream Antigravity and Antigravity IDE versions.
  - Lists existing GitHub Releases and computes a SHA-256 fingerprint over the
    normalized `antigravity-update` source (its `VERSION` line replaced by a
    placeholder), `install.sh`, and the upstream IDE version.
  - Finds the highest existing `v<antigravity>` / `v<antigravity>.<N>` release.
    If its release notes contain the same fingerprint marker
    (`<!-- antigravity-fedora-fingerprint: ... -->`), no release is needed.
    Otherwise it selects the base tag for a new Antigravity version, or the next
    numeric revision for the current one.
  - Drafts are ignored for planning; stale drafts for the chosen tag are
    removed by the publish job before creating the new release.
- **`verify`** (`contents: read`, `needs: plan`, serialized by the workflow-level
  `concurrency: release` group):
  - Runs `make check PYTHON=python` across Python 3.10–3.14 with hash-pinned
    development dependencies.
  - Stages `dist/antigravity-update` with `VERSION` stamped to the planned tag,
    copies `dist/install.sh`, writes `dist/SHA256SUMS`, and verifies
    `sha256sum -c --strict SHA256SUMS`.
- **`publish`** (`contents: write`, `needs: [plan, verify]`):
  - Re-stages and verifies the three assets.
  - Generates release notes containing the upstream Antigravity/IDE versions and
    the payload fingerprint marker.
  - Creates a draft GitHub Release (`--draft --target "$GITHUB_SHA"`), verifies
    that all three assets are uploaded, and atomically promotes it with
    `gh release edit --draft=false --latest`.

Published tags and release assets are immutable. Do not delete or move an
existing release tag; a fix without a new upstream Antigravity version gets a
new numeric revision tag instead.

## Release outputs

Each release publishes:

- `antigravity-update` — single-file Python 3.10+ CLI with stamped `VERSION`.
- `install.sh` — one-line installer and local bootstrap helper.
- `SHA256SUMS` — SHA-256 checksums for both assets.

Remote bootstrapping downloads `install.sh`, `antigravity-update`, and
`SHA256SUMS` from GitHub Releases (or `ANTIGRAVITY_RELEASE_BASE_URL`), never a
mutable branch copy:

```bash
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh)
```

## Post-release verification

```bash
gh release view v2.42.0 --repo snaplyze/antigravity-fedora --json tagName,title,assets
curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/SHA256SUMS
```

Optionally verify the one-line installer without changing the current machine:

```bash
tmp="$(mktemp -d)"
env -u XDG_DATA_HOME -u XDG_CONFIG_HOME -u XDG_STATE_HOME HOME="$tmp" bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --dry-run --mode app
rm -rf "$tmp"
```
