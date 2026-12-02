# Releasing

Releases are tag-driven. The GitHub Actions release workflow validates the tag,
runs pre-release checks (`make check`), stages the CLI, generates `SHA256SUMS`,
and publishes the GitHub Release.

## Versioning

The project follows [Semantic Versioning](https://semver.org/). The canonical
version lives in the `VERSION` constant in `antigravity-update`:

```python
VERSION = "0.1.0"
```

The release tag must be `v` followed by the same version: `v0.1.0`.

## Checklist

1. Update `VERSION` in `antigravity-update`.
2. Add a dated entry to `CHANGELOG.md`.
3. Update documentation if behavior or requirements changed.
4. Run the full local gate:

   ```bash
   make check
   ```

5. Commit the release preparation.
6. Create and push an annotated tag:

   ```bash
   git tag -a v0.1.0 -m "Antigravity Fedora Installer v0.1.0"
   git push origin main
   git push origin v0.1.0
   ```

7. Wait for the `Release` workflow to finish successfully.

## What the workflow does

- Rejects tags that do not match `vX.Y.Z`.
- Rejects tags whose version does not match `VERSION`.
- Runs `make check` (`py_compile`, `ruff`, `shellcheck -S info`, `bash -n`, and the offline test suite).
- Publishes `antigravity-update` and `SHA256SUMS` as release assets.
- Uses the tag as the release name.

## Post-release verification

```bash
gh release view v0.1.0 --repo snaplyze/antigravity-fedora
curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/SHA256SUMS
```

Optionally verify the one-line installer without changing the current machine:

```bash
tmp="$(mktemp -d)"
env -u XDG_DATA_HOME -u XDG_CONFIG_HOME -u XDG_STATE_HOME HOME="$tmp" bash <(curl -fsSL https://raw.githubusercontent.com/snaplyze/antigravity-fedora/main/install.sh) --dry-run --mode app
rm -rf "$tmp"
```

## Hotfixes

Create a new patch release (`vX.Y.Z+1`) rather than moving an existing tag.
Published tags and release assets are immutable.
