#!/usr/bin/env python3
"""Plan, stage, and document automated releases driven by upstream Antigravity versions."""

from __future__ import annotations

import argparse
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_PATH = REPO_ROOT / "antigravity-update"
APP_VERSION_RE = re.compile(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}")
RELEASE_VERSION_RE = re.compile(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:\.[0-9]{1,9})?")
VERSION_LINE_RE = re.compile(rb'(?m)^VERSION = "[0-9]{1,9}(?:\.[0-9]{1,9}){2,3}"$')
FINGERPRINT_MARKER_RE = re.compile(
    r"<!-- antigravity-fedora-fingerprint: ([0-9a-f]{64}) -->"
)
FINGERPRINT_SCHEMA = b"antigravity-fedora-release-v1"


class ReleaseAutomationError(Exception):
    """Expected release automation failure."""


@dataclass(frozen=True)
class ReleasePlan:
    build: bool
    tag: str
    version: str
    revision: int
    app_version: str
    ide_version: str
    fingerprint: str
    title: str


def load_cli_module() -> Any:
    module_name = "antigravity_release_cli"
    loader = importlib.machinery.SourceFileLoader(module_name, str(CLI_PATH))
    spec = importlib.util.spec_from_loader(module_name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    loader.exec_module(module)
    return module


def resolve_versions(cli_mod: Any) -> tuple[str, str]:
    app = cli_mod.resolve_upstream("app", machine="x86_64", include_download=False)
    ide = cli_mod.resolve_upstream("ide", machine="x86_64", include_download=False)
    return app.version, ide.version


def normalize_cli_source(source: bytes) -> bytes:
    normalized, count = VERSION_LINE_RE.subn(b'VERSION = "<VERSION>"', source, count=1)
    if count != 1:
        raise ReleaseAutomationError(
            "antigravity-update must contain exactly one VERSION = \"X.Y.Z\" line"
        )
    return normalized


def compute_fingerprint(repo_root: Path, ide_version: str) -> str:
    if not APP_VERSION_RE.fullmatch(ide_version):
        raise ReleaseAutomationError(f"Invalid IDE version: {ide_version!r}")
    cli_source = (repo_root / "antigravity-update").read_bytes()
    install_source = (repo_root / "install.sh").read_bytes()
    digest = hashlib.sha256()
    for label, payload in (
        (b"schema", FINGERPRINT_SCHEMA),
        (b"ide", ide_version.encode("ascii")),
        (b"antigravity-update", normalize_cli_source(cli_source)),
        (b"install.sh", install_source),
    ):
        digest.update(label)
        digest.update(b"\0")
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return digest.hexdigest()


def _flatten_releases(payload: Any) -> list[Mapping[str, Any]]:
    if isinstance(payload, list):
        releases: list[Mapping[str, Any]] = []
        for item in payload:
            if isinstance(item, list):
                releases.extend(_flatten_releases(item))
            elif isinstance(item, dict):
                releases.append(item)
        return releases
    if isinstance(payload, dict):
        return [payload]
    raise ReleaseAutomationError("Releases payload must be a JSON list")


def _parse_revision(tag: Any, base: str) -> int | None:
    if not isinstance(tag, str):
        return None
    if tag == base:
        return 0
    prefix = f"{base}."
    if not tag.startswith(prefix):
        return None
    suffix = tag[len(prefix) :]
    if not (suffix.isascii() and suffix.isdigit() and 1 <= len(suffix) <= 9):
        return None
    revision = int(suffix)
    return revision if revision >= 1 else None


def choose_release(
    app_version: str,
    ide_version: str,
    releases: Sequence[Mapping[str, Any]],
    fingerprint: str,
) -> ReleasePlan:
    if not APP_VERSION_RE.fullmatch(app_version):
        raise ReleaseAutomationError(f"Invalid Antigravity version: {app_version!r}")
    if not APP_VERSION_RE.fullmatch(ide_version):
        raise ReleaseAutomationError(f"Invalid IDE version: {ide_version!r}")
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ReleaseAutomationError("Invalid payload fingerprint")

    base = f"v{app_version}"
    matched: list[tuple[int, Mapping[str, Any]]] = []
    for release in releases:
        if not isinstance(release, Mapping):
            continue
        if release.get("draft") is True:
            continue
        revision = _parse_revision(release.get("tag_name"), base)
        if revision is not None:
            matched.append((revision, release))

    if not matched:
        build = True
        tag = base
        revision = 0
    else:
        max_revision, latest = max(matched, key=lambda item: item[0])
        body = latest.get("body")
        marker = FINGERPRINT_MARKER_RE.search(body) if isinstance(body, str) else None
        if marker is not None and marker.group(1) == fingerprint:
            build = False
            tag = str(latest.get("tag_name"))
            revision = max_revision
        else:
            build = True
            revision = max_revision + 1
            tag = f"{base}.{revision}"

    version = tag.removeprefix("v")
    title = f"Antigravity {app_version} (IDE {ide_version})"
    if revision > 0:
        title = f"{title} — revision {revision}"
    return ReleasePlan(
        build=build,
        tag=tag,
        version=version,
        revision=revision,
        app_version=app_version,
        ide_version=ide_version,
        fingerprint=fingerprint,
        title=title,
    )


def stage_release(repo_root: Path, version: str, out_dir: Path) -> None:
    if not RELEASE_VERSION_RE.fullmatch(version):
        raise ReleaseAutomationError(f"Invalid release version: {version!r}")
    cli_source = (repo_root / "antigravity-update").read_bytes()
    replacement = f'VERSION = "{version}"'.encode("ascii")
    staged_cli, count = VERSION_LINE_RE.subn(replacement, cli_source, count=1)
    if count != 1:
        raise ReleaseAutomationError(
            "antigravity-update must contain exactly one VERSION = \"X.Y.Z\" line"
        )
    try:
        compile(staged_cli.decode("utf-8"), "dist/antigravity-update", "exec")
    except (UnicodeDecodeError, SyntaxError, ValueError) as exc:
        raise ReleaseAutomationError(f"Staged antigravity-update is invalid: {exc}") from exc

    install_source = (repo_root / "install.sh").read_bytes()
    out_dir.mkdir(parents=True, exist_ok=True)
    cli_dest = out_dir / "antigravity-update"
    install_dest = out_dir / "install.sh"
    sums_dest = out_dir / "SHA256SUMS"
    cli_dest.write_bytes(staged_cli)
    os.chmod(cli_dest, 0o755)
    install_dest.write_bytes(install_source)
    os.chmod(install_dest, 0o755)
    sums = (
        f"{hashlib.sha256(staged_cli).hexdigest()}  antigravity-update\n"
        f"{hashlib.sha256(install_source).hexdigest()}  install.sh\n"
    )
    sums_dest.write_text(sums, encoding="utf-8")
    os.chmod(sums_dest, 0o644)


def render_notes(
    *,
    app_version: str,
    ide_version: str,
    tag: str,
    fingerprint: str,
    install_url: str,
) -> str:
    if not APP_VERSION_RE.fullmatch(app_version):
        raise ReleaseAutomationError(f"Invalid Antigravity version: {app_version!r}")
    if not APP_VERSION_RE.fullmatch(ide_version):
        raise ReleaseAutomationError(f"Invalid IDE version: {ide_version!r}")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?", tag):
        raise ReleaseAutomationError(f"Invalid release tag: {tag!r}")
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ReleaseAutomationError("Invalid payload fingerprint")
    return (
        f"Antigravity {app_version} for Fedora (user-local installer).\n\n"
        "Upstream versions at release time:\n\n"
        f"- Antigravity: {app_version}\n"
        f"- Antigravity IDE: {ide_version}\n\n"
        f"Release: `{tag}`\n\n"
        "Install:\n\n"
        "```sh\n"
        f"bash <(curl -fsSL {install_url}/install.sh)\n"
        "```\n\n"
        "Assets: `antigravity-update`, `install.sh`, `SHA256SUMS`.\n\n"
        f"<!-- antigravity-fedora-fingerprint: {fingerprint} -->\n"
    )


def _write_github_output(path: Path | None, values: Mapping[str, str]) -> None:
    lines = "".join(f"{key}={value}\n" for key, value in values.items())
    if path is None:
        sys.stdout.write(lines)
    else:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(lines)


def _cmd_resolve(args: argparse.Namespace) -> int:
    cli_mod = load_cli_module()
    app_version, ide_version = resolve_versions(cli_mod)
    _write_github_output(
        Path(os.environ["GITHUB_OUTPUT"]) if "GITHUB_OUTPUT" in os.environ else None,
        {"app-version": app_version, "ide-version": ide_version},
    )
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    try:
        raw = Path(args.releases).read_text(encoding="utf-8")
        payload = json.loads(raw)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ReleaseAutomationError(f"Failed to read releases payload: {exc}") from exc
    releases = _flatten_releases(payload)
    repo_root = Path(args.repo_root)
    fingerprint = compute_fingerprint(repo_root, args.ide_version)
    plan = choose_release(args.app_version, args.ide_version, releases, fingerprint)
    _write_github_output(
        Path(os.environ["GITHUB_OUTPUT"]) if "GITHUB_OUTPUT" in os.environ else None,
        {
            "build": "true" if plan.build else "false",
            "tag": plan.tag,
            "version": plan.version,
            "revision": str(plan.revision),
            "app-version": plan.app_version,
            "ide-version": plan.ide_version,
            "fingerprint": plan.fingerprint,
            "title": plan.title,
        },
    )
    return 0


def _cmd_stage(args: argparse.Namespace) -> int:
    stage_release(Path(args.repo_root), args.version, Path(args.out_dir))
    return 0


def _cmd_notes(args: argparse.Namespace) -> int:
    notes = render_notes(
        app_version=args.app_version,
        ide_version=args.ide_version,
        tag=args.tag,
        fingerprint=args.fingerprint,
        install_url=args.install_url,
    )
    try:
        Path(args.out).write_text(notes, encoding="utf-8")
    except OSError as exc:
        raise ReleaseAutomationError(f"Failed to write release notes: {exc}") from exc
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automate upstream-version-driven Antigravity Fedora releases."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_resolve = sub.add_parser("resolve", help="Resolve upstream Antigravity and IDE versions")
    p_resolve.set_defaults(func=_cmd_resolve)

    p_plan = sub.add_parser("plan", help="Choose the next release tag from existing releases")
    p_plan.add_argument("--app-version", required=True)
    p_plan.add_argument("--ide-version", required=True)
    p_plan.add_argument("--releases", required=True)
    p_plan.add_argument("--repo-root", default=str(REPO_ROOT))
    p_plan.set_defaults(func=_cmd_plan)

    p_stage = sub.add_parser("stage", help="Stage release assets with a stamped VERSION")
    p_stage.add_argument("--version", required=True)
    p_stage.add_argument("--out-dir", required=True)
    p_stage.add_argument("--repo-root", default=str(REPO_ROOT))
    p_stage.set_defaults(func=_cmd_stage)

    p_notes = sub.add_parser("notes", help="Render GitHub Release notes")
    p_notes.add_argument("--app-version", required=True)
    p_notes.add_argument("--ide-version", required=True)
    p_notes.add_argument("--tag", required=True)
    p_notes.add_argument("--fingerprint", required=True)
    p_notes.add_argument(
        "--install-url",
        default="https://github.com/snaplyze/antigravity-fedora/releases/latest/download",
    )
    p_notes.add_argument("--out", required=True)
    p_notes.set_defaults(func=_cmd_notes)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ReleaseAutomationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
