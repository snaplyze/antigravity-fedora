# Releasing

Releases are tag-driven. The GitHub Actions release workflow runs a read-only
`verify` matrix across Python 3.10–3.14 (validating the tag, `origin/main`
ancestry, `VERSION`, `CHANGELOG.md`, and `make check`), then a serialized
`publish` job stages `antigravity-update`, `install.sh`, and `SHA256SUMS`,
uploads them to a draft GitHub Release, verifies the uploaded assets, and
atomically publishes the release.

## Versioning

The project follows [Semantic Versioning](https://semver.org/). The canonical
version lives in the `VERSION` constant in `antigravity-update`:

```python
VERSION = "0.1.0"
```

The release tag must be `v` followed by the same version: `v0.1.0`.

## Checklist

1. Update `VERSION` in `antigravity-update`.
2. Add a dated entry to `CHANGELOG.md` matching `## [X.Y.Z] - YYYY-MM-DD`.
3. Update documentation if behavior or requirements changed.
4. Run the full local gate:

   ```bash
   make check
   ```

5. Commit and push the release preparation to `main` (via pull request).
6. Verify that the `CI` and `CodeQL` workflows are green on `main` for the
   commit you are about to tag.
7. Create and push an annotated tag on that commit:

   ```bash
   git tag -a v0.1.0 -m "Antigravity Fedora Installer v0.1.0"
   git push origin v0.1.0
   ```

8. Wait for the `Release` workflow (`verify` and `publish`) to finish successfully.

## What the workflow does

- Triggers only on semantic version tags matching `v[0-9]+.[0-9]+.[0-9]+`.
- Runs the read-only `verify` job (`contents: read`) across Python `3.10`–`3.14`
  with hash-pinned dependencies (`--require-hashes`):
  - Rejects tags that do not match `vX.Y.Z`.
  - Verifies the tagged commit is an ancestor of `origin/main`.
  - Rejects tags whose version does not match `VERSION` in `antigravity-update`.
  - Verifies `CHANGELOG.md` contains a dated `## [X.Y.Z] - YYYY-MM-DD` section.
  - Runs `make check` (`py_compile`, `ruff`, `shellcheck -S info`, `bash -n`, and the offline test suite).
  - Dry-runs staging `dist/{antigravity-update,install.sh,SHA256SUMS}` and checks `sha256sum -c --strict SHA256SUMS`.
- Runs the serialized `publish` job (`needs: verify`, `contents: write`,
  `concurrency: release`):
  - Stages `antigravity-update`, `install.sh`, and `SHA256SUMS`.
  - Creates a draft GitHub Release (`--draft --verify-tag`), verifies all three
    assets are present, and atomically promotes it with
    `gh release edit --draft=false --latest`.
  - Uses the tag as the release name.

> Note: `v0.1.0` predates publishing `install.sh` as a release asset; releases
> after `v0.1.0` publish `antigravity-update`, `install.sh`, and `SHA256SUMS`
> together.

## Post-release verification

```bash
gh release view v0.1.0 --repo snaplyze/antigravity-fedora
curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/SHA256SUMS
```

Optionally verify the one-line installer without changing the current machine:

```bash
tmp="$(mktemp -d)"
env -u XDG_DATA_HOME -u XDG_CONFIG_HOME -u XDG_STATE_HOME HOME="$tmp" bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --dry-run --mode app
rm -rf "$tmp"
```

## Hotfixes

Create a new patch release (`vX.Y.Z+1`) rather than moving an existing tag.
Published tags and release assets are immutable.
