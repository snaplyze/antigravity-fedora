# Security Policy

## Supported versions

Only the latest published release is supported with security updates. If you are
using an older release, upgrade to the latest `v0.1.x` release or newer.

## Reporting a vulnerability

Please do **not** open a public issue for a security problem. Report it privately
through GitHub's [private vulnerability reporting](https://github.com/snaplyze/antigravity-fedora/security/advisories/new).

Include:

- A description of the issue and its impact.
- Steps to reproduce, or a proof of concept.
- Affected version (`antigravity-update --version`).
- Any relevant logs, with secrets and personal paths removed.

You will receive an acknowledgement as soon as possible. The maintainer aims to
confirm the report and agree on a disclosure timeline within seven days. Please
allow time for a fix before publishing details.

## Scope

In scope:

- `install.sh`, `uninstall.sh`, and `antigravity-update`.
- Release assets and the GitHub Actions release workflow.
- Download, checksum, extraction, and filesystem handling.

Out of scope:

- Vulnerabilities in the upstream Antigravity binaries or Google services.
  Report those to Google through their official channels.
- Issues caused by modified local files, unsupported Python versions, or
  unofficial mirrors.
- Social engineering and physical access attacks.
