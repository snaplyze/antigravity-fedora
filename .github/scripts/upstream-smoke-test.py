#!/usr/bin/env python3
"""Read-only upstream smoke test for Antigravity Hub and IDE releases."""

from __future__ import annotations

import argparse
import concurrent.futures
import http.client
import importlib.machinery
import importlib.util
import io
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TextIO

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_PATH = REPO_ROOT / "antigravity-update"


def load_cli_module() -> Any:
    module_name = "antigravity_update_cli"
    loader = importlib.machinery.SourceFileLoader(module_name, str(CLI_PATH))
    spec = importlib.util.spec_from_loader(module_name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    loader.exec_module(module)
    return module


def probe_url_reachable(
    cli: Any,
    url: str,
    *,
    urlopen: Callable[..., Any] = urllib.request.urlopen,
    timeout: int = 30,
) -> int:
    # Some origins reject HEAD with 405; fall back to a 1-byte Range GET.
    try:
        with cli._open_url(url, urlopen=urlopen, timeout=timeout, method="HEAD") as resp:
            status = getattr(resp, "status", None)
            method = "HEAD"
    except cli.UpdaterError as exc:
        cause = exc.__cause__
        if not (isinstance(cause, urllib.error.HTTPError) and cause.code == 405):
            raise
        with cli._open_url(
            url,
            urlopen=urlopen,
            timeout=timeout,
            method="GET",
            extra_headers={"Range": "bytes=0-0"},
        ) as resp:
            status = getattr(resp, "status", None)
            try:
                resp.read(1)
            except (http.client.HTTPException, OSError) as read_exc:
                raise cli.UpdaterError(
                    f"Network error probing {url} via Range GET: {read_exc}"
                ) from read_exc
            method = "GET"

    if status not in (200, 206):
        raise cli.UpdaterError(f"Unexpected HTTP status {status} probing {url} via {method}")
    return status


def smoke_test_variant(
    cli: Any,
    variant: str,
    *,
    resolve_only: bool = False,
    urlopen: Callable[..., Any] = urllib.request.urlopen,
) -> str:
    releases = cli.resolve_upstream_for_machines(
        variant,
        ("x86_64", "aarch64"),
        urlopen=urlopen,
    )
    info_x64 = releases["x86_64"]
    info_arm64 = releases["aarch64"]

    if resolve_only:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            x64_future = pool.submit(probe_url_reachable, cli, info_x64.url, urlopen=urlopen)
            arm64_future = pool.submit(probe_url_reachable, cli, info_arm64.url, urlopen=urlopen)
            x64_status = x64_future.result()
            arm64_status = arm64_future.result()
        return (
            f"version={info_x64.version} x86_64=HTTP {x64_status} "
            f"aarch64=HTTP {arm64_status} (resolve-only)"
        )

    def _download_and_verify_x64() -> tuple[str, int]:
        with tempfile.TemporaryDirectory(prefix=f"antigravity-smoke-{variant}-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            archive_path = tmp_path / f"{variant}.tar.gz"
            extract_dir = tmp_path / "extract"

            digest = cli.download_and_verify(
                info_x64.url,
                archive_path,
                expected_sha256=info_x64.sha256,
                require_content_length=(info_x64.sha256 is None),
                urlopen=urlopen,
            )
            bundle_dir = cli.extract_tarball(archive_path, extract_dir)
            archive_path.unlink(missing_ok=True)
            binary_name = cli.VARIANTS[variant].binary_name
            binary_path = bundle_dir / binary_name
            if binary_path.is_symlink():
                raise cli.UpdaterError(
                    f"Extracted bundle for {variant} has symlinked binary {binary_name}"
                )
            if not binary_path.is_file():
                raise cli.UpdaterError(
                    f"Extracted bundle for {variant} is missing binary {binary_name}"
                )
            if not binary_path.resolve().is_relative_to(bundle_dir.resolve()):
                raise cli.UpdaterError(
                    f"Extracted bundle binary {binary_name} for {variant} escapes bundle directory"
                )
            icon_bytes = cli.extract_icon(variant, bundle_dir)
            return digest, len(icon_bytes)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        arm64_future = pool.submit(probe_url_reachable, cli, info_arm64.url, urlopen=urlopen)
        x64_future = pool.submit(_download_and_verify_x64)
        arm64_status = arm64_future.result()
        digest, icon_size = x64_future.result()

    return (
        f"version={info_x64.version} sha256={digest[:12]}... "
        f"icon={icon_size}B aarch64=HTTP {arm64_status}"
    )


def _run_variant(
    cli_mod: Any,
    variant: str,
    *,
    resolve_only: bool,
    urlopen: Callable[..., Any],
) -> tuple[bool, str]:
    buf = io.StringIO()
    try:
        detail = smoke_test_variant(
            cli_mod,
            variant,
            resolve_only=resolve_only,
            urlopen=urlopen,
        )
    except Exception as exc:
        print(f"[FAIL] {variant}: {exc}", file=buf)
        return False, buf.getvalue()
    print(f"[PASS] {variant}: {detail}", file=buf)
    return True, buf.getvalue()


def main(
    argv: Sequence[str] | None = None,
    *,
    urlopen: Callable[..., Any] = urllib.request.urlopen,
    out: TextIO | None = None,
    cli: Any | None = None,
) -> int:
    cli_mod = cli if cli is not None else load_cli_module()
    supported_variants = tuple(cli_mod.VARIANTS)
    parser = argparse.ArgumentParser(
        description="Read-only smoke test for Antigravity upstream endpoints and archives."
    )
    parser.add_argument(
        "--variant",
        choices=("all", *supported_variants),
        default="all",
        help="Variant to test (default: all)",
    )
    parser.add_argument(
        "--resolve-only",
        action="store_true",
        help="Only verify JSON resolution and tarball URL reachability without downloading archives",
    )
    args = parser.parse_args(argv)
    stream = out if out is not None else sys.stdout

    variants = list(supported_variants) if args.variant == "all" else [args.variant]
    if len(variants) <= 1:
        results = [
            _run_variant(
                cli_mod,
                variant,
                resolve_only=args.resolve_only,
                urlopen=urlopen,
            )
            for variant in variants
        ]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(2, len(variants))) as pool:
            futures = [
                pool.submit(
                    _run_variant,
                    cli_mod,
                    variant,
                    resolve_only=args.resolve_only,
                    urlopen=urlopen,
                )
                for variant in variants
            ]
            results = [future.result() for future in futures]

    failures = 0
    for ok, output in results:
        stream.write(output)
        if not ok:
            failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
