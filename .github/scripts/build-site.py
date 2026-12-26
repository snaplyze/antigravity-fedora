#!/usr/bin/env python3
"""Render the static GitHub Pages site for antigravity-fedora using stdlib only."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_REPO = "snaplyze/antigravity-fedora"
DEFAULT_RELEASE_TAG = "latest"
DEFAULT_APP_VERSION = "latest"
DEFAULT_IDE_VERSION = "latest"
MAX_JSON_BYTES = 1024 * 1024
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._+-]{1,64}$")
_VERSION_RE = re.compile(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:\.[0-9]{1,9})?")
_APP_TITLE_RE = re.compile(r"Antigravity\s+([0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:\.[0-9]{1,9})?)")
_IDE_TITLE_RE = re.compile(r"IDE\s+([0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:\.[0-9]{1,9})?)")
_PLACEHOLDER_RE = re.compile(r"@[A-Z0-9_]+@")
_CONTROL_OR_WS_RE = re.compile(r"[\s\x00-\x1f\x7f]")


def _origin(url: str) -> tuple[str, str, int]:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    return parsed.scheme.lower(), host, port


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme.lower() != "https":
            if fp is not None:
                fp.close()
            raise ValueError(f"Blocked non-HTTPS redirect: {newurl}")
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and _origin(req.full_url) != _origin(newurl):
            for header in list(new_req.headers):
                if header.lower() == "authorization":
                    del new_req.headers[header]
            for header in list(new_req.unredirected_hdrs):
                if header.lower() == "authorization":
                    del new_req.unredirected_hdrs[header]
        return new_req


def _validate_repo(repo: str) -> str:
    if not _REPO_RE.fullmatch(repo):
        raise ValueError(f"Invalid repository identifier: {repo!r}")
    owner, name = repo.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValueError(f"Invalid repository identifier: {repo!r}")
    return repo


def _validate_pages_url(url: str) -> str:
    if _CONTROL_OR_WS_RE.search(url) or _PLACEHOLDER_RE.search(url):
        raise ValueError(f"Invalid pages URL: {url!r}")
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(f"Invalid pages URL: {url!r}")
    return url.rstrip("/")


def _sanitize_value(raw: str | None, fallback: str) -> str:
    if not raw:
        return fallback
    val = raw.strip()
    return val if _SAFE_TOKEN_RE.fullmatch(val) else fallback


def parse_release_metadata(payload: dict[str, object]) -> tuple[str, str, str]:
    tag_raw = payload.get("tag_name") if isinstance(payload.get("tag_name"), str) else ""
    name_raw = payload.get("name") if isinstance(payload.get("name"), str) else ""
    tag = _sanitize_value(tag_raw, DEFAULT_RELEASE_TAG)

    app_match = _APP_TITLE_RE.search(name_raw)
    app_ver = app_match.group(1) if app_match else ""
    if not app_ver and tag.startswith("v"):
        m = _VERSION_RE.search(tag[1:])
        if m:
            app_ver = m.group(0)
    if not app_ver:
        m = _VERSION_RE.search(name_raw)
        if m:
            app_ver = m.group(0)
    ide_match = _IDE_TITLE_RE.search(name_raw)
    ide_ver = ide_match.group(1) if ide_match else DEFAULT_IDE_VERSION
    return (
        tag,
        _sanitize_value(app_ver, DEFAULT_APP_VERSION),
        _sanitize_value(ide_ver, DEFAULT_IDE_VERSION),
    )


def fetch_latest_release(repo: str, token: str | None = None) -> dict[str, object]:
    url = f"https://api.github.com/repos/{_validate_repo(repo)}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "antigravity-fedora-site-builder",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        _HttpsOnlyRedirectHandler(),
    )
    with opener.open(req, timeout=20) as resp:
        data = resp.read(MAX_JSON_BYTES + 1)
    if len(data) > MAX_JSON_BYTES:
        raise ValueError("GitHub Releases API response exceeded size limit")
    parsed = json.loads(data.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Unexpected GitHub Releases API response payload")
    return parsed


def default_pages_url(repo: str) -> str:
    owner, name = _validate_repo(repo).split("/", 1)
    return f"https://{owner}.github.io/{name}"


def build_site(
    *,
    site_dir: Path,
    out_dir: Path,
    repo: str,
    pages_url: str,
    release_tag: str,
    app_version: str,
    ide_version: str,
) -> tuple[Path, str, str, str]:
    repo = _validate_repo(repo)
    pages_url = _validate_pages_url(pages_url)
    safe_tag = _sanitize_value(release_tag, DEFAULT_RELEASE_TAG)
    safe_app = _sanitize_value(app_version, DEFAULT_APP_VERSION)
    safe_ide = _sanitize_value(ide_version, DEFAULT_IDE_VERSION)

    template_path = site_dir / "index.html.in"
    if not template_path.is_file():
        raise FileNotFoundError(f"Missing template: {template_path}")

    replacements = {
        "@REPO@": html.escape(repo, quote=True),
        "@PAGES_URL@": html.escape(pages_url, quote=True),
        "@RELEASE_TAG@": html.escape(safe_tag, quote=True),
        "@APP_VERSION@": html.escape(safe_app, quote=True),
        "@IDE_VERSION@": html.escape(safe_ide, quote=True),
    }

    template_text = template_path.read_text(encoding="utf-8")
    unknown_tokens: set[str] = set()

    def _replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token in replacements:
            return replacements[token]
        unknown_tokens.add(token)
        return token

    rendered = _PLACEHOLDER_RE.sub(_replace, template_text)
    if unknown_tokens:
        raise ValueError(f"Unreplaced template placeholders: {sorted(unknown_tokens)}")

    if out_dir.is_symlink():
        raise ValueError(f"Refusing to remove symlink output directory: {out_dir}")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for item in ("styles.css", "app.js"):
        src = site_dir / item
        if not src.is_file():
            raise FileNotFoundError(f"Missing static asset: {src}")
        shutil.copy2(src, out_dir / item)

    assets_src = site_dir / "assets"
    if assets_src.is_dir():
        shutil.copytree(assets_src, out_dir / "assets")

    output_html = out_dir / "index.html"
    output_html.write_text(rendered, encoding="utf-8")
    return output_html, safe_tag, safe_app, safe_ide


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, default=Path("site"))
    parser.add_argument("--out-dir", type=Path, default=Path("_site"))
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--pages-url", default="")
    parser.add_argument("--release-tag", default=DEFAULT_RELEASE_TAG)
    parser.add_argument("--app-version", default=DEFAULT_APP_VERSION)
    parser.add_argument("--ide-version", default=DEFAULT_IDE_VERSION)
    parser.add_argument("--release-json", type=Path, default=None)
    parser.add_argument("--fetch-latest", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo = _validate_repo(args.repo)
    pages_url = args.pages_url or default_pages_url(repo)
    release_tag = args.release_tag
    app_version = args.app_version
    ide_version = args.ide_version

    if args.release_json is not None:
        payload = json.loads(args.release_json.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("release-json must contain a JSON object")
        release_tag, app_version, ide_version = parse_release_metadata(payload)
    elif args.fetch_latest:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
        try:
            payload = fetch_latest_release(repo, token=token)
            release_tag, app_version, ide_version = parse_release_metadata(payload)
        except (OSError, ValueError, urllib.error.URLError) as exc:
            print(f"warning: falling back to default release metadata: {exc}", file=sys.stderr)

    output_html, safe_tag, safe_app, safe_ide = build_site(
        site_dir=args.site_dir,
        out_dir=args.out_dir,
        repo=repo,
        pages_url=pages_url,
        release_tag=release_tag,
        app_version=app_version,
        ide_version=ide_version,
    )
    print(f"Built {output_html} (tag={safe_tag}, app={safe_app}, ide={safe_ide})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
