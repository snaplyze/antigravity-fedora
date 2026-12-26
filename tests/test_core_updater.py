"""Unit tests for the core antigravity-update CLI."""

from __future__ import annotations

import contextlib
import dataclasses
import email.message
import errno
import fcntl
import gzip
import hashlib
import http.client
import io
import json
import os
import re
import signal
import ssl
import stat
import struct
import tarfile
import threading
import unittest
import urllib.error
import urllib.request
import urllib.response
from pathlib import Path
from unittest import mock

if __package__:
    from .support import (
        FAKE_PNG,
        BaseUpdaterTestCase,
        DiskUsage,
        FakeResponse,
        build_asar,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        fake_completed,
        get_cached_parser,
        hub_routes,
        ide_routes,
        make_router,
        render_cli_help,
        seed_installed_variant,
        seed_running_pid,
    )
else:
    from support import (
        FAKE_PNG,
        BaseUpdaterTestCase,
        DiskUsage,
        FakeResponse,
        build_asar,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        fake_completed,
        get_cached_parser,
        hub_routes,
        ide_routes,
        make_router,
        render_cli_help,
        seed_installed_variant,
        seed_running_pid,
    )


def _parse_rendered_help_entries(help_text: str) -> list[tuple[str, str]]:
    """Parse rendered argparse `--help` argument/option entries into (header, description)."""
    entries: list[tuple[str, str]] = []
    in_section = False
    current_head: str | None = None
    current_desc: list[str] = []

    def flush() -> None:
        nonlocal current_head, current_desc
        if current_head is not None:
            entries.append((current_head, " ".join(current_desc).strip()))
            current_head = None
            current_desc = []

    for line in help_text.splitlines():
        if not line.strip():
            flush()
            continue
        if not line.startswith(" "):
            flush()
            in_section = line.endswith(":") and not line.startswith("usage:")
            continue
        if not in_section:
            continue
        if line.startswith("  ") and not line.startswith("   "):
            flush()
            parts = re.split(r"\s{2,}", line[2:], maxsplit=1)
            current_head = parts[0].strip()
            if len(parts) == 2 and parts[1].strip():
                current_desc.append(parts[1].strip())
        elif current_head is not None:
            current_desc.append(line.strip())
    flush()
    return entries


class _CountingStreamResponse:
    def __init__(
        self,
        chunks: list[bytes],
        headers: dict[str, str] | None = None,
    ) -> None:
        self._chunks = list(chunks)
        self.headers = {} if headers is None else dict(headers)
        self.reads = 0

    def read(self, _size: int = -1) -> bytes:
        self.reads += 1
        if not self._chunks:
            return b""
        return self._chunks.pop(0)

    def __enter__(self) -> _CountingStreamResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class TestUpstreamResolution(BaseUpdaterTestCase):
    def test_hub_dict_and_list_payloads_x86_64_and_aarch64(self) -> None:
        dict_body = json.dumps({"version": "2.36.0", "execution_id": "123456"}).encode()
        urlopen_x64, _ = make_router({cli.HUB_RELEASES_URL: (dict_body, None)})
        rel_x64 = cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen_x64)
        self.assertEqual(rel_x64.version, "2.36.0")
        self.assertEqual(
            rel_x64.url,
            f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-123456/linux-x64/Antigravity.tar.gz",
        )

        list_body = json.dumps(
            [
                {"version": "2.35.0", "execution_id": "111"},
                {"version": "2.37.1", "execution_id": "987654"},
            ]
        ).encode()
        urlopen_arm, _ = make_router({cli.HUB_RELEASES_URL: (list_body, None)})
        rel_arm = cli.resolve_upstream("app", machine="aarch64", urlopen=urlopen_arm)
        self.assertEqual(rel_arm.version, "2.37.1")
        self.assertEqual(
            rel_arm.url,
            f"{cli.HUB_DOWNLOAD_BASE}/2.37.1-987654/linux-arm/Antigravity.tar.gz",
        )

    def test_ide_arm64_preserves_linux_arm_and_percent_encodes_space(self) -> None:
        sha = "a" * 64
        ide_releases = json.dumps({"version": "2.9.0", "execution_id": "555"}).encode()
        ide_update = json.dumps(
            {
                "sha256hash": sha,
                "url": "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-arm/Antigravity IDE.tar.gz",
            }
        ).encode()
        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-arm64")
        urlopen, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_releases, None),
                api_url: (ide_update, None),
            }
        )
        rel = cli.resolve_upstream("ide", machine="aarch64", urlopen=urlopen)
        self.assertEqual(rel.version, "2.9.0")
        self.assertEqual(rel.sha256, sha)
        self.assertIn("/linux-arm/Antigravity%20IDE.tar.gz", rel.url)

    def test_invalid_payloads_and_unsupported_arch_fail_cleanly(self) -> None:
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream("app", machine="riscv64")

        bad_ver = json.dumps({"version": "2.36", "execution_id": "123"}).encode()
        urlopen, _ = make_router({cli.HUB_RELEASES_URL: (bad_ver, None)})
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen)

        bad_exec = json.dumps({"version": "2.36.0", "execution_id": "abc"}).encode()
        urlopen, _ = make_router({cli.HUB_RELEASES_URL: (bad_exec, None)})
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen)

        urlopen, _ = make_router({cli.HUB_RELEASES_URL: (b"{not-json", None)})
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen)

        ide_rel = json.dumps({"version": "2.9.0", "execution_id": "1"}).encode()
        ide_missing_sha = json.dumps(
            {"url": "https://example.com/Antigravity IDE.tar.gz"}
        ).encode()
        urlopen, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64"): (ide_missing_sha, None),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream("ide", machine="x86_64", urlopen=urlopen)

    def test_up_to_date_skips_download_unless_force(self) -> None:
        seed_installed_variant(self.paths, "app", "2.36.0", with_binary=False)

        routes, dl_url = hub_routes("2.36.0", "99")
        urlopen, seen = make_router(routes)

        out = io.StringIO()
        rc = cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            out=out,
            is_tty=False,
        )
        self.assertEqual(rc, 0)
        self.assertNotIn(dl_url, seen)

        rc_force = cli.install_or_update_variant(
            "app",
            self.paths,
            force=True,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            out=out,
            is_tty=False,
        )
        self.assertEqual(rc_force, 0)
        self.assertIn(dl_url, seen)

    def test_release_info_fields_and_version_key_removeprefix(self) -> None:
        self.assertEqual(
            tuple(f.name for f in dataclasses.fields(cli.ReleaseInfo)),
            ("version", "url", "sha256"),
        )
        self.assertEqual(cli.version_key("v2.9.0"), (2, 9, 0))
        self.assertEqual(cli.version_key("2.10.0"), (2, 10, 0))
        self.assertEqual(cli.version_key("v2.42.0.1"), (2, 42, 0, 1))
        self.assertGreater(cli.version_key("2.42.0.1"), cli.version_key("2.42.0"))
        self.assertGreater(cli.version_key("2.42.0"), cli.version_key("2.9.0"))
        with self.assertRaises(cli.UpdaterError):
            cli.version_key("vv2.9.0")
        with self.assertRaises(cli.UpdaterError):
            cli.version_key("2.42.0.1.2")

        # self_update also rejects double-v tag names
        target = self.root / "antigravity-update"
        target.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        bad_tag_json = json.dumps({"tag_name": "vv0.2.0", "assets": []}).encode()
        urlopen, _ = make_router({api_url: (bad_tag_json, None)})
        with self.assertRaises(cli.UpdaterError):
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen,
                out=io.StringIO(),
            )

    def test_hub_tie_breaks_same_version_by_numeric_execution_id(self) -> None:
        list_body = json.dumps(
            [
                {"version": "2.36.0", "execution_id": "100"},
                {"version": "2.36.0", "execution_id": "200"},
                {"version": "2.36.0", "execution_id": "99"},
            ]
        ).encode()
        urlopen, _ = make_router({cli.HUB_RELEASES_URL: (list_body, None)})
        rel = cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen)
        self.assertEqual(rel.version, "2.36.0")
        self.assertIn("/2.36.0-200/", rel.url)

        # Numeric tie-break: 100 > 99 (lexicographic string order would pick "99")
        list_body_2 = json.dumps(
            [
                {"version": "2.36.0", "execution_id": "99"},
                {"version": "2.36.0", "execution_id": "100"},
            ]
        ).encode()
        urlopen2, _ = make_router({cli.HUB_RELEASES_URL: (list_body_2, None)})
        rel2 = cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen2)
        self.assertIn("/2.36.0-100/", rel2.url)

    def test_ide_allows_missing_exec_id_ignores_product_version_and_validates_url_path(self) -> None:
        sha = "b" * 64
        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")

        # 1. Missing execution_id + VS Code productVersion="1.107.0" succeeds when URL path matches
        ide_rel_no_exec = json.dumps({"version": "2.9.0"}).encode()
        ide_api_ok = json.dumps(
            {
                "productVersion": "1.107.0",
                "sha256hash": sha,
                "url": (
                    "https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/"
                    "2.9.0-4671306730438656/linux-x64/Antigravity IDE.tar.gz"
                ),
            }
        ).encode()
        urlopen_ok, seen_ok = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel_no_exec, None),
                api_url: (ide_api_ok, None),
            }
        )
        rel = cli.resolve_upstream("ide", machine="x86_64", urlopen=urlopen_ok)
        self.assertEqual(rel.version, "2.9.0")
        self.assertEqual(rel.sha256, sha)
        self.assertIn("/2.9.0-4671306730438656/", rel.url)
        self.assertEqual(seen_ok, [cli.IDE_RELEASES_URL, api_url])

        # 2. Non-numeric execution_id is also allowed for IDE
        ide_rel_non_num = json.dumps({"version": "2.9.0", "execution_id": "release-abc"}).encode()
        urlopen_nn, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel_non_num, None),
                api_url: (ide_api_ok, None),
            }
        )
        self.assertEqual(cli.resolve_upstream("ide", machine="x86_64", urlopen=urlopen_nn).version, "2.9.0")

        # 3. Mismatch between IDE_RELEASES_URL (2.10.0) and download URL path (2.9.0-...) raises UpdaterError
        ide_rel_210 = json.dumps({"version": "2.10.0"}).encode()
        urlopen_mismatch, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel_210, None),
                api_url: (ide_api_ok, None),
            }
        )
        with self.assertRaises(cli.UpdaterError) as ctx:
            cli.resolve_upstream("ide", machine="x86_64", urlopen=urlopen_mismatch)
        self.assertIn("mismatch", str(ctx.exception).lower())

        # 4. Custom/mock URL with no semantic version in path (even with IPv4 host) does not fail
        ide_api_no_ver = json.dumps(
            {
                "productVersion": "1.107.0",
                "sha256hash": sha,
                "url": "https://10.0.0.1/Antigravity IDE.tar.gz",
            }
        ).encode()
        urlopen_nv, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel_210, None),
                api_url: (ide_api_no_ver, None),
            }
        )
        rel_nv = cli.resolve_upstream("ide", machine="x86_64", urlopen=urlopen_nv)
        self.assertEqual(rel_nv.version, "2.10.0")
        self.assertEqual(rel_nv.url, "https://10.0.0.1/Antigravity%20IDE.tar.gz")

        # 5. include_download=False skips IDE_UPDATE_API_TMPL completely
        urlopen_meta, seen_meta = make_router({cli.IDE_RELEASES_URL: (ide_rel_no_exec, None)})
        rel_meta = cli.resolve_upstream(
            "ide", machine="x86_64", urlopen=urlopen_meta, include_download=False
        )
        self.assertEqual(rel_meta, cli.ReleaseInfo(version="2.9.0", url="", sha256=None))
        self.assertEqual(seen_meta, [cli.IDE_RELEASES_URL])

    def test_resolve_custom_url_ignores_ipv4_host_and_parses_path_version(self) -> None:
        rel_ip = cli.resolve_custom_url("app", "https://10.0.0.1/Antigravity.tar.gz")
        self.assertEqual(rel_ip.version, "custom")
        self.assertEqual(rel_ip.url, "https://10.0.0.1/Antigravity.tar.gz")

        rel_path = cli.resolve_custom_url(
            "app", "https://10.0.0.1/builds/2.36.0/Antigravity.tar.gz"
        )
        self.assertEqual(rel_path.version, "2.36.0")

        rel_query = cli.resolve_custom_url(
            "ide", "https://example.com/Antigravity IDE.tar.gz?version=1.2.3"
        )
        self.assertEqual(rel_query.version, "custom")
        self.assertEqual(rel_query.url, "https://example.com/Antigravity%20IDE.tar.gz?version=1.2.3")

    def test_is_update_available_comparisons(self) -> None:
        self.assertTrue(cli.is_update_available(None, "2.9.0"))
        self.assertTrue(cli.is_update_available("2.8.0", "2.9.0"))
        self.assertTrue(cli.is_update_available("2.9.0", "2.10.0"))
        self.assertFalse(cli.is_update_available("2.9.0", "2.9.0"))
        self.assertFalse(cli.is_update_available("2.10.0", "2.9.0"))
        self.assertFalse(cli.is_update_available("custom", "2.9.0"))
        self.assertFalse(cli.is_update_available("dev-snapshot", "2.9.0"))

    def test_ide_downgrade_requires_force_and_skips_lazy_api(self) -> None:
        seed_installed_variant(self.paths, "ide", "2.10.0", with_binary=False)
        routes, dl_url = ide_routes("2.9.0", exec_id=None)
        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        urlopen, seen = make_router(routes)

        # Installed 2.10.0 vs upstream 2.9.0 -> no silent downgrade and no IDE API call
        out_newer = io.StringIO()
        rc, completed = cli._install_or_update_variant(
            "ide",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=out_newer,
        )
        self.assertEqual((rc, completed), (0, False))
        self.assertIn("--force", out_newer.getvalue())
        self.assertEqual(seen, [cli.IDE_RELEASES_URL])
        self.assertEqual(cli.get_installed_version("ide", self.paths)[0], "2.10.0")

        # --force allows explicit downgrade and calls IDE_UPDATE_API_TMPL
        seen.clear()
        rc_force, completed_force = cli._install_or_update_variant(
            "ide",
            self.paths,
            force=True,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual((rc_force, completed_force), (0, True))
        self.assertEqual(seen, [cli.IDE_RELEASES_URL, api_url, dl_url])
        self.assertEqual(cli.get_installed_version("ide", self.paths)[0], "2.9.0")

    def test_ide_up_to_date_and_custom_skip_lazy_api(self) -> None:
        routes, _ = ide_routes("2.9.0", exec_id=None)

        # Up-to-date IDE (2.9.0 == 2.9.0) skips IDE_UPDATE_API_TMPL
        ver_dir = seed_installed_variant(self.paths, "ide", "2.9.0", with_binary=False)
        urlopen, seen = make_router(routes)
        rc_same, completed_same = cli._install_or_update_variant(
            "ide",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual((rc_same, completed_same), (0, True))
        self.assertEqual(seen, [cli.IDE_RELEASES_URL])

        # Custom build is never overwritten without --force
        (ver_dir / "version.txt").write_text("custom\n", encoding="utf-8")
        seen.clear()
        out_custom = io.StringIO()
        rc_custom, completed_custom = cli._install_or_update_variant(
            "ide",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=out_custom,
        )
        self.assertEqual((rc_custom, completed_custom), (0, False))
        self.assertIn("--force", out_custom.getvalue())
        self.assertEqual(seen, [cli.IDE_RELEASES_URL])

    def test_ide_deferred_running_skips_lazy_api_while_dry_run_validates_api(self) -> None:
        seed_installed_variant(self.paths, "ide", "2.8.0", with_binary=True)
        seed_running_pid(self.proc_root, self.paths, "ide", 7171, version="2.8.0")
        routes, dl_url = ide_routes("2.9.0", exec_id=None)
        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        urlopen, seen = make_router(routes)

        # Deferred running-process IDE update skips IDE_UPDATE_API_TMPL
        rc_defer, completed_defer = cli._install_or_update_variant(
            "ide",
            self.paths,
            defer_if_running=True,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            out=io.StringIO(),
        )
        self.assertEqual((rc_defer, completed_defer), (0, False))
        self.assertEqual(seen, [cli.IDE_RELEASES_URL])
        self.assertNotIn(api_url, seen)

        # --dry-run on a planned IDE update STILL validates IDE_UPDATE_API_TMPL
        seen.clear()
        out_dry = io.StringIO()
        rc_dry, completed_dry = cli._install_or_update_variant(
            "ide",
            self.paths,
            dry_run=True,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=out_dry,
        )
        self.assertEqual((rc_dry, completed_dry), (0, True))
        self.assertEqual(seen, [cli.IDE_RELEASES_URL, api_url])
        self.assertIn(dl_url, out_dry.getvalue())

    def test_extract_release_record_and_ide_api_error_branches(self) -> None:
        with self.assertRaises(cli.UpdaterError):
            cli.normalize_variant("bogus")

        bad_payloads = (
            ("non_dict_list", [1, "bad"]),
            ("empty_list", []),
            ("list_non_str_version", [{"version": 123, "execution_id": "1"}]),
            ("list_no_valid_entries", [{"version": "invalid", "execution_id": "1"}]),
            ("list_missing_exec_id", [{"version": "2.36.0", "execution_id": "bad"}]),
            ("unexpected_type", 42),
        )
        for label, payload in bad_payloads:
            with self.subTest(payload=label), self.assertRaises(cli.UpdaterError):
                cli._extract_release_record(payload, "https://example.com/releases")

        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        bad_ide_apis = (
            ("non_dict", json.dumps(["not-a-dict"]).encode()),
            ("missing_url", json.dumps({"sha256hash": "a" * 64}).encode()),
        )
        for label, body in bad_ide_apis:
            with self.subTest(ide_api=label):
                urlopen, _ = make_router({api_url: (body, None)})
                with self.assertRaises(cli.UpdaterError):
                    cli._resolve_ide_download("2.9.0", "linux-x64", urlopen=urlopen)

        with self.assertRaises(cli.UpdaterError):
            cli._ensure_release_download("app", cli.ReleaseInfo(version="2.36.0", url=""))

    def test_install_custom_url_versioned_and_versionless(self) -> None:
        tarball = build_hub_tarball()
        versioned_url = "https://example.com/builds/2.36.0/Antigravity.tar.gz"
        versionless_url = "https://example.com/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                versioned_url: (tarball, {"Content-Length": str(len(tarball))}),
                versionless_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        rc1 = cli.main(
            ["install", "--mode", "app", "--url", versioned_url, "--no-timer"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertEqual(rc1, 0)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")

        rc2 = cli.main(
            ["install", "--mode", "app", "--url", versionless_url, "--no-timer"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertEqual(rc2, 0)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "custom")


class TestDownloadIntegrityAndStaging(BaseUpdaterTestCase):
    def test_hub_missing_content_length_truncated_and_corrupt_gzip(self) -> None:
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "10"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-10/linux-x64/Antigravity.tar.gz"

        # Missing Content-Length
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (b"payload", {}),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

        # Truncated stream
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (b"short", {"Content-Length": "999"}),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

        # Corrupt gzip
        corrupt = b"not-a-valid-gzip-stream"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (corrupt, {"Content-Length": str(len(corrupt))}),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_extract_tarball_corrupt_gzip_and_crc_failure_raises_updater_error(self) -> None:
        # 1. Empty / non-gzip archive fails cleanly without invoking external tar
        archive = self.root / "dummy.tar.gz"
        archive.write_bytes(b"not-a-gzip-stream")
        with (
            mock.patch.object(
                cli.subprocess, "run", side_effect=AssertionError("extract_tarball must not spawn tar")
            ),
            self.assertRaises(cli.UpdaterError),
        ):
            cli.extract_tarball(archive, self.root / "extract-corrupt")

        # 2. Valid gzip header with flipped bit in payload fails gzip CRC32 trailer validation
        crc_path = self.root / "bad-crc.tar.gz"
        with tarfile.open(crc_path, mode="w:gz") as tf:
            data = os.urandom(128 * 1024)
            info = tarfile.TarInfo("Antigravity/antigravity")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        raw = bytearray(crc_path.read_bytes())
        raw[1000] ^= 0xFF
        raw[1001] ^= 0xFF
        crc_path.write_bytes(raw)
        with self.assertRaises(cli.UpdaterError):
            cli.extract_tarball(crc_path, self.root / "extract-crc")

    def test_extract_tarball_security_hardening_and_safe_symlinks(self) -> None:
        def _write_tar(name: str, builder: object, *, tar_format: int = tarfile.PAX_FORMAT) -> Path:
            path = self.root / name
            with tarfile.open(path, mode="w:gz", format=tar_format) as tf:
                builder(tf)
            return path

        def _add_file(
            tf: tarfile.TarFile,
            member: str,
            data: bytes = b"ok",
            mode: int = 0o644,
            *,
            pax_path: str | None = None,
        ) -> None:
            info = tarfile.TarInfo(member)
            info.size = len(data)
            info.mode = mode
            if pax_path is not None:
                info.pax_headers = {"path": pax_path}
            tf.addfile(info, io.BytesIO(data))

        def _add_dir(tf: tarfile.TarFile, member: str, mode: int = 0o755) -> None:
            info = tarfile.TarInfo(member)
            info.type = tarfile.DIRTYPE
            info.mode = mode
            tf.addfile(info)

        def _add_symlink(tf: tarfile.TarFile, member: str, target: str) -> None:
            info = tarfile.TarInfo(member)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tf.addfile(info)

        def _add_hardlink(tf: tarfile.TarFile, member: str, target: str) -> None:
            info = tarfile.TarInfo(member)
            info.type = tarfile.LNKTYPE
            info.linkname = target
            tf.addfile(info)

        # 1. Valid archive with benign "./" root, SUID/world-writable bits stripped,
        #    internal relative symlinks, and internal hardlink succeeds safely.
        valid_tar = _write_tar(
            "valid-safe.tar.gz",
            lambda tf: (
                _add_dir(tf, "./", 0o777),
                _add_dir(tf, "./Antigravity/", 0o2777),
                _add_dir(tf, "Antigravity/lib", 0o555),
                _add_file(tf, "Antigravity/antigravity", b"#!/bin/sh\n", 0o4777),
                _add_file(tf, "Antigravity/lib/libfoo.so.1", b"ELF", 0o666),
                _add_symlink(tf, "Antigravity/lib/libfoo.so", "libfoo.so.1"),
                _add_symlink(tf, "Antigravity/bin/antigravity", "../antigravity"),
                _add_hardlink(tf, "Antigravity/antigravity-hl", "Antigravity/antigravity"),
            ),
        )
        extracted = cli.extract_tarball(valid_tar, self.root / "extract-valid")
        self.assertEqual(extracted.name, "Antigravity")
        self.assertEqual(stat.S_IMODE(extracted.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((extracted / "lib").stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((extracted / "antigravity").stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((extracted / "lib" / "libfoo.so.1").stat().st_mode), 0o644)
        self.assertEqual(os.readlink(extracted / "lib" / "libfoo.so"), "libfoo.so.1")
        self.assertEqual(os.readlink(extracted / "bin" / "antigravity"), "../antigravity")
        self.assertEqual(
            (extracted / "antigravity-hl").stat().st_ino,
            (extracted / "antigravity").stat().st_ino,
        )

        # 2. Unsafe archive cases must all fail with UpdaterError
        def _fifo_tar(tf: tarfile.TarFile) -> None:
            info = tarfile.TarInfo("Antigravity/pipe")
            info.type = tarfile.FIFOTYPE
            tf.addfile(info)

        def _chr_tar(tf: tarfile.TarFile) -> None:
            info = tarfile.TarInfo("Antigravity/devnull")
            info.type = tarfile.CHRTYPE
            tf.addfile(info)

        unsafe_builders = (
            ("absolute_path", lambda tf: _add_file(tf, "/etc/passwd")),
            ("dotdot_path", lambda tf: _add_file(tf, "Antigravity/../../evil")),
            (
                "nul_in_name",
                lambda tf: _add_file(tf, "Antigravity/safe", pax_path="Antigravity/bad\x00name"),
            ),
            ("escaping_symlink", lambda tf: _add_symlink(tf, "Antigravity/esc", "../../outside")),
            ("absolute_symlink", lambda tf: _add_symlink(tf, "Antigravity/abs", "/etc/passwd")),
            ("top_escape_symlink", lambda tf: _add_symlink(tf, "Antigravity/up", "..")),
            (
                "chained_escaping_symlink",
                lambda tf: (
                    _add_symlink(tf, "Antigravity/a/b/link1", "../.."),
                    _add_symlink(tf, "Antigravity/a/b/c/link2", "../link1/../../outside"),
                ),
            ),
            (
                "symlink_parent_traversal",
                lambda tf: (
                    _add_dir(tf, "Antigravity/real"),
                    _add_symlink(tf, "Antigravity/sub", "real"),
                    _add_file(tf, "Antigravity/sub/pwn.txt"),
                ),
            ),
            ("escaping_hardlink", lambda tf: _add_hardlink(tf, "Antigravity/hl", "../outside")),
            ("absolute_hardlink", lambda tf: _add_hardlink(tf, "Antigravity/hl", "/etc/passwd")),
            (
                "hardlink_to_symlink",
                lambda tf: (
                    _add_file(tf, "Antigravity/f"),
                    _add_symlink(tf, "Antigravity/s", "f"),
                    _add_hardlink(tf, "Antigravity/hl", "Antigravity/s"),
                ),
            ),
            ("fifo_node", _fifo_tar),
            ("chr_node", _chr_tar),
            (
                "file_over_dangling_symlink",
                lambda tf: (
                    _add_symlink(tf, "Antigravity/s", "nonexistent"),
                    _add_file(tf, "Antigravity/s", b"pwn"),
                ),
            ),
            (
                "file_over_dir",
                lambda tf: (
                    _add_dir(tf, "Antigravity/sub"),
                    _add_file(tf, "Antigravity/sub", b"pwn"),
                ),
            ),
            (
                "top_level_symlink",
                lambda tf: _add_symlink(tf, "Antigravity", "target"),
            ),
        )
        for label, builder in unsafe_builders:
            with self.subTest(unsafe_tar=label):
                tar_path = _write_tar(f"unsafe-{label}.tar.gz", builder)
                with self.assertRaises(cli.UpdaterError):
                    cli.extract_tarball(tar_path, self.root / f"extract-unsafe-{label}")

        # 3. Zip-bomb / decompressed size cap (upfront member.size check AND streaming byte check)
        bomb_tar = _write_tar(
            "bomb-size.tar.gz",
            lambda tf: _add_file(tf, "Antigravity/big.bin", b"\x00" * 4096),
        )
        with self.assertRaises(cli.UpdaterError) as size_ctx:
            cli.extract_tarball(bomb_tar, self.root / "extract-bomb-size", max_extracted_bytes=1024)
        self.assertIn("maximum allowed size", str(size_ctx.exception))

        # Streaming cap catches a lying header where extractfile yields more bytes than member.size
        lie_tar = _write_tar(
            "bomb-lie.tar.gz",
            lambda tf: _add_file(tf, "Antigravity/small.bin", b"A" * 16),
        )
        with (
            mock.patch.object(
                tarfile.TarFile, "extractfile", return_value=io.BytesIO(b"A" * 2048)
            ),
            self.assertRaises(cli.UpdaterError) as lie_ctx,
        ):
            cli.extract_tarball(lie_tar, self.root / "extract-bomb-lie", max_extracted_bytes=1024)
        self.assertIn("maximum allowed size", str(lie_ctx.exception))

        # 4. Member-count bomb cap (small max_members)
        members_tar = _write_tar(
            "bomb-members.tar.gz",
            lambda tf: [_add_file(tf, f"Antigravity/f{i}.txt", b"x") for i in range(12)],
        )
        with self.assertRaises(cli.UpdaterError) as mem_ctx:
            cli.extract_tarball(members_tar, self.root / "extract-bomb-members", max_members=10)
        self.assertIn("maximum member count", str(mem_ctx.exception))

    def test_install_rejects_symlinked_binary_and_replaces_preexisting_version_txt_symlink(
        self,
    ) -> None:
        # 1. Symlinked binary in extracted archive fails install cleanly without mutating current
        asar_bytes = build_asar({"icon.png": {"size": len(FAKE_PNG), "offset": "0"}}, FAKE_PNG)
        buf_sym_bin = io.BytesIO()
        with tarfile.open(fileobj=buf_sym_bin, mode="w:gz") as tf:
            real_bin = b"#!/bin/sh\necho real\n"
            info_real = tarfile.TarInfo("Antigravity/real-bin")
            info_real.size = len(real_bin)
            info_real.mode = 0o755
            tf.addfile(info_real, io.BytesIO(real_bin))

            sym_bin = tarfile.TarInfo("Antigravity/antigravity")
            sym_bin.type = tarfile.SYMTYPE
            sym_bin.linkname = "real-bin"
            tf.addfile(sym_bin)

            asar_info = tarfile.TarInfo("Antigravity/resources/app.asar")
            asar_info.size = len(asar_bytes)
            asar_info.mode = 0o644
            tf.addfile(asar_info, io.BytesIO(asar_bytes))

        bad_routes, _ = hub_routes("2.36.0", "1", tarball=buf_sym_bin.getvalue())
        urlopen_bad, _ = make_router(bad_routes)
        with self.assertRaises(cli.UpdaterError) as bin_ctx:
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_bad,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertIn("symlinked binary", str(bin_ctx.exception))
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

        # 2. Pre-existing symlink version.txt inside archive is safely unlinked (not followed)
        buf_sym_ver = io.BytesIO()
        with tarfile.open(fileobj=buf_sym_ver, mode="w:gz") as tf:
            bin_data = b"#!/bin/sh\necho ok\n"
            info_bin = tarfile.TarInfo("Antigravity/antigravity")
            info_bin.size = len(bin_data)
            info_bin.mode = 0o755
            tf.addfile(info_bin, io.BytesIO(bin_data))

            target_data = b"untouched-target\n"
            info_tgt = tarfile.TarInfo("Antigravity/target.txt")
            info_tgt.size = len(target_data)
            info_tgt.mode = 0o644
            tf.addfile(info_tgt, io.BytesIO(target_data))

            sym_ver = tarfile.TarInfo("Antigravity/version.txt")
            sym_ver.type = tarfile.SYMTYPE
            sym_ver.linkname = "target.txt"
            tf.addfile(sym_ver)

            asar_info = tarfile.TarInfo("Antigravity/resources/app.asar")
            asar_info.size = len(asar_bytes)
            asar_info.mode = 0o644
            tf.addfile(asar_info, io.BytesIO(asar_bytes))

        ok_routes, _ = hub_routes("2.36.0", "2", tarball=buf_sym_ver.getvalue())
        urlopen_ok, _ = make_router(ok_routes)
        rc = cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen_ok,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        installed_dir = self.paths.versions_dir("app") / "2.36.0"
        self.assertFalse((installed_dir / "version.txt").is_symlink())
        self.assertEqual((installed_dir / "version.txt").read_text(encoding="utf-8"), "2.36.0\n")
        self.assertEqual((installed_dir / "target.txt").read_bytes(), target_data)

        # 3. Pre-existing directory named version.txt/ inside archive is safely replaced
        buf_dir_ver = io.BytesIO()
        with tarfile.open(fileobj=buf_dir_ver, mode="w:gz") as tf:
            bin_data = b"#!/bin/sh\necho ok\n"
            info_bin = tarfile.TarInfo("Antigravity/antigravity")
            info_bin.size = len(bin_data)
            info_bin.mode = 0o755
            tf.addfile(info_bin, io.BytesIO(bin_data))

            ver_dir_child = tarfile.TarInfo("Antigravity/version.txt/nested.txt")
            ver_dir_child.size = 1
            ver_dir_child.mode = 0o644
            tf.addfile(ver_dir_child, io.BytesIO(b"x"))

            asar_info = tarfile.TarInfo("Antigravity/resources/app.asar")
            asar_info.size = len(asar_bytes)
            asar_info.mode = 0o644
            tf.addfile(asar_info, io.BytesIO(asar_bytes))

        dir_routes, _ = hub_routes("2.37.0", "3", tarball=buf_dir_ver.getvalue())
        urlopen_dir, _ = make_router(dir_routes)
        rc_dir = cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen_dir,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual(rc_dir, 0)
        installed_dir_37 = self.paths.versions_dir("app") / "2.37.0"
        self.assertTrue((installed_dir_37 / "version.txt").is_file())
        self.assertEqual((installed_dir_37 / "version.txt").read_text(encoding="utf-8"), "2.37.0\n")

    def test_extract_tarball_rejects_pax_bomb_stacked_pax_recursion_and_excess_trailing(self) -> None:
        # 1. Oversized 2 MiB XHDTYPE PAX header (with valid following member) fails under PRODUCTION defaults
        pax_bomb = self.root / "pax-bomb.tar.gz"
        with gzip.open(pax_bomb, "wb") as gz:
            ti = tarfile.TarInfo("PaxHeader/x")
            ti.type = tarfile.XHDTYPE
            ti.size = 2 * 1024 * 1024
            gz.write(ti.tobuf(tarfile.PAX_FORMAT))
            gz.write(b"\x00" * (2 * 1024 * 1024))
            d = tarfile.TarInfo("Antigravity")
            d.type = tarfile.DIRTYPE
            gz.write(d.tobuf(tarfile.PAX_FORMAT))
            f = tarfile.TarInfo("Antigravity/antigravity")
            f.size = 4
            gz.write(f.tobuf(tarfile.PAX_FORMAT))
            gz.write(b"bin\n" + b"\x00" * 508)
            gz.write(b"\x00" * 1024)
        with self.assertRaises(cli.UpdaterError) as ctx_pax:
            cli.extract_tarball(pax_bomb, self.root / "out-pax-bomb")
        self.assertIn("PAX header exceeds maximum allowed size", str(ctx_pax.exception))

        # 2. Oversized 2 MiB GNUTYPE_LONGNAME header fails under PRODUCTION defaults
        gnu_bomb = self.root / "gnulong-bomb.tar.gz"
        with gzip.open(gnu_bomb, "wb") as gz:
            ti = tarfile.TarInfo("././@LongLink")
            ti.type = tarfile.GNUTYPE_LONGNAME
            ti.size = 2 * 1024 * 1024
            gz.write(ti.tobuf(tarfile.GNU_FORMAT))
            gz.write(b"a" * (2 * 1024 * 1024))
            gz.write(b"\x00" * 1024)
        with self.assertRaises(cli.UpdaterError) as ctx_gnu:
            cli.extract_tarball(gnu_bomb, self.root / "out-gnu-bomb")
        self.assertIn("GNU long header exceeds maximum allowed size", str(ctx_gnu.exception))

        # 3. Cumulative stacked PAX headers (3 x 512 KiB = 1.5 MiB for 1 member) fail per-member metadata cap
        cum_pax = self.root / "cum-pax.tar.gz"
        with gzip.open(cum_pax, "wb") as gz:
            rec = b"13 comment=a\n"
            payload_512k = rec * (512 * 1024 // len(rec))
            pad = (-len(payload_512k)) % 512
            ti = tarfile.TarInfo("PaxHeader/c")
            ti.type = tarfile.XHDTYPE
            ti.size = len(payload_512k)
            ti_buf = ti.tobuf(tarfile.PAX_FORMAT)
            for _ in range(3):
                gz.write(ti_buf)
                gz.write(payload_512k)
                if pad:
                    gz.write(b"\x00" * pad)
            gz.write(b"\x00" * 1024)
        with self.assertRaises(cli.UpdaterError) as ctx_cum:
            cli.extract_tarball(cum_pax, self.root / "out-cum-pax")
        self.assertIn("metadata exceeds maximum allowed size", str(ctx_cum.exception))

        # 4. Stacked XHDTYPE headers hitting Python recursion limit wrap RecursionError in UpdaterError
        stacked_pax = self.root / "stacked-pax.tar.gz"
        with gzip.open(stacked_pax, "wb") as gz:
            hdr_ti = tarfile.TarInfo("PaxHeader/r")
            hdr_ti.type = tarfile.XHDTYPE
            hdr_ti.size = 0
            hdr_buf = hdr_ti.tobuf(tarfile.PAX_FORMAT)
            for _ in range(1200):
                gz.write(hdr_buf)
            gz.write(b"\x00" * 1024)
        with self.assertRaises(cli.UpdaterError):
            cli.extract_tarball(stacked_pax, self.root / "out-stacked-pax")

        # 5. Truncated GNUTYPE_SPARSE header raises UpdaterError (never uncaught IndexError)
        sparse_tgz = self.root / "truncated-sparse.tar.gz"
        raw_hdr = bytearray(512)
        raw_hdr[0:12] = b"Antigravity\x00"
        raw_hdr[100:108] = b"0000644\x00"
        raw_hdr[108:116] = b"0000000\x00"
        raw_hdr[116:124] = b"0000000\x00"
        raw_hdr[124:136] = b"00000000000\x00"
        raw_hdr[136:148] = b"00000000000\x00"
        raw_hdr[148:156] = b"        "
        raw_hdr[156:157] = tarfile.GNUTYPE_SPARSE
        raw_hdr[257:265] = b"ustar  \x00"
        raw_hdr[482] = 1  # isextended = 1
        chksum = sum(raw_hdr)
        raw_hdr[148:156] = f"{chksum:06o}\x00 ".encode("ascii")
        with gzip.open(sparse_tgz, "wb") as gz:
            gz.write(raw_hdr)
        with self.assertRaises(cli.UpdaterError) as ctx_sparse:
            cli.extract_tarball(sparse_tgz, self.root / "out-sparse")
        self.assertIn("sparse tar member", str(ctx_sparse.exception))

        # 5b. Empty-map PAX sparse 1.0 header raises UpdaterError (issparse() == True, sparse == [])
        pax_sparse_tgz = self.root / "pax-empty-sparse.tar.gz"
        raw_tar = io.BytesIO()
        with tarfile.open(fileobj=raw_tar, mode="w", format=tarfile.PAX_FORMAT) as tf:
            ti = tarfile.TarInfo("app/placeholder")
            ti.size = 512
            ti.pax_headers = {
                "GNU.sparse.major": "1",
                "GNU.sparse.minor": "0",
                "GNU.sparse.name": "app/Antigravity",
                "GNU.sparse.realsize": "16",
            }
            payload = b"0\n".ljust(512, b"\x00")
            tf.addfile(ti, io.BytesIO(payload))
        with gzip.open(pax_sparse_tgz, "wb") as gz:
            gz.write(raw_tar.getvalue())
        with self.assertRaises(cli.UpdaterError) as ctx_pax_sparse:
            cli.extract_tarball(pax_sparse_tgz, self.root / "out-pax-sparse")
        self.assertIn("sparse tar member", str(ctx_pax_sparse.exception))

        # 5c. _read_bounded_file, FileLock, and download_and_verify refuse symlinks (O_NOFOLLOW)
        real_file = self.root / "real-target"
        real_file.write_bytes(b"data")
        sym_read = self.root / "sym-read"
        sym_read.symlink_to(real_file)
        with self.assertRaises(cli.UpdaterError):
            cli._read_bounded_file(sym_read, 1024, "test file")

        # Directory passed to _read_bounded_file raises UpdaterError and does not leak fd
        dir_read = self.root / "dir-read"
        dir_read.mkdir()
        fds_before = set(os.listdir("/proc/self/fd"))
        with self.assertRaises(cli.UpdaterError):
            cli._read_bounded_file(dir_read, 1024, "test dir")
        self.assertEqual(set(os.listdir("/proc/self/fd")), fds_before)

        # Failed os.fdopen in download_and_verify closes raw fd without leaking
        sym_url = "https://example.test/archive.tar.gz"
        sym_opener, _ = make_router({sym_url: (b"abc", {"Content-Length": "3"})})
        fdopen_dest = self.root / "fdopen-dest"
        fds_dl_before = set(os.listdir("/proc/self/fd"))
        with (
            mock.patch.object(cli.os, "fdopen", side_effect=OSError("fdopen failed")),
            self.assertRaises(cli.UpdaterError),
        ):
            cli.download_and_verify(sym_url, fdopen_dest, urlopen=sym_opener)
        self.assertEqual(set(os.listdir("/proc/self/fd")), fds_dl_before)

        sym_lock = self.root / "sym-lock"
        sym_lock.symlink_to(real_file)
        with self.assertRaises(cli.UpdaterError), cli.FileLock(sym_lock):
            pass

        sym_dest = self.root / "sym-dest"
        sym_dest.symlink_to(real_file)
        with self.assertRaises(cli.UpdaterError):
            cli.download_and_verify(sym_url, sym_dest, urlopen=sym_opener)
        self.assertEqual(real_file.read_bytes(), b"data")

        # 6. Backward seek on _BoundedTarStream is rejected
        bstream = cli._BoundedTarStream(
            io.BytesIO(b"0123456789"),
            max_stream_bytes=1024,
            max_member_meta_bytes=1024,
            max_total_meta_bytes=1024,
            archive_name="sample.tar.gz",
        )
        self.assertEqual(bstream.read(5), b"01234")
        with self.assertRaises(cli.UpdaterError) as ctx_seek:
            bstream.seek(0)
        self.assertIn("backward seek", str(ctx_seek.exception))

        # 7. Excessive trailing data (> MAX_TAR_TRAILING_BYTES) after tar EOF raises UpdaterError
        trailing_tgz = self.root / "excess-trailing.tar.gz"
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:") as tf:
            d = tarfile.TarInfo("Antigravity")
            d.type = tarfile.DIRTYPE
            tf.addfile(d)
            f = tarfile.TarInfo("Antigravity/antigravity")
            f.size = 4
            tf.addfile(f, io.BytesIO(b"bin\n"))
        with gzip.open(trailing_tgz, "wb") as gz:
            gz.write(buf.getvalue())
            gz.write(b"\x00" * (cli.MAX_TAR_TRAILING_BYTES + 4096))
        with self.assertRaises(cli.UpdaterError) as ctx_trail:
            cli.extract_tarball(trailing_tgz, self.root / "out-excess-trailing")
        self.assertIn("excessive trailing data", str(ctx_trail.exception))

    def test_download_invalid_content_length_and_multi_chunk_over_64kib(self) -> None:
        # 1. _read_bounded ignores non-numeric Content-Length and still reads valid JSON
        urlopen_cl, _ = make_router(
            {"https://example.com/meta": (b'{"ok": true}', {"Content-Length": "not-a-number"})}
        )
        self.assertEqual(
            cli.http_get_json("https://example.com/meta", urlopen=urlopen_cl),
            {"ok": True},
        )

        # 2. download_and_verify rejects non-numeric, zero, and negative Content-Length
        url = "https://example.com/pkg.tar.gz"
        for bad_cl in ("abc", "0", "-5"):
            with self.subTest(content_length=bad_cl):
                urlopen_bad, _ = make_router({url: (b"data", {"Content-Length": bad_cl})})
                with self.assertRaises(cli.UpdaterError):
                    cli.download_and_verify(
                        url, self.root / f"bad-{bad_cl}.bin", urlopen=urlopen_bad
                    )

        # 3. Multi-chunk download > DOWNLOAD_CHUNK_SIZE (64 KiB) streams across multiple reads
        big_payload = (b"0123456789abcdef" * 4096) * 2 + b"tail-bytes"  # > 128 KiB
        self.assertGreater(len(big_payload), cli.DOWNLOAD_CHUNK_SIZE * 2)
        expected_sha = hashlib.sha256(big_payload).hexdigest()
        urlopen_big, _ = make_router(
            {url: (big_payload, {"Content-Length": str(len(big_payload))})}
        )
        dest = self.root / "big.bin"
        digest = cli.download_and_verify(url, dest, expected_sha256=expected_sha, urlopen=urlopen_big)
        self.assertEqual(digest, expected_sha)
        self.assertEqual(dest.read_bytes(), big_payload)

    def test_extract_tarball_flat_archive_multi_root_and_missing_binary(self) -> None:
        # 1. Flat tarball with no top-level directory fails cleanly
        flat_path = self.root / "flat.tar.gz"
        with tarfile.open(flat_path, mode="w:gz") as tf:
            data = b"just a file"
            info = tarfile.TarInfo("lonely.txt")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        with self.assertRaises(cli.UpdaterError) as flat_ctx:
            cli.extract_tarball(flat_path, self.root / "extract-flat")
        self.assertIn("top-level directory", str(flat_ctx.exception))

        # 2. Multi-entry root archive fails cleanly (requires single top-level directory)
        multi_path = self.root / "multi.tar.gz"
        with tarfile.open(multi_path, mode="w:gz") as tf:
            for member in ("z-dir/file.txt", "a-dir/file.txt"):
                info = tarfile.TarInfo(member)
                info.size = 1
                tf.addfile(info, io.BytesIO(b"x"))
        with self.assertRaises(cli.UpdaterError) as multi_ctx:
            cli.extract_tarball(multi_path, self.root / "extract-multi")
        self.assertIn("top-level directory", str(multi_ctx.exception))

        # 3. Bundle missing expected variant binary raises UpdaterError and cleans staging
        bad_tarball = build_hub_tarball(binary_name="wrong-binary-name")
        routes, _ = hub_routes("2.36.0", "1", tarball=bad_tarball)
        urlopen, _ = make_router(routes)
        with self.assertRaises(cli.UpdaterError) as bin_ctx:
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertIn(
            "Expected binary 'antigravity-app' or 'antigravity' not found",
            str(bin_ctx.exception),
        )
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_resolve_bundle_binary_current_legacy_priority_and_symlink(self) -> None:
        bundle = self.root / "bundle"
        bundle.mkdir()
        (bundle / "antigravity").write_text("#!/bin/sh\n", encoding="utf-8")
        self.assertEqual(cli.resolve_bundle_binary("app", bundle).name, "antigravity")
        (bundle / "antigravity-app").write_text("#!/bin/sh\n", encoding="utf-8")
        self.assertEqual(cli.resolve_bundle_binary("app", bundle).name, "antigravity-app")

        with self.assertRaises(cli.UpdaterError) as missing_ctx:
            cli.resolve_bundle_binary("ide", bundle)
        self.assertIn("Expected binary 'antigravity-ide' not found", str(missing_ctx.exception))

        sym_bundle = self.root / "bundle-sym"
        sym_bundle.mkdir()
        (sym_bundle / "real").write_text("#!/bin/sh\n", encoding="utf-8")
        os.symlink("real", sym_bundle / "antigravity-app")
        with self.assertRaises(cli.UpdaterError) as sym_ctx:
            cli.resolve_bundle_binary("app", sym_bundle)
        self.assertIn("Refusing symlinked binary 'antigravity-app'", str(sym_ctx.exception))

    def test_ide_sha256_valid_and_mismatch_preserves_current(self) -> None:
        # Pre-existing v1 install
        v1 = seed_installed_variant(self.paths, "ide", "2.8.0", with_binary=False)

        # Mismatch must fail and preserve current -> 2.8.0
        bad_routes, _ = ide_routes("2.9.0", "2", sha256="0" * 64)
        urlopen_bad, _ = make_router(bad_routes)
        with self.assertRaises(cli.UpdaterError):
            cli.install_or_update_variant(
                "ide",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_bad,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(self.paths.current_link("ide").resolve(), v1.resolve())
        self.assertEqual(list(self.paths.staging_dir("ide").iterdir()), [])

        # Valid SHA-256 succeeds
        good_routes, _ = ide_routes("2.9.0", "2")
        urlopen_good, _ = make_router(good_routes)
        rc = cli.install_or_update_variant(
            "ide",
            self.paths,
            machine="x86_64",
            urlopen=urlopen_good,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(
            self.paths.current_link("ide").resolve(),
            (self.paths.versions_dir("ide") / "2.9.0").resolve(),
        )
        self.assertEqual(list(self.paths.staging_dir("ide").iterdir()), [])

    def test_non_https_rejected_and_low_disk_space_aborts_before_download(self) -> None:
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_custom_url("app", "http://example.com/Antigravity.tar.gz")

        routes, dl_url = hub_routes("2.36.0", "1", include_download=False)
        urlopen, seen = make_router(routes)
        low_disk = lambda _p: DiskUsage(10**9, 9 * 10**8, 100 * 1024 * 1024)
        with self.assertRaises(cli.UpdaterError):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=low_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertNotIn(dl_url, seen)

    def test_staging_uses_variant_staging_dir_not_tmp(self) -> None:
        routes, _ = hub_routes("2.36.0", "5")
        urlopen, _ = make_router(routes)
        observed_dirs: list[Path] = []
        orig_extract = cli.extract_tarball

        def spy_extract(archive_path: Path, extract_dir: Path) -> Path:
            observed_dirs.append(archive_path.parent)
            return orig_extract(archive_path, extract_dir)

        with mock.patch.object(cli, "extract_tarball", side_effect=spy_extract):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(len(observed_dirs), 1)
        self.assertEqual(observed_dirs[0].parent, self.paths.staging_dir("app"))
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_stale_staging_dirs_cleaned_before_disk_space_check(self) -> None:
        staging_dir = self.paths.staging_dir("app")
        stale_dir = staging_dir / "stage-stale"
        stale_dir.mkdir(parents=True)
        (stale_dir / "leftover.bin").write_bytes(b"stale-data")
        stale_file = staging_dir / "stage-orphan-file"
        stale_file.write_bytes(b"x")

        routes, _ = hub_routes("2.36.0", "11")
        urlopen, _ = make_router(routes)

        saw_clean_before_disk_check = False

        def spy_disk_usage(path: Path) -> DiskUsage:
            nonlocal saw_clean_before_disk_check
            saw_clean_before_disk_check = not stale_dir.exists() and not stale_file.exists()
            return self.ok_disk(path)

        rc = cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=spy_disk_usage,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertTrue(saw_clean_before_disk_check)
        self.assertEqual(list(staging_dir.iterdir()), [])

        # When staging_dir does not exist and disk check fails, staging_dir is not created
        ide_r, _ = ide_routes("2.9.0", "1", sha256="a" * 64, include_download=False)
        urlopen_ide, _ = make_router(ide_r)
        low_disk = lambda _p: DiskUsage(10**9, 9 * 10**8, 10 * 1024 * 1024)
        with self.assertRaises(cli.UpdaterError):
            cli.install_or_update_variant(
                "ide",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_ide,
                disk_usage=low_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertFalse(self.paths.staging_dir("ide").exists())

    def test_open_url_blocks_https_to_http_redirect_downgrade(self) -> None:
        handler = cli._HttpsOnlyRedirectHandler()
        orig_req = urllib.request.Request("https://example.com/start")
        headers = email.message.Message()
        headers["Location"] = "http://insecure.example.com/file"

        with self.assertRaises(cli.UpdaterError):
            handler.redirect_request(
                orig_req, None, 302, "Found", headers, "http://insecure.example.com/file"
            )

        https_req = handler.redirect_request(
            orig_req, None, 302, "Found", headers, "https://cdn.example.com/file"
        )
        self.assertIsInstance(https_req, urllib.request.Request)
        self.assertEqual(https_req.full_url, "https://cdn.example.com/file")

        def fake_https_open(_self, _req):
            resp = urllib.response.addinfourl(
                io.BytesIO(b""), headers, "https://example.com/start", code=302
            )
            resp.msg = "Found"
            return resp

        with (
            mock.patch.object(urllib.request.HTTPSHandler, "https_open", fake_https_open),
            self.assertRaises(cli.UpdaterError) as ctx,
        ):
            cli._open_url("https://example.com/start")
        self.assertIn("Refusing non-HTTPS URL", str(ctx.exception))

    def test_open_url_closes_http_error_response(self) -> None:
        fp = io.BytesIO(b"not found")

        def failing_urlopen(_req, timeout=30, context=None):
            raise urllib.error.HTTPError(
                "https://example.com/missing",
                404,
                "Not Found",
                email.message.Message(),
                fp,
            )

        with self.assertRaises(cli.UpdaterError) as ctx:
            cli._open_url("https://example.com/missing", urlopen=failing_urlopen)
        self.assertIn("HTTP 404", str(ctx.exception))
        self.assertTrue(fp.closed)

    def test_http_get_json_aborts_on_oversized_content_length_and_stream(self) -> None:
        oversized_cl_resp = _CountingStreamResponse(
            [b"{}"], headers={"Content-Length": str(cli.MAX_JSON_BYTES + 1)}
        )
        with self.assertRaises(cli.UpdaterError) as ctx_cl:
            cli.http_get_json(
                "https://example.com/releases",
                urlopen=lambda *_a, **_kw: oversized_cl_resp,
            )
        self.assertIn("maximum allowed size", str(ctx_cl.exception))
        self.assertEqual(oversized_cl_resp.reads, 0)

        stream_resp = _CountingStreamResponse([b"x" * 64, b"y" * 64, b"z" * 64, b"w" * 64])
        with self.assertRaises(cli.UpdaterError) as ctx_stream:
            cli.http_get_json(
                "https://example.com/releases",
                urlopen=lambda *_a, **_kw: stream_resp,
                max_bytes=100,
            )
        self.assertIn("maximum allowed size", str(ctx_stream.exception))
        self.assertEqual(stream_resp.reads, 2)  # aborted immediately on chunk 2 without draining chunks 3-4

    def test_self_update_rejects_oversized_sums_and_script(self) -> None:
        target = self.root / "antigravity-update"
        target.write_text("#!/usr/bin/env python3\nVERSION = '0.1.0'\n", encoding="utf-8")
        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v9.9.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v9.9.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v9.9.0",
                "assets": [
                    {"name": "SHA256SUMS", "browser_download_url": sums_url},
                    {"name": "antigravity-update", "browser_download_url": bin_url},
                ],
            }
        ).encode()

        urlopen_big_sums, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (b"a" * (cli.MAX_SUMS_BYTES + 1), None),
            }
        )
        with self.assertRaises(cli.UpdaterError) as ctx_sums:
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen_big_sums,
                out=io.StringIO(),
            )
        self.assertIn("maximum allowed size", str(ctx_sums.exception))

        big_script_resp = _CountingStreamResponse([b"a" * (64 * 1024)] * 50)

        def urlopen_big_script(req: object, **_kw: object) -> object:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url == api_url:
                return FakeResponse(release_json)
            if url == sums_url:
                return FakeResponse(f"{'a' * 64}  antigravity-update\n".encode())
            if url == bin_url:
                return big_script_resp
            raise AssertionError(f"Unexpected URL: {url}")

        with self.assertRaises(cli.UpdaterError) as ctx_script:
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen_big_script,
                out=io.StringIO(),
            )
        self.assertIn("maximum allowed size", str(ctx_script.exception))
        self.assertLess(big_script_resp.reads, 50)

    def test_download_and_verify_aborts_immediately_on_overflow(self) -> None:
        # 1. Declared Content-Length > max_bytes rejected before writing
        dest = self.root / "download.bin"
        too_big_cl = _CountingStreamResponse([b"abc"], headers={"Content-Length": "500"})
        with self.assertRaises(cli.UpdaterError):
            cli.download_and_verify(
                "https://example.com/pkg.tar.gz",
                dest,
                max_bytes=100,
                urlopen=lambda *_a, **_kw: too_big_cl,
            )
        self.assertEqual(too_big_cl.reads, 0)
        self.assertFalse(dest.exists())

        # 2. Stream exceeding declared Content-Length aborts immediately
        overflow_resp = _CountingStreamResponse(
            [b"a" * 50, b"b" * 50, b"c" * 50, b"d" * 50, b"e" * 50],
            headers={"Content-Length": "100"},
        )
        with self.assertRaises(cli.UpdaterError) as ctx_ovf:
            cli.download_and_verify(
                "https://example.com/pkg.tar.gz",
                dest,
                max_bytes=1000,
                urlopen=lambda *_a, **_kw: overflow_resp,
            )
        self.assertIn("Content-Length", str(ctx_ovf.exception))
        self.assertEqual(overflow_resp.reads, 3)  # stopped immediately on chunk 3 without reading chunks 4-5

        # 3. Missing Content-Length stream aborts immediately over max_bytes
        unbounded_resp = _CountingStreamResponse([b"a" * 60, b"b" * 60, b"c" * 60, b"d" * 60])
        with self.assertRaises(cli.UpdaterError) as ctx_max:
            cli.download_and_verify(
                "https://example.com/pkg.tar.gz",
                dest,
                require_content_length=False,
                max_bytes=100,
                urlopen=lambda *_a, **_kw: unbounded_resp,
            )
        self.assertIn("maximum allowed size", str(ctx_max.exception))
        self.assertEqual(unbounded_resp.reads, 2)

    def test_http_io_errors_regex_bounds_and_save_state_error_wrapping(self) -> None:
        # 1. _open_url wraps HTTPException and ConnectionResetError
        for exc in (http.client.BadStatusLine("bad"), ConnectionResetError("reset")):
            with self.subTest(open_exc=type(exc).__name__), self.assertRaises(cli.UpdaterError):
                cli._open_url(
                    "https://example.com/test",
                    urlopen=lambda *_a, _e=exc, **_kw: (_ for _ in ()).throw(_e),
                )

        # 2. _read_bounded and download_and_verify wrap IncompleteRead & ConnectionResetError
        class FailingReadResponse:
            def __init__(self, err: Exception, headers: dict[str, str] | None = None) -> None:
                self._err = err
                self.headers = {} if headers is None else dict(headers)

            def read(self, _size: int = -1) -> bytes:
                raise self._err

            def __enter__(self) -> FailingReadResponse:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        for exc in (
            http.client.IncompleteRead(b"partial", 10),
            ConnectionResetError("peer reset"),
        ):
            with self.subTest(read_exc=type(exc).__name__):
                with self.assertRaises(cli.UpdaterError):
                    cli.http_get_json(
                        "https://example.com/releases",
                        urlopen=lambda *_a, _e=exc, **_kw: FailingReadResponse(_e),
                    )
                with self.assertRaises(cli.UpdaterError):
                    cli.download_and_verify(
                        "https://example.com/pkg.tar.gz",
                        self.root / "fail.bin",
                        urlopen=lambda *_a, _e=exc, **_kw: FailingReadResponse(
                            _e, headers={"Content-Length": "100"}
                        ),
                    )

        # 2b. Unquoted >4300-digit JSON integer raises UpdaterError (not raw ValueError)
        huge_int_json = (b'{"version": "2.36.0", "execution_id": ' + b"9" * 4500 + b"}")
        urlopen_huge_int, _ = make_router({"https://example.com/huge": (huge_int_json, None)})
        with self.assertRaises(cli.UpdaterError):
            cli.http_get_json("https://example.com/huge", urlopen=urlopen_huge_int)

        # 3. Unicode digits, 4500-digit versions, and >32-digit execution_id fail cleanly with UpdaterError
        for bad_ver in ("٢.٣.٤", f"{'9' * 4500}.0.0", "1234567890.0.0"):
            with self.subTest(bad_ver_len=len(bad_ver)):
                with self.assertRaises(cli.UpdaterError):
                    cli.version_key(bad_ver)
                payload = json.dumps({"version": bad_ver, "execution_id": "123"}).encode()
                urlopen, _ = make_router({cli.HUB_RELEASES_URL: (payload, None)})
                with self.assertRaises(cli.UpdaterError):
                    cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen)

        long_exec_payload = json.dumps({"version": "2.36.0", "execution_id": "1" * 33}).encode()
        urlopen_exec, _ = make_router({cli.HUB_RELEASES_URL: (long_exec_payload, None)})
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream("app", machine="x86_64", urlopen=urlopen_exec)

        # 4. save_state wraps OSError in UpdaterError; _clear_notified_variant suppresses UpdaterError
        with (
            mock.patch.object(cli, "atomic_write_bytes", side_effect=PermissionError("ro")),
            self.assertRaises(cli.UpdaterError),
        ):
            cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})

        cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})
        with mock.patch.object(cli, "atomic_write_bytes", side_effect=PermissionError("ro")):
            cli._clear_notified_variant("app", self.paths)  # must not raise

    def test_open_url_caches_ssl_context_and_opener_across_calls(self) -> None:
        real_ctx = ssl.create_default_context
        real_build_opener = urllib.request.build_opener

        def fake_https_open(_self: object, _req: object) -> urllib.response.addinfourl:
            resp = urllib.response.addinfourl(
                io.BytesIO(b"ok"), email.message.Message(), "https://example.com/ok", code=200
            )
            resp.msg = "OK"
            return resp

        with mock.patch.object(cli, "_DEFAULT_SSL_CONTEXT", None), mock.patch.object(
            cli, "_DEFAULT_OPENER", None
        ), mock.patch.object(
            cli.ssl, "create_default_context", side_effect=real_ctx
        ) as mock_ctx, mock.patch.object(
            cli.urllib.request, "build_opener", side_effect=real_build_opener
        ) as mock_opener, mock.patch.object(
            urllib.request.HTTPSHandler, "https_open", fake_https_open
        ):
            urlopen, _ = make_router({"https://example.com/a": (b"a", None)})
            with cli._open_url("https://example.com/a", urlopen=urlopen):
                pass
            with cli._open_url("https://example.com/a", urlopen=urlopen):
                pass
            self.assertEqual(mock_ctx.call_count, 1)
            self.assertEqual(mock_opener.call_count, 0)

            with cli._open_url("https://example.com/ok"):
                pass
            with cli._open_url("https://example.com/ok"):
                pass
            self.assertEqual(mock_ctx.call_count, 1)
            self.assertEqual(mock_opener.call_count, 1)

    def test_download_and_verify_compute_sha256_flag(self) -> None:
        payload = b"hello-archive-payload" * 16
        expected_sha = hashlib.sha256(payload).hexdigest()
        url = "https://example.com/pkg.tar.gz"
        urlopen, _ = make_router({url: (payload, {"Content-Length": str(len(payload))})})

        # 1. Default compute_sha256=True computes and returns digest even when expected_sha256=None
        dest_default = self.root / "default.bin"
        self.assertEqual(
            cli.download_and_verify(url, dest_default, expected_sha256=None, urlopen=urlopen),
            expected_sha,
        )

        # 2. compute_sha256=False with expected_sha256=None skips hashlib.sha256 completely
        dest_skip = self.root / "skip.bin"
        with mock.patch.object(
            cli.hashlib, "sha256", side_effect=AssertionError("sha256 must not be called")
        ):
            digest = cli.download_and_verify(
                url,
                dest_skip,
                expected_sha256=None,
                compute_sha256=False,
                urlopen=urlopen,
            )
        self.assertEqual(digest, "")
        self.assertEqual(dest_skip.read_bytes(), payload)

        # 3. expected_sha256!=None ALWAYS verifies SHA-256 even if compute_sha256=False
        dest_verify = self.root / "verify.bin"
        self.assertEqual(
            cli.download_and_verify(
                url,
                dest_verify,
                expected_sha256=expected_sha,
                compute_sha256=False,
                urlopen=urlopen,
            ),
            expected_sha,
        )
        with self.assertRaises(cli.UpdaterError):
            cli.download_and_verify(
                url,
                dest_verify,
                expected_sha256="0" * 64,
                compute_sha256=False,
                urlopen=urlopen,
            )

    def test_install_skips_app_sha256_verifies_ide_and_unlinks_archive_early(self) -> None:
        archive_existed_at_icon: list[bool] = []
        real_extract_icon = cli.extract_icon

        def spy_extract_icon(variant_key: str, bundle_dir: Path) -> bytes:
            # staging_run / "extract" / "<top_dir>" -> archive was staging_run / "package.tar.gz"
            archive_file = bundle_dir.parent.parent / "package.tar.gz"
            archive_existed_at_icon.append(archive_file.exists())
            return real_extract_icon(variant_key, bundle_dir)

        # 1. Full app install skips SHA-256 hashing AND unlinks package.tar.gz before extract_icon
        app_r, _ = hub_routes("2.36.0", "22")
        urlopen_hub, _ = make_router(app_r)
        with mock.patch.object(
            cli.hashlib, "sha256", side_effect=AssertionError("app install must not hash archive")
        ), mock.patch.object(cli, "extract_icon", side_effect=spy_extract_icon):
            rc_app = cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_hub,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(rc_app, 0)
        self.assertEqual(archive_existed_at_icon, [False])

        # 2. Full ide install STILL verifies SHA-256 AND unlinks package.tar.gz before extract_icon
        ide_r, _ = ide_routes("2.9.0", exec_id=None)
        urlopen_ide, _ = make_router(ide_r)
        archive_existed_at_icon.clear()
        with mock.patch.object(cli, "extract_icon", side_effect=spy_extract_icon):
            rc_ide = cli.install_or_update_variant(
                "ide",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_ide,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(rc_ide, 0)
        self.assertEqual(archive_existed_at_icon, [False])


class TestAtomicSwapAndLock(BaseUpdaterTestCase):
    def test_fresh_install_upgrade_prune_and_failure_rollback(self) -> None:
        legacy_tarball = build_hub_tarball(binary_name="antigravity")
        routes1, _ = hub_routes("2.35.0", "1", tarball=legacy_tarball)
        urlopen1, _ = make_router(routes1)
        cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen1,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )

        v1_dir = self.paths.versions_dir("app") / "2.35.0"
        self.assertTrue(v1_dir.is_dir())
        self.assertEqual(self.paths.current_link("app").resolve(), v1_dir.resolve())
        self.assertEqual(
            self.paths.bin_link("app").resolve(), (v1_dir / "antigravity").resolve()
        )
        self.assertTrue(os.access(v1_dir / "antigravity", os.X_OK))

        # Mid-way failure preserves v1
        bad_routes, _ = hub_routes("2.36.0", "2", tarball=b"corrupt")
        urlopen_bad, _ = make_router(bad_routes)
        with self.assertRaises(cli.UpdaterError):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_bad,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(self.paths.current_link("app").resolve(), v1_dir.resolve())
        self.assertEqual(
            self.paths.bin_link("app").resolve(), (v1_dir / "antigravity").resolve()
        )

        # Successful upgrade swaps to v2 with renamed binary, updates launcher, and prunes v1
        routes2, _ = hub_routes("2.36.0", "2")
        urlopen2, _ = make_router(routes2)
        cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen2,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        v2_dir = self.paths.versions_dir("app") / "2.36.0"
        self.assertEqual(self.paths.current_link("app").resolve(), v2_dir.resolve())
        self.assertEqual(
            self.paths.bin_link("app").resolve(), (v2_dir / "antigravity-app").resolve()
        )
        self.assertTrue(os.access(v2_dir / "antigravity-app", os.X_OK))
        self.assertFalse(v1_dir.exists())

    def test_file_lock_blocks_concurrent_holder_and_succeeds_after_release(self) -> None:
        with (
            cli.FileLock(self.paths.lock_path),
            self.assertRaises(cli.LockError),
            cli.FileLock(self.paths.lock_path),
        ):
            pass
        with cli.FileLock(self.paths.lock_path):
            pass

    def test_file_lock_inode_race_raises_lock_error_and_removes_before_unlock(self) -> None:
        lock_path = self.paths.lock_path
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_bytes(b"")

        # Simulate contender opening inode #1, then another process unlinking it and locking inode #2.
        real_flock = fcntl.flock
        holder_fd: int | None = None
        injected = False

        def racing_flock(fd: int, op: int) -> None:
            nonlocal holder_fd, injected
            real_flock(fd, op)
            if not injected and (op & fcntl.LOCK_EX):
                injected = True
                lock_path.unlink()
                holder_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
                real_flock(holder_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        try:
            with (
                mock.patch.object(cli.fcntl, "flock", side_effect=racing_flock),
                self.assertRaises(cli.LockError),
                cli.FileLock(lock_path),
            ):
                pass
            self.assertTrue(injected)
        finally:
            if holder_fd is not None:
                os.close(holder_fd)

        # Exhausting all retry attempts when lock_path vanishes on every stat raises LockError.
        real_stat = os.stat

        def vanishing_stat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
            if Path(path) == lock_path:
                lock_path.unlink(missing_ok=True)
                raise FileNotFoundError(str(path))
            return real_stat(path, *args, **kwargs)

        with (
            mock.patch.object(cli.os, "stat", side_effect=vanishing_stat),
            self.assertRaises(cli.LockError),
            cli.FileLock(lock_path),
        ):
            pass

        # remove_on_exit unlinks lock_path and rmdirs parent strictly before LOCK_UN/close.
        unlock_saw_removed: list[bool] = []

        def spy_flock(fd: int, op: int) -> None:
            if op & fcntl.LOCK_UN:
                unlock_saw_removed.append(not lock_path.exists() and not lock_path.parent.exists())
            real_flock(fd, op)

        with (
            mock.patch.object(cli.fcntl, "flock", side_effect=spy_flock),
            cli.FileLock(lock_path, remove_on_exit=True),
        ):
            self.assertTrue(lock_path.exists())
        self.assertEqual(unlock_saw_removed, [True])
        self.assertFalse(lock_path.exists())
        self.assertFalse(lock_path.parent.exists())

    def test_file_lock_oserror_on_open_or_mkdir_raises_updater_error(self) -> None:
        # lock_path pointing to an existing directory triggers IsADirectoryError -> UpdaterError
        self.paths.lock_path.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(cli.UpdaterError) as ctx, cli.FileLock(self.paths.lock_path):
            pass
        self.assertNotIsInstance(ctx.exception, cli.LockError)
        self.paths.lock_path.rmdir()

        with (
            mock.patch.object(Path, "mkdir", side_effect=PermissionError("denied")),
            self.assertRaises(cli.UpdaterError) as ctx_mkdir,
            cli.FileLock(self.paths.lock_path),
        ):
            pass
        self.assertNotIsInstance(ctx_mkdir.exception, cli.LockError)

    def test_file_lock_retries_when_parent_vanishes_before_open(self) -> None:
        lock_path = self.paths.lock_path
        real_open = os.open
        attempts = 0

        def open_after_rmdir(path: os.PathLike[str] | str, flags: int, mode: int = 0o777) -> int:
            nonlocal attempts
            if Path(path) == lock_path and attempts == 0:
                attempts += 1
                lock_path.parent.rmdir()
                raise FileNotFoundError(2, "No such file or directory", str(path))
            return real_open(path, flags, mode)

        with mock.patch.object(cli.os, "open", side_effect=open_after_rmdir), cli.FileLock(lock_path):
            self.assertTrue(lock_path.exists())
        self.assertEqual(attempts, 1)

    def test_file_lock_uncommon_oserrors_and_exit_noop(self) -> None:
        lock_path = self.paths.lock_path
        lock_path.parent.mkdir(parents=True, exist_ok=True)

        # 1. FileNotFoundError on os.open while parent still exists -> UpdaterError
        with (
            mock.patch.object(cli.os, "open", side_effect=FileNotFoundError("dangling")),
            self.assertRaises(cli.UpdaterError) as ctx_fnf,
            cli.FileLock(lock_path),
        ):
            pass
        self.assertNotIsInstance(ctx_fnf.exception, cli.LockError)

        # 2. Non-contention flock OSError (ENOLCK) -> UpdaterError
        with (
            mock.patch.object(cli.fcntl, "flock", side_effect=OSError(errno.ENOLCK, "no locks")),
            self.assertRaises(cli.UpdaterError) as ctx_flock,
            cli.FileLock(lock_path),
        ):
            pass
        self.assertNotIsInstance(ctx_flock.exception, cli.LockError)

        # 3. Non-FNF OSError on os.stat during lock verification -> UpdaterError
        real_stat = os.stat

        def deny_lock_stat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
            if Path(path) == lock_path:
                raise PermissionError("stat denied")
            return real_stat(path, *args, **kwargs)

        with (
            mock.patch.object(cli.os, "stat", side_effect=deny_lock_stat),
            self.assertRaises(cli.UpdaterError) as ctx_stat,
            cli.FileLock(lock_path),
        ):
            pass
        self.assertNotIsInstance(ctx_stat.exception, cli.LockError)

        # 4. Calling __exit__ when lock was never entered is a safe no-op
        cli.FileLock(lock_path).__exit__(None, None, None)

    def test_atomic_write_bytes_o_excl_mode_0600_under_umask_022_and_fchmod(self) -> None:
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)

        dest = self.root / "secret" / "config.json"
        real_open = os.open
        real_fsync = os.fsync
        observed_flags: list[int] = []
        mode_at_open: list[int] = []
        mode_at_fsync: list[int] = []

        def spy_open(path: os.PathLike[str] | str, flags: int, mode: int = 0o777) -> int:
            fd = real_open(path, flags, mode)
            if Path(path).parent == dest.parent:
                observed_flags.append(flags)
                mode_at_open.append(stat.S_IMODE(os.fstat(fd).st_mode))
            return fd

        def spy_fsync(fd: int) -> None:
            mode_at_fsync.append(stat.S_IMODE(os.fstat(fd).st_mode))
            real_fsync(fd)

        with mock.patch.object(cli.os, "open", side_effect=spy_open), mock.patch.object(
            cli.os, "fsync", side_effect=spy_fsync
        ):
            cli.atomic_write_bytes(dest, b'{"auto_update": false}\n', mode=0o600)

        self.assertEqual(len(observed_flags), 1)
        self.assertTrue(observed_flags[0] & os.O_EXCL)
        self.assertEqual(mode_at_open, [0o600])
        self.assertEqual(mode_at_fsync, [0o600])
        self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)

        # Under a restrictive umask=0o077, fchmod still sets requested mode=0o644
        os.umask(0o077)
        pub_dest = self.root / "secret" / "public.txt"
        cli.atomic_write_bytes(pub_dest, b"hello\n", mode=0o644)
        self.assertEqual(stat.S_IMODE(pub_dest.stat().st_mode), 0o644)

    def test_keyboard_interrupt_cleans_tmp_and_rolls_back_swap(self) -> None:
        # 1. atomic_write_bytes cleans .tmp and preserves original on KeyboardInterrupt
        target_file = self.root / "ki" / "state.json"
        cli.atomic_write_bytes(target_file, b"original", mode=0o600)
        with (
            mock.patch.object(cli.os, "fsync", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            cli.atomic_write_bytes(target_file, b"updated", mode=0o600)
        self.assertEqual(target_file.read_bytes(), b"original")
        self.assertEqual([p for p in target_file.parent.iterdir() if p.name.endswith(".tmp")], [])

        # 2. atomic_symlink cleans .tmp and preserves original on KeyboardInterrupt
        link_path = self.root / "ki" / "current"
        cli.atomic_symlink("old-target", link_path)
        with (
            mock.patch.object(cli.os, "replace", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            cli.atomic_symlink("new-target", link_path)
        self.assertEqual(os.readlink(link_path), "old-target")
        self.assertEqual([p for p in link_path.parent.iterdir() if p.name.endswith(".tmp")], [])

        # 3. _swap_versioned_bundle rolls back completely on KeyboardInterrupt in post_swap
        old_ver = self.paths.versions_dir("app") / "2.36.0"
        old_ver.mkdir(parents=True)
        (old_ver / "marker.txt").write_text("old\n", encoding="utf-8")
        cli.atomic_symlink(Path("versions") / "2.36.0", self.paths.current_link("app"))
        cli.atomic_symlink(
            self.paths.current_link("app") / "antigravity", self.paths.bin_link("app")
        )

        extracted = self.root / "stage_extract" / "Antigravity"
        extracted.mkdir(parents=True)
        (extracted / "marker.txt").write_text("new\n", encoding="utf-8")

        def abort_post_swap() -> None:
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            cli._swap_versioned_bundle(
                "app", "2.36.0", extracted, self.paths, post_swap=abort_post_swap
            )

        self.assertEqual((old_ver / "marker.txt").read_text(encoding="utf-8"), "old\n")
        self.assertEqual(os.readlink(self.paths.current_link("app")), str(Path("versions") / "2.36.0"))
        self.assertEqual(
            os.readlink(self.paths.bin_link("app")),
            str(self.paths.current_link("app") / "antigravity"),
        )
        self.assertEqual(
            [p.name for p in self.paths.versions_dir("app").iterdir() if ".bak-" in p.name], []
        )
        self.assertTrue(extracted.is_dir())

    def test_force_reinstall_atomic_symlink_failure_rolls_back(self) -> None:
        routes, _ = hub_routes("2.36.0", "1")
        urlopen, _ = make_router(routes)

        cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        ver_dir = self.paths.versions_dir("app") / "2.36.0"
        marker = ver_dir / "old-marker.txt"
        marker.write_text("keep-me\n", encoding="utf-8")

        real_atomic_symlink = cli.atomic_symlink
        for fail_on in (self.paths.current_link("app"), self.paths.bin_link("app")):
            with self.subTest(fail_on=fail_on.name):
                def fail_symlink(target: Path | str, link_path: Path, _target=fail_on) -> None:
                    if link_path == _target:
                        raise OSError(f"simulated failure on {link_path}")
                    real_atomic_symlink(target, link_path)

                with (
                    mock.patch.object(cli, "atomic_symlink", side_effect=fail_symlink),
                    self.assertRaises(OSError),
                ):
                    cli.install_or_update_variant(
                        "app",
                        self.paths,
                        force=True,
                        machine="x86_64",
                        urlopen=urlopen,
                        disk_usage=self.ok_disk,
                        env={},
                        is_tty=False,
                        out=io.StringIO(),
                    )

                self.assertTrue(marker.is_file())
                self.assertEqual(marker.read_text(encoding="utf-8"), "keep-me\n")
                self.assertEqual(
                    os.readlink(self.paths.current_link("app")), str(Path("versions") / "2.36.0")
                )
                self.assertEqual(
                    os.readlink(self.paths.bin_link("app")),
                    str(self.paths.current_link("app") / "antigravity-app"),
                )
                self.assertEqual(
                    [p.name for p in self.paths.versions_dir("app").iterdir() if ".bak-" in p.name],
                    [],
                )
                self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_upgrade_bin_symlink_failure_rolls_back(self) -> None:
        ver_dir = seed_installed_variant(self.paths, "app", "2.36.0", with_binary=True)
        marker = ver_dir / "old-marker.txt"
        marker.write_text("keep-me\n", encoding="utf-8")

        routes_37, _ = hub_routes("2.37.0", "2")
        urlopen_37, _ = make_router(routes_37)
        real_atomic_symlink = cli.atomic_symlink

        def fail_bin_symlink(target: Path | str, link_path: Path) -> None:
            if link_path == self.paths.bin_link("app"):
                raise OSError("bin symlink failed")
            real_atomic_symlink(target, link_path)

        with (
            mock.patch.object(cli, "atomic_symlink", side_effect=fail_bin_symlink),
            self.assertRaises(OSError),
        ):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_37,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(
            os.readlink(self.paths.current_link("app")), str(Path("versions") / "2.36.0")
        )
        self.assertFalse((self.paths.versions_dir("app") / "2.37.0").exists())
        self.assertTrue(marker.is_file())
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_swap_replaces_broken_symlink_and_preserves_in_use_backup(self) -> None:
        # 1. Broken symlink at target_dir is detected via _path_exists and replaced cleanly
        self.paths.versions_dir("app").mkdir(parents=True, exist_ok=True)
        broken_target = self.paths.versions_dir("app") / "2.38.0"
        os.symlink("/nonexistent/broken-target", broken_target)
        extracted_38 = self.root / "extract_38" / "Antigravity"
        extracted_38.mkdir(parents=True)
        (extracted_38 / "antigravity").write_text("#!/bin/sh\n", encoding="utf-8")
        cli._swap_versioned_bundle("app", "2.38.0", extracted_38, self.paths)
        self.assertTrue(broken_target.is_dir() and not broken_target.is_symlink())
        self.assertEqual(
            [p.name for p in self.paths.versions_dir("app").iterdir() if ".bak-" in p.name], []
        )

        # 2. Active process referencing backup_dir preserves backup_dir after successful swap
        extracted_38_b = self.root / "extract_38_b" / "Antigravity"
        extracted_38_b.mkdir(parents=True)
        (extracted_38_b / "antigravity").write_text("#!/bin/sh\n", encoding="utf-8")

        def mark_backup_in_use() -> None:
            baks = [p for p in self.paths.versions_dir("app").iterdir() if ".bak-" in p.name]
            self.assertEqual(len(baks), 1)
            pdir = self.proc_root / "9090"
            pdir.mkdir(parents=True, exist_ok=True)
            os.symlink(str(baks[0] / "antigravity"), pdir / "exe")

        cli._swap_versioned_bundle(
            "app",
            "2.38.0",
            extracted_38_b,
            self.paths,
            post_swap=mark_backup_in_use,
            proc_root=self.proc_root,
        )
        kept_baks = [p for p in self.paths.versions_dir("app").iterdir() if ".bak-" in p.name]
        self.assertEqual(len(kept_baks), 1)

    def test_upgrade_icon_or_desktop_failure_rolls_back_swap_and_icon(self) -> None:
        old_icon = FAKE_PNG + b"-old"
        new_icon = FAKE_PNG + b"-new"
        routes1, _ = hub_routes("2.35.0", "1", tarball=build_hub_tarball(icon_bytes=old_icon))
        urlopen1, _ = make_router(routes1)
        cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen1,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual(self.paths.icon_path("app").read_bytes(), old_icon)

        routes2, _ = hub_routes("2.36.0", "2", tarball=build_hub_tarball(icon_bytes=new_icon))
        urlopen2, _ = make_router(routes2)

        # 1. Icon write failure rolls back swap and preserves old icon
        real_atomic_write = cli.atomic_write_bytes

        def fail_icon_write(dest_path: Path, data: bytes, mode: int = 0o644) -> None:
            if dest_path == self.paths.icon_path("app"):
                raise OSError("icon write failed")
            real_atomic_write(dest_path, data, mode=mode)

        with (
            mock.patch.object(cli, "atomic_write_bytes", side_effect=fail_icon_write),
            self.assertRaises(OSError),
        ):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen2,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(
            os.readlink(self.paths.current_link("app")), str(Path("versions") / "2.35.0")
        )
        self.assertFalse((self.paths.versions_dir("app") / "2.36.0").exists())
        self.assertEqual(self.paths.icon_path("app").read_bytes(), old_icon)
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

        # 2. Desktop integration failure rolls back both swap and already-written new icon
        with (
            mock.patch.object(
                cli, "write_desktop_integration", side_effect=OSError("desktop write failed")
            ),
            self.assertRaises(OSError),
        ):
            cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen2,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(
            os.readlink(self.paths.current_link("app")), str(Path("versions") / "2.35.0")
        )
        self.assertFalse((self.paths.versions_dir("app") / "2.36.0").exists())
        self.assertEqual(self.paths.icon_path("app").read_bytes(), old_icon)
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_fresh_install_desktop_failure_rolls_back_links_icon_and_legacy_desktop(self) -> None:
        new_icon = FAKE_PNG + b"-new"
        ide_r, _ = ide_routes("2.9.0", "1", tarball=build_ide_tarball(icon_bytes=new_icon))
        urlopen_ide, _ = make_router(ide_r)

        # 1. Fresh install failure in write_desktop_integration removes newly created icon and links
        with (
            mock.patch.object(
                cli, "write_desktop_integration", side_effect=OSError("desktop fail")
            ),
            self.assertRaises(OSError),
        ):
            cli.install_or_update_variant(
                "ide",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_ide,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertFalse(self.paths.icon_path("ide").exists())
        self.assertFalse(self.paths.current_link("ide").is_symlink())
        self.assertFalse(self.paths.bin_link("ide").is_symlink())
        self.assertFalse((self.paths.versions_dir("ide") / "2.9.0").exists())
        self.assertEqual(list(self.paths.staging_dir("ide").iterdir()), [])

        # 2. Mid-write_desktop_integration failure (e.g. KeyboardInterrupt in _refresh_desktop_caches)
        #    rolls back newly written .desktop AND preserved -legacy.desktop, plus icon and swap.
        self.paths.applications_dir.mkdir(parents=True, exist_ok=True)
        ide_desktop = self.paths.desktop_path("ide")
        ide_legacy = self.paths.applications_dir / "antigravity-ide-legacy.desktop"
        orig_legacy_content = "[Desktop Entry]\nExec=/usr/share/antigravity/ide\n"
        ide_desktop.write_text(orig_legacy_content, encoding="utf-8")

        with (
            mock.patch.object(cli, "_refresh_desktop_caches", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            cli.install_or_update_variant(
                "ide",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_ide,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(ide_desktop.read_text(encoding="utf-8"), orig_legacy_content)
        self.assertFalse(ide_legacy.exists())
        self.assertFalse(self.paths.icon_path("ide").exists())
        self.assertFalse(self.paths.current_link("ide").is_symlink())
        self.assertFalse((self.paths.versions_dir("ide") / "2.9.0").exists())
        self.assertEqual(list(self.paths.staging_dir("ide").iterdir()), [])

        # 3. _restore_symlink never deletes a regular file when prev_target is None
        regular_file = self.root / "keep-regular-file"
        regular_file.write_text("do not delete\n", encoding="utf-8")
        cli._restore_symlink(regular_file, None)
        self.assertTrue(regular_file.is_file())

    def test_atomic_tmp_cleanup_swap_rename_fallback_and_existing_legacy_rollback(self) -> None:
        # 1. atomic_write_bytes closes fd and unlinks .tmp when fchmod fails before fdopen
        dest = self.root / "fchmod-fail" / "file.txt"
        with (
            mock.patch.object(cli.os, "fchmod", side_effect=OSError("fchmod failed")),
            self.assertRaises(OSError),
        ):
            cli.atomic_write_bytes(dest, b"payload", mode=0o600)
        self.assertFalse(dest.exists())
        self.assertEqual(list(dest.parent.iterdir()), [])

        # 2. atomic_symlink cleans .tmp on OSError during replace
        link = self.root / "fchmod-fail" / "cur"
        cli.atomic_symlink("orig", link)
        with (
            mock.patch.object(cli.os, "replace", side_effect=OSError("replace failed")),
            self.assertRaises(OSError),
        ):
            cli.atomic_symlink("next", link)
        self.assertEqual(os.readlink(link), "orig")
        self.assertEqual([p for p in link.parent.iterdir() if p.name.endswith(".tmp")], [])

        # 3. _swap_versioned_bundle falls back to _remove_path when rollback rename fails
        old_ver = seed_installed_variant(self.paths, "app", "2.36.0", with_binary=True)
        (old_ver / "marker.txt").write_text("keep\n", encoding="utf-8")
        extracted = self.root / "stage-rb" / "Antigravity"
        extracted.mkdir(parents=True)
        (extracted / "marker.txt").write_text("new\n", encoding="utf-8")

        real_rename = os.rename

        def fail_rollback_rename(src: os.PathLike[str] | str, dst: os.PathLike[str] | str) -> None:
            if Path(src) == old_ver and Path(dst) == extracted:
                raise OSError("EXDEV on rollback")
            real_rename(src, dst)

        with (
            mock.patch.object(cli.os, "rename", side_effect=fail_rollback_rename),
            self.assertRaises(RuntimeError),
        ):
            cli._swap_versioned_bundle(
                "app",
                "2.36.0",
                extracted,
                self.paths,
                post_swap=lambda: (_ for _ in ()).throw(RuntimeError("boom")),
            )
        self.assertEqual((old_ver / "marker.txt").read_text(encoding="utf-8"), "keep\n")
        self.assertEqual(
            [p.name for p in self.paths.versions_dir("app").iterdir() if ".bak-" in p.name], []
        )

        # 4. _integrate rollback restores pre-existing -legacy.desktop if modified before failure
        self.paths.applications_dir.mkdir(parents=True, exist_ok=True)
        ide_legacy = self.paths.applications_dir / "antigravity-ide-legacy.desktop"
        orig_legacy = b"[Desktop Entry]\nName=Original Legacy\nExec=/usr/share/antigravity/ide\n"
        ide_legacy.write_bytes(orig_legacy)
        ide_r, _ = ide_routes("2.9.0", exec_id=None)
        urlopen_ide, _ = make_router(ide_r)

        def mutate_legacy_then_fail(_variant_key: str, _paths: object, **_kw: object) -> bool:
            ide_legacy.write_bytes(b"corrupted-legacy")
            raise OSError("desktop integration failed")

        with (
            mock.patch.object(cli, "write_desktop_integration", side_effect=mutate_legacy_then_fail),
            self.assertRaises(OSError),
        ):
            cli.install_or_update_variant(
                "ide",
                self.paths,
                machine="x86_64",
                urlopen=urlopen_ide,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(ide_legacy.read_bytes(), orig_legacy)

        # 5. _prune_old_versions handles absent dir and file-only candidates without /proc scan
        cli._prune_old_versions(self.root / "no-such-versions", keep_name="1.0.0")
        file_only_vers = self.root / "file-only-versions"
        file_only_vers.mkdir()
        stray = file_only_vers / "leftover.tmp"
        stray.write_text("x", encoding="utf-8")
        cli._prune_old_versions(file_only_vers, keep_name="1.0.0", proc_root=self.proc_root)
        self.assertFalse(stray.exists())
        self.assertFalse(cli._remove_path(self.root / "no-such-path"))

    def test_version_txt_uses_atomic_write_and_fsync(self) -> None:
        routes, _ = hub_routes("2.36.0", "3")
        urlopen, _ = make_router(routes)

        real_atomic_write = cli.atomic_write_bytes
        real_fsync = os.fsync
        fsync_during_version_txt = 0
        writing_version_txt = False

        def spy_atomic_write(dest_path: Path, data: bytes, mode: int = 0o644) -> None:
            nonlocal writing_version_txt
            if dest_path.name == "version.txt":
                writing_version_txt = True
            try:
                real_atomic_write(dest_path, data, mode=mode)
            finally:
                writing_version_txt = False

        def spy_fsync(fd: int) -> None:
            nonlocal fsync_during_version_txt
            if writing_version_txt:
                fsync_during_version_txt += 1
            real_fsync(fd)

        with mock.patch.object(cli, "atomic_write_bytes", side_effect=spy_atomic_write), mock.patch.object(
            cli.os, "fsync", side_effect=spy_fsync
        ):
            rc = cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        self.assertEqual(fsync_during_version_txt, 1)

    def test_sigterm_and_sighup_in_main_exit_128_plus_sig_clean_staging_and_restore_handlers(
        self,
    ) -> None:
        routes, _ = hub_routes("2.36.0", "4")
        urlopen, _ = make_router(routes)

        orig_term = signal.getsignal(signal.SIGTERM)
        orig_hup = signal.getsignal(signal.SIGHUP)

        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sig=sig.name):
                def send_signal(_archive_path: Path, _extract_dir: Path, _sig=sig) -> Path:
                    os.kill(os.getpid(), _sig)
                    raise AssertionError(f"{_sig.name} handler should have raised SystemExit")

                with (
                    mock.patch.object(cli, "extract_tarball", side_effect=send_signal),
                    self.assertRaises(SystemExit) as ctx,
                ):
                    cli.main(
                        ["install", "--mode", "app"],
                        paths=self.paths,
                        machine="x86_64",
                        urlopen=urlopen,
                        disk_usage=self.ok_disk,
                        env={},
                        is_tty=False,
                        out=io.StringIO(),
                        err=io.StringIO(),
                    )

                self.assertEqual(ctx.exception.code, 128 + sig)
                self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])
                self.assertIs(signal.getsignal(signal.SIGTERM), orig_term)
                self.assertIs(signal.getsignal(signal.SIGHUP), orig_hup)
                # Lock must have been released cleanly
                with cli.FileLock(self.paths.lock_path):
                    pass

    def test_main_preserves_sig_ign_and_works_from_worker_thread(self) -> None:
        orig_hup = signal.getsignal(signal.SIGHUP)
        self.addCleanup(signal.signal, signal.SIGHUP, orig_hup)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)

        observed_in_cmd: list[object] = []
        real_cmd_status = cli.cmd_status

        def spy_status(*args: object, **kwargs: object) -> int:
            observed_in_cmd.append(signal.getsignal(signal.SIGHUP))
            return real_cmd_status(*args, **kwargs)

        with mock.patch.object(cli, "cmd_status", side_effect=spy_status):
            rc = cli.main(
                ["status"],
                paths=self.paths,
                env={},
                is_tty=False,
                out=io.StringIO(),
                err=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        self.assertEqual(observed_in_cmd, [signal.SIG_IGN])
        self.assertIs(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)

        # Calling main() from a worker thread handles signal.signal ValueError cleanly
        thread_results: list[int] = []

        def worker() -> None:
            thread_results.append(
                cli.main(
                    ["status"],
                    paths=self.paths,
                    env={},
                    is_tty=False,
                    out=io.StringIO(),
                    err=io.StringIO(),
                )
            )

        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=5)
        self.assertFalse(t.is_alive())
        self.assertEqual(thread_results, [0])


class TestRunningProcessDetection(BaseUpdaterTestCase):
    def _add_fake_proc(self, pid: int, target: str) -> None:
        pdir = self.proc_root / str(pid)
        pdir.mkdir(parents=True)
        os.symlink(target, pdir / "exe")

    def test_detects_active_and_deleted_and_ignores_unrelated_or_vanished(self) -> None:
        seed_running_pid(self.proc_root, self.paths, "app", 101, version="2.35.0")
        seed_running_pid(self.proc_root, self.paths, "app", 202, version="2.35.0", deleted=True)
        self._add_fake_proc(303, "/usr/bin/bash")
        (self.proc_root / "404").mkdir()  # vanished exe symlink
        (self.proc_root / "not-a-pid").mkdir()

        pids = cli.find_running_pids("app", self.paths)
        self.assertEqual(pids, [101, 202])

    def test_defer_non_interactive_and_interactive_decline_or_accept(self) -> None:
        seed_running_pid(self.proc_root, self.paths, "app", 505, version="2.35.0")

        routes, dl_url = hub_routes("2.36.0", "1")
        urlopen, seen = make_router(routes)

        # Non-interactive defers without swapping
        rc = cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertNotIn(dl_url, seen)

        # Explicit --defer-if-running defers even on TTY
        rc_defer = cli.install_or_update_variant(
            "app",
            self.paths,
            defer_if_running=True,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            out=io.StringIO(),
        )
        self.assertEqual(rc_defer, 0)
        self.assertNotIn(dl_url, seen)

        # Interactive decline aborts cleanly
        rc_no = cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            input_fn=lambda _p: "n",
            out=io.StringIO(),
        )
        self.assertEqual(rc_no, 0)
        self.assertNotIn(dl_url, seen)

        # Interactive accept proceeds without killing
        with mock.patch.object(os, "kill") as mock_kill:
            rc_yes = cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=True,
                input_fn=lambda _p: "y",
                out=io.StringIO(),
            )
        self.assertEqual(rc_yes, 0)
        self.assertIn(dl_url, seen)
        mock_kill.assert_not_called()

    def test_pre_swap_toctou_non_tty_defers_without_flag(self) -> None:
        seed_installed_variant(self.paths, "app", "2.35.0", with_binary=True)
        routes_36, _ = hub_routes("2.36.0", "1")
        urlopen_36, _ = make_router(routes_36)
        real_extract_icon = cli.extract_icon

        def spawn_pid_7777(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            seed_running_pid(self.proc_root, self.paths, "app", 7777, version="2.35.0")
            return data

        out_non_tty = io.StringIO()
        with mock.patch.object(cli, "extract_icon", side_effect=spawn_pid_7777):
            rc = cli.install_or_update_variant(
                "app",
                self.paths,
                defer_if_running=False,
                machine="x86_64",
                urlopen=urlopen_36,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=out_non_tty,
            )
        self.assertEqual(rc, 0)
        self.assertIn("deferring update", out_non_tty.getvalue())
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.35.0")
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_pre_swap_toctou_tty_prompts_for_new_pid_mid_download(self) -> None:
        seed_installed_variant(self.paths, "app", "2.35.0", with_binary=True)
        routes_36, _ = hub_routes("2.36.0", "1")
        urlopen_36, _ = make_router(routes_36)
        real_extract_icon = cli.extract_icon
        prompts: list[str] = []

        def spawn_pid_8888(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            seed_running_pid(self.proc_root, self.paths, "app", 8888, version="2.35.0")
            return data

        out_tty_no = io.StringIO()
        with mock.patch.object(cli, "extract_icon", side_effect=spawn_pid_8888):
            rc_tty_no = cli.install_or_update_variant(
                "app",
                self.paths,
                defer_if_running=False,
                assume_yes=False,
                machine="x86_64",
                urlopen=urlopen_36,
                disk_usage=self.ok_disk,
                env={},
                is_tty=True,
                input_fn=lambda p: prompts.append(p) or "n",
                out=out_tty_no,
            )
        self.assertEqual(rc_tty_no, 0)
        self.assertEqual(len(prompts), 1)
        self.assertIn("8888", out_tty_no.getvalue())
        self.assertIn("Update cancelled.", out_tty_no.getvalue())
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.35.0")
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_pre_swap_tty_does_not_reprompt_already_confirmed_pid(self) -> None:
        seed_installed_variant(self.paths, "app", "2.35.0", with_binary=True)
        seed_running_pid(self.proc_root, self.paths, "app", 8888, version="2.35.0")
        routes_36, _ = hub_routes("2.36.0", "1")
        urlopen_36, _ = make_router(routes_36)

        prompts_once: list[str] = []
        rc_once = cli.install_or_update_variant(
            "app",
            self.paths,
            defer_if_running=False,
            assume_yes=False,
            machine="x86_64",
            urlopen=urlopen_36,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            input_fn=lambda p: prompts_once.append(p) or "y",
            out=io.StringIO(),
        )
        self.assertEqual(rc_once, 0)
        self.assertEqual(len(prompts_once), 1)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")

    def test_pre_swap_tty_prompts_for_newly_spawned_pid_after_initial_confirm(self) -> None:
        seed_installed_variant(self.paths, "app", "2.36.0", with_binary=True)
        seed_running_pid(self.proc_root, self.paths, "app", 8888, version="2.36.0")
        routes_37, _ = hub_routes("2.37.0", "2")
        urlopen_37, _ = make_router(routes_37)
        real_extract_icon = cli.extract_icon

        answers = iter(["y", "n"])
        prompt_count = 0

        def two_step_input(_p: str) -> str:
            nonlocal prompt_count
            prompt_count += 1
            return next(answers)

        def spawn_pid_9999(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            seed_running_pid(self.proc_root, self.paths, "app", 9999, version="2.36.0")
            return data

        out_two = io.StringIO()
        with mock.patch.object(cli, "extract_icon", side_effect=spawn_pid_9999):
            rc_two = cli.install_or_update_variant(
                "app",
                self.paths,
                defer_if_running=False,
                assume_yes=False,
                machine="x86_64",
                urlopen=urlopen_37,
                disk_usage=self.ok_disk,
                env={},
                is_tty=True,
                input_fn=two_step_input,
                out=out_two,
            )
        self.assertEqual(rc_two, 0)
        self.assertEqual(prompt_count, 2)
        self.assertIn("9999", out_two.getvalue())
        self.assertIn("Update cancelled.", out_two.getvalue())
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")

    def test_update_yes_preserves_running_old_version_and_prune_ignores_unlink_oserror(self) -> None:
        v_idle = self.paths.versions_dir("app") / "2.34.0"
        v_idle.mkdir(parents=True)
        (v_idle / "version.txt").write_text("2.34.0\n", encoding="utf-8")

        v_running = seed_installed_variant(self.paths, "app", "2.35.0", with_binary=True)
        seed_running_pid(self.proc_root, self.paths, "app", 505, version="2.35.0")

        routes_36, _ = hub_routes("2.36.0", "5")
        urlopen, _ = make_router(routes_36)

        out = io.StringIO()
        rc = cli.main(
            ["update", "--mode", "app", "--yes"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            out=out,
            err=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")
        self.assertTrue(v_running.is_dir())
        self.assertFalse(v_idle.exists())
        self.assertIn("2.35.0", out.getvalue())

        # _prune_old_versions suppresses OSError when unlinking non-directory entries
        stray_file = self.paths.versions_dir("app") / "stray.tmp"
        stray_file.write_text("x", encoding="utf-8")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("ro")):
            cli._prune_old_versions(
                self.paths.versions_dir("app"),
                keep_name="2.36.0",
                proc_root=self.proc_root,
                out=io.StringIO(),
            )
        self.assertTrue(stray_file.is_file())

    def test_find_running_pids_by_variant_single_proc_scan(self) -> None:
        seed_running_pid(self.proc_root, self.paths, "app", 301, version="2.36.0")
        seed_running_pid(self.proc_root, self.paths, "app", 102, version="2.36.0", deleted=True)
        seed_running_pid(self.proc_root, self.paths, "ide", 205, version="2.9.0")
        self._add_fake_proc(999, "/usr/bin/python3")

        real_scandir = os.scandir
        proc_scans = 0

        def counting_scandir(path="."):
            nonlocal proc_scans
            if Path(path) == self.proc_root:
                proc_scans += 1
            return real_scandir(path)

        with mock.patch.object(cli.os, "scandir", side_effect=counting_scandir):
            found = cli.find_running_pids_by_variant(["app", "ide"], self.paths)
            self.assertEqual(found, {"app": [102, 301], "ide": [205]})
            self.assertEqual(proc_scans, 1)

            proc_scans = 0
            out_status = io.StringIO()
            self.assertEqual(cli.cmd_status(self.paths, out=out_status), 0)
            self.assertEqual(proc_scans, 1)
            self.assertIn("102, 301", out_status.getvalue())
            self.assertIn("205", out_status.getvalue())

            proc_scans = 0
            out_uninst = io.StringIO()
            cli.uninstall_variants(
                ["app", "ide"],
                self.paths,
                user_only=True,
                dry_run=True,
                is_tty=False,
                out=out_uninst,
            )
            self.assertEqual(proc_scans, 1)
            self.assertIn("102, 301", out_uninst.getvalue())
            self.assertIn("205", out_uninst.getvalue())

            # _prune_old_versions & _cleanup_legacy_user_dirs skip /proc when nothing to check
            proc_scans = 0
            ver_dir = self.paths.versions_dir("app") / "2.36.0"
            ver_dir.mkdir(parents=True, exist_ok=True)
            cli._prune_old_versions(
                self.paths.versions_dir("app"),
                keep_name="2.36.0",
                proc_root=self.proc_root,
            )
            cli._cleanup_legacy_user_dirs("app", self.paths)
            self.assertEqual(proc_scans, 0)

    def test_proc_helpers_unreadable_proc_empty_keys_and_symlink_roots(self) -> None:
        # 1. _collect_proc_exe_targets ignores non-numeric dirs, vanished exe, and missing proc_root
        (self.proc_root / "not-numeric").mkdir()
        (self.proc_root / "555").mkdir()  # no exe symlink
        self._add_fake_proc(666, "/usr/bin/env")
        self.assertEqual(cli._collect_proc_exe_targets(self.proc_root), ["/usr/bin/env"])
        self.assertEqual(cli._collect_proc_exe_targets(self.root / "no-proc"), [])

        # 2. find_running_pids_by_variant handles empty keys and missing proc_root
        self.assertEqual(cli.find_running_pids_by_variant([], self.paths), {})
        missing_proc_paths = dataclasses.replace(self.paths, proc_root=self.root / "no-proc")
        self.assertEqual(
            cli.find_running_pids_by_variant(["app"], missing_proc_paths), {"app": []}
        )

        # 3. _dir_roots includes resolved target for symlinks and degrades on OSError
        real_dir = self.root / "real-dir"
        real_dir.mkdir()
        sym_dir = self.root / "sym-dir"
        os.symlink(real_dir, sym_dir)
        roots = cli._dir_roots(sym_dir)
        self.assertIn(str(sym_dir), roots)
        self.assertIn(str(real_dir.resolve()), roots)
        with mock.patch.object(Path, "resolve", side_effect=OSError("loop")):
            self.assertEqual(cli._dir_roots(sym_dir), [str(sym_dir)])

        # 4. get_installed_version skips unreadable version.txt; _handle_running_processes handles []
        seed_installed_variant(self.paths, "app", "2.35.0", with_binary=False)
        with mock.patch.object(Path, "read_text", side_effect=OSError("io fail")):
            self.assertEqual(cli.get_installed_version("app", self.paths), (None, None))
        self.assertTrue(
            cli._handle_running_processes(
                "app",
                self.paths,
                defer_if_running=True,
                assume_yes=False,
                is_tty=False,
                input_fn=input,
                out=io.StringIO(),
                pids=[],
            )
        )


class TestIconExtraction(BaseUpdaterTestCase):
    def test_asar_root_and_nested_icon_extraction(self) -> None:
        for nested in (False, True):
            bundle = self.root / f"hub_{nested}"
            asar_path = bundle / "resources" / "app.asar"
            asar_path.parent.mkdir(parents=True)
            if nested:
                tree = {"icons": {"files": {"icon.png": {"size": len(FAKE_PNG), "offset": "0"}}}}
            else:
                tree = {"icon.png": {"size": len(FAKE_PNG), "offset": "0"}}
            asar_path.write_bytes(build_asar(tree, FAKE_PNG))
            extracted = cli.extract_icon("app", bundle)
            self.assertEqual(extracted, FAKE_PNG)

    def test_ide_icon_extraction(self) -> None:
        bundle = self.root / "ide_bundle"
        code_png = bundle / "resources" / "app" / "resources" / "linux" / "code.png"
        code_png.parent.mkdir(parents=True)
        code_png.write_bytes(FAKE_PNG)
        self.assertEqual(cli.extract_icon("ide", bundle), FAKE_PNG)

    def test_corrupt_asar_missing_icon_and_non_png_fail(self) -> None:
        bad_asar = self.root / "bad.asar"
        bad_asar.write_bytes(b"short")
        with self.assertRaises(cli.UpdaterError):
            cli.extract_hub_icon_from_asar(bad_asar)

        missing_asar = self.root / "missing_icon.asar"
        missing_asar.write_bytes(build_asar({"other.txt": {"size": 3, "offset": "0"}}, b"abc"))
        with self.assertRaises(cli.UpdaterError):
            cli.extract_hub_icon_from_asar(missing_asar)

        non_png_asar = self.root / "non_png.asar"
        non_png_asar.write_bytes(
            build_asar({"icon.png": {"size": 8, "offset": "0"}}, b"NOTAPNG!")
        )
        with self.assertRaises(cli.UpdaterError):
            cli.extract_hub_icon_from_asar(non_png_asar)

    def test_asar_unpacked_icon_extraction_and_missing_unpacked_file(self) -> None:
        for nested in (False, True):
            bundle = self.root / f"hub_unpacked_{nested}"
            asar_path = bundle / "resources" / "app.asar"
            asar_path.parent.mkdir(parents=True)
            if nested:
                tree = {"assets": {"files": {"icon.png": {"size": len(FAKE_PNG), "unpacked": True}}}}
                unpacked_icon = bundle / "resources" / "app.asar.unpacked" / "assets" / "icon.png"
            else:
                tree = {"icon.png": {"size": len(FAKE_PNG), "unpacked": True}}
                unpacked_icon = bundle / "resources" / "app.asar.unpacked" / "icon.png"
            asar_path.write_bytes(build_asar(tree, b""))

            with self.assertRaises(cli.UpdaterError):
                cli.extract_hub_icon_from_asar(asar_path)

            unpacked_icon.parent.mkdir(parents=True)
            unpacked_icon.write_bytes(FAKE_PNG)
            self.assertEqual(cli.extract_hub_icon_from_asar(asar_path), FAKE_PNG)

    def test_find_asar_file_uses_bfs_for_shallow_icon(self) -> None:
        deep_png = FAKE_PNG + b"-deep-node-modules"
        shallow_png = FAKE_PNG + b"-shallow-assets"
        tree = {
            "node_modules": {
                "files": {
                    "pkg": {
                        "files": {
                            "nested": {
                                "files": {
                                    "icon.png": {"size": len(deep_png), "offset": "0"},
                                }
                            }
                        }
                    }
                }
            },
            "assets": {
                "files": {
                    "icon.png": {"size": len(shallow_png), "offset": str(len(deep_png))},
                }
            },
        }
        asar_path = self.root / "bfs.asar"
        asar_path.write_bytes(build_asar(tree, deep_png + shallow_png))
        self.assertEqual(cli.extract_hub_icon_from_asar(asar_path), shallow_png)

        # Iterative BFS handles >1000-level deep subtrees without RecursionError
        deep_branch: dict[str, object] = {}
        cursor = deep_branch
        for idx in range(1200):
            nxt: dict[str, object] = {}
            cursor[f"d{idx}"] = {"files": nxt}
            cursor = nxt
        wide_map: dict[str, object] = {
            "node_modules": {"files": deep_branch},
            "assets": {"files": {"icon.png": {"size": 8, "offset": "0"}}},
        }
        located = cli._find_asar_file(wide_map, "icon.png")
        self.assertIsNotNone(located)
        assert located is not None
        self.assertEqual(located[1], Path("assets") / "icon.png")

    def test_asar_and_ide_icon_error_branches(self) -> None:
        # 1. Missing app.asar
        with self.assertRaises(cli.UpdaterError) as ctx_missing:
            cli.extract_hub_icon_from_asar(self.root / "does-not-exist.asar")
        self.assertIn("not found", str(ctx_missing.exception))

        # 2. Invalid ASAR header sizes (header_size < 8, json_size > file, payload_base > file)
        header_cases = (
            ("small_header", struct.pack("<IIII", 4, 4, 0, 0) + b"{}"),
            ("json_overflow", struct.pack("<IIII", 4, 16, 12, 999) + b"{}"),
            ("payload_overflow", struct.pack("<IIII", 4, 999, 12, 2) + b"{}"),
        )
        for label, raw in header_cases:
            with self.subTest(asar_header=label):
                p = self.root / f"{label}.asar"
                p.write_bytes(raw)
                with self.assertRaises(cli.UpdaterError) as ctx:
                    cli.extract_hub_icon_from_asar(p)
                self.assertIn("Invalid ASAR header sizes", str(ctx.exception))

        # 3. Malformed UTF-8 and malformed JSON in ASAR header
        def _pack_raw_header(raw_json: bytes, payload: bytes = b"") -> bytes:
            pad = (4 - (len(raw_json) % 4)) % 4
            padded = raw_json + (b"\x00" * pad)
            header_payload_size = 4 + len(padded)
            header_size = 4 + header_payload_size
            return struct.pack("<IIII", 4, header_size, header_payload_size, len(raw_json)) + padded + payload

        for label, raw_json in (("bad_utf8", b"\xff\xfe"), ("bad_json", b"{not-json")):
            with self.subTest(asar_json=label):
                p = self.root / f"{label}.asar"
                p.write_bytes(_pack_raw_header(raw_json))
                with self.assertRaises(cli.UpdaterError) as ctx:
                    cli.extract_hub_icon_from_asar(p)
                self.assertIn("Malformed ASAR header JSON", str(ctx.exception))

        # 4. Non-dict header JSON or missing 'files' map
        for label, raw_json in (("list_header", b"[]"), ("no_files", b'{"other": {}}')):
            with self.subTest(asar_files=label):
                p = self.root / f"{label}.asar"
                p.write_bytes(_pack_raw_header(raw_json))
                with self.assertRaises(cli.UpdaterError) as ctx:
                    cli.extract_hub_icon_from_asar(p)
                self.assertIn("missing 'files'", str(ctx.exception))

        # 5. Invalid entry metadata (zero size, missing offset), invalid offset, out-of-bounds slice
        entry_cases = (
            ("zero_size", {"icon.png": {"size": 0, "offset": "0"}}, b"1234", "Invalid ASAR entry metadata"),
            ("no_offset", {"icon.png": {"size": 4}}, b"1234", "Invalid ASAR entry metadata"),
            ("bad_offset", {"icon.png": {"size": 4, "offset": "not-an-int"}}, b"1234", "Invalid ASAR offset"),
            ("neg_offset", {"icon.png": {"size": 4, "offset": "-1"}}, b"1234", "out of bounds"),
            ("oob_slice", {"icon.png": {"size": 100, "offset": "0"}}, b"1234", "out of bounds"),
        )
        for label, tree, payload, expected_msg in entry_cases:
            with self.subTest(asar_entry=label):
                p = self.root / f"{label}.asar"
                p.write_bytes(build_asar(tree, payload))
                with self.assertRaises(cli.UpdaterError) as ctx:
                    cli.extract_hub_icon_from_asar(p)
                self.assertIn(expected_msg, str(ctx.exception))

        # 6. IDE missing code.png, non-PNG code.png, and unsupported variant
        empty_ide = self.root / "ide-no-icon"
        empty_ide.mkdir()
        with self.assertRaises(cli.UpdaterError) as ctx_ide_missing:
            cli.extract_icon("ide", empty_ide)
        self.assertIn("IDE icon not found", str(ctx_ide_missing.exception))

        bad_code_png = empty_ide / "resources" / "app" / "resources" / "linux" / "code.png"
        bad_code_png.parent.mkdir(parents=True)
        bad_code_png.write_bytes(b"NOT_A_PNG")
        with self.assertRaises(cli.UpdaterError) as ctx_ide_png:
            cli.extract_icon("ide", empty_ide)
        self.assertIn("not a valid PNG", str(ctx_ide_png.exception))

        with self.assertRaises(cli.UpdaterError) as ctx_variant:
            cli.extract_icon("unknown", empty_ide)
        self.assertIn("Unsupported variant", str(ctx_variant.exception))

    def test_asar_and_icon_security_hardening_bounds_depth_keys_and_symlinks(self) -> None:
        # 1. Invalid pickle magic (must be 4)
        bad_magic = self.root / "bad-magic.asar"
        bad_magic.write_bytes(struct.pack("<IIII", 8, 12, 8, 2) + b"{}\x00\x00")
        with self.assertRaises(cli.UpdaterError) as magic_ctx:
            cli.extract_hub_icon_from_asar(bad_magic)
        self.assertIn("pickle magic", str(magic_ctx.exception))

        # 2. json_size > header_size - 8 (even when file is large enough to hold 16 + json_size)
        bad_json_fit = self.root / "json-exceeds-header.asar"
        bad_json_fit.write_bytes(struct.pack("<IIII", 4, 16, 12, 12) + (b" " * 32))
        with self.assertRaises(cli.UpdaterError) as fit_ctx:
            cli.extract_hub_icon_from_asar(bad_json_fit)
        self.assertIn("Invalid ASAR header sizes", str(fit_ctx.exception))

        # 3. Oversized json_size > MAX_ASAR_HEADER_BYTES rejected BEFORE reading header
        oversized_hdr = self.root / "oversized-header.asar"
        huge_json_size = cli.MAX_ASAR_HEADER_BYTES + 4
        oversized_hdr.write_bytes(
            struct.pack("<IIII", 4, huge_json_size + 8, huge_json_size + 4, huge_json_size)
            + b"{}"
        )
        with self.assertRaises(cli.UpdaterError) as hdr_ctx:
            cli.extract_hub_icon_from_asar(oversized_hdr)
        self.assertIn("maximum allowed size", str(hdr_ctx.exception))

        # 4. Boolean size/offset, float offset, and oversized packed icon rejected
        bad_meta_cases = (
            ("bool_size", {"icon.png": {"size": True, "offset": "0"}}, "Invalid ASAR entry metadata"),
            ("bool_offset", {"icon.png": {"size": 8, "offset": True}}, "Invalid ASAR entry metadata"),
            ("float_offset", {"icon.png": {"size": 8, "offset": 1.5}}, "Invalid ASAR offset"),
            (
                "oversized_packed_icon",
                {"icon.png": {"size": cli.MAX_ICON_BYTES + 1, "offset": "0"}},
                "maximum allowed size",
            ),
        )
        for label, tree, expected_msg in bad_meta_cases:
            with self.subTest(bad_meta=label):
                p = self.root / f"{label}.asar"
                p.write_bytes(build_asar(tree, FAKE_PNG))
                with self.assertRaises(cli.UpdaterError) as ctx:
                    cli.extract_hub_icon_from_asar(p)
                self.assertIn(expected_msg, str(ctx.exception))

        # 5. Nesting depth > MAX_ASAR_DEPTH raises UpdaterError
        deep_tree: dict[str, object] = {}
        cursor = deep_tree
        for idx in range(cli.MAX_ASAR_DEPTH + 1):
            nxt: dict[str, object] = {}
            cursor[f"d{idx}"] = {"files": nxt}
            cursor = nxt
        cursor["icon.png"] = {"size": len(FAKE_PNG), "offset": "0"}
        with self.assertRaises(cli.UpdaterError) as depth_ctx:
            cli._find_asar_file(deep_tree, "icon.png")
        self.assertIn("maximum depth", str(depth_ctx.exception))

        # 6. Traversal / invalid ASAR entry keys rejected
        for bad_key in ("..", ".", "", "/tmp", "a/b", "a\\b", "a\x00b"):
            with self.subTest(bad_key=bad_key):
                bad_key_asar = self.root / f"bad-key-{abs(hash(bad_key))}.asar"
                bad_key_asar.write_bytes(
                    build_asar({bad_key: {"files": {"icon.png": {"unpacked": True}}}}, b"")
                )
                with self.assertRaises(cli.UpdaterError) as key_ctx:
                    cli.extract_hub_icon_from_asar(bad_key_asar)
                self.assertIn("Invalid ASAR entry name", str(key_ctx.exception))

        # 7. Symlinked app.asar, resources/, app.asar.unpacked, unpacked icon.png, and oversized unpacked icon
        outside_png = self.root / "outside.png"
        outside_png.write_bytes(FAKE_PNG)
        outside_asar = self.root / "outside.asar"
        outside_asar.write_bytes(
            build_asar({"icon.png": {"size": len(FAKE_PNG), "offset": "0"}}, FAKE_PNG)
        )

        # Symlinked app.asar
        sym_asar_bundle = self.root / "bundle-sym-asar"
        (sym_asar_bundle / "resources").mkdir(parents=True)
        (sym_asar_bundle / "resources" / "app.asar").symlink_to(outside_asar)
        with self.assertRaises(cli.UpdaterError):
            cli.extract_icon("app", sym_asar_bundle)

        # Symlinked resources/ dir
        sym_res_bundle = self.root / "bundle-sym-res"
        sym_res_bundle.mkdir()
        outside_res = self.root / "outside-res"
        outside_res.mkdir()
        (outside_res / "app.asar").write_bytes(outside_asar.read_bytes())
        (sym_res_bundle / "resources").symlink_to(outside_res)
        with self.assertRaises(cli.UpdaterError):
            cli.extract_icon("app", sym_res_bundle)

        # Symlinked app.asar.unpacked
        unpacked_bundle = self.root / "bundle-sym-unpacked"
        (unpacked_bundle / "resources").mkdir(parents=True)
        asar_unp = unpacked_bundle / "resources" / "app.asar"
        asar_unp.write_bytes(build_asar({"icon.png": {"size": len(FAKE_PNG), "unpacked": True}}, b""))
        outside_unpacked = self.root / "outside-unpacked"
        outside_unpacked.mkdir()
        (outside_unpacked / "icon.png").write_bytes(FAKE_PNG)
        (unpacked_bundle / "resources" / "app.asar.unpacked").symlink_to(outside_unpacked)
        with self.assertRaises(cli.UpdaterError):
            cli.extract_icon("app", unpacked_bundle)

        # Symlinked unpacked icon.png
        (unpacked_bundle / "resources" / "app.asar.unpacked").unlink()
        unpacked_dir = unpacked_bundle / "resources" / "app.asar.unpacked"
        unpacked_dir.mkdir()
        (unpacked_dir / "icon.png").symlink_to(outside_png)
        with self.assertRaises(cli.UpdaterError):
            cli.extract_icon("app", unpacked_bundle)

        # Oversized unpacked icon.png (sparse truncate, zero disk allocation)
        (unpacked_dir / "icon.png").unlink()
        huge_unpacked = unpacked_dir / "icon.png"
        huge_unpacked.write_bytes(FAKE_PNG)
        os.truncate(huge_unpacked, cli.MAX_ICON_BYTES + 1)
        with self.assertRaises(cli.UpdaterError) as unp_size_ctx:
            cli.extract_icon("app", unpacked_bundle)
        self.assertIn("maximum allowed size", str(unp_size_ctx.exception))

        # 8. Symlinked IDE code.png and oversized IDE code.png
        ide_bundle = self.root / "ide-hardening"
        ide_linux = ide_bundle / "resources" / "app" / "resources" / "linux"
        ide_linux.mkdir(parents=True)
        (ide_linux / "code.png").symlink_to(outside_png)
        with self.assertRaises(cli.UpdaterError):
            cli.extract_icon("ide", ide_bundle)

        (ide_linux / "code.png").unlink()
        huge_ide_icon = ide_linux / "code.png"
        huge_ide_icon.write_bytes(FAKE_PNG)
        os.truncate(huge_ide_icon, cli.MAX_ICON_BYTES + 1)
        with self.assertRaises(cli.UpdaterError) as ide_size_ctx:
            cli.extract_icon("ide", ide_bundle)
        self.assertIn("maximum allowed size", str(ide_size_ctx.exception))

        # 9. Short reads in ASAR prefix/header/payload raise UpdaterError cleanly
        valid_asar = self.root / "short-read.asar"
        valid_asar.write_bytes(
            build_asar({"icon.png": {"size": len(FAKE_PNG), "offset": "0"}}, FAKE_PNG)
        )
        real_open = open

        class ShortReadFile:
            def __init__(self, inner: io.BufferedReader, truncate_call: int) -> None:
                self._inner = inner
                self._truncate_call = truncate_call
                self._calls = 0

            def fileno(self) -> int:
                return self._inner.fileno()

            def seek(self, pos: int, whence: int = 0) -> int:
                return self._inner.seek(pos, whence)

            def read(self, n: int = -1) -> bytes:
                self._calls += 1
                data = self._inner.read(n)
                if self._calls == self._truncate_call:
                    return data[:-1]
                return data

            def __enter__(self) -> ShortReadFile:
                return self

            def __exit__(self, *args: object) -> None:
                self._inner.close()

        expected_msgs = {
            1: "Corrupt or truncated ASAR archive",
            2: "Corrupt or truncated ASAR header",
            3: "Truncated ASAR icon.png payload",
        }
        for call_idx, expected_msg in expected_msgs.items():
            with self.subTest(short_read_call=call_idx):
                def _open_short(
                    p: object, mode: str = "r", *a: object, _idx: int = call_idx, **kw: object
                ) -> object:
                    if Path(str(p)) == valid_asar and "b" in mode:
                        return ShortReadFile(real_open(p, mode, *a, **kw), _idx)
                    return real_open(p, mode, *a, **kw)

                with (
                    mock.patch("builtins.open", side_effect=_open_short),
                    self.assertRaises(cli.UpdaterError) as short_ctx,
                ):
                    cli.extract_hub_icon_from_asar(valid_asar)
                self.assertIn(expected_msg, str(short_ctx.exception))


class TestDesktopIntegration(BaseUpdaterTestCase):
    def test_desktop_entry_content_and_v1_coexistence(self) -> None:
        # User legacy v1.x desktop
        self.paths.applications_dir.mkdir(parents=True)
        user_legacy = self.paths.desktop_path("app")
        user_legacy.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/bin\n", encoding="utf-8")

        # System legacy v1.x desktop for IDE
        sys_ide = self.sys_apps / "antigravity-ide.desktop"
        sys_ide.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/ide\n", encoding="utf-8")

        repo_app = cli.write_desktop_integration("app", self.paths)
        repo_ide = cli.write_desktop_integration("ide", self.paths)

        self.assertTrue(repo_app)
        self.assertTrue(repo_ide)
        self.assertTrue((self.paths.applications_dir / "antigravity-legacy.desktop").is_file())
        self.assertTrue((self.paths.applications_dir / "antigravity-ide-legacy.desktop").is_file())

        app_desktop = self.paths.desktop_path("app").read_text(encoding="utf-8")
        self.assertIn("StartupWMClass=Antigravity", app_desktop)
        self.assertIn("Icon=antigravity", app_desktop)
        self.assertIn(cli.WAYLAND_FLAGS, app_desktop)
        self.assertIn("Actions=new-empty-window;", app_desktop)

        ide_desktop = self.paths.desktop_path("ide").read_text(encoding="utf-8")
        self.assertIn("StartupWMClass=antigravity-ide", ide_desktop)
        self.assertIn("Icon=antigravity-ide", ide_desktop)

    def test_path_contains_bin_dir_normalizes_trailing_slashes(self) -> None:
        bin_str = str(self.paths.bin_dir)
        for path_value in (
            bin_str,
            f"/usr/bin:{bin_str}/",
            f"/usr/bin:{bin_str}///",
            "/usr/bin:~/.local/bin",
            "/usr/bin:~/.local/bin/",
        ):
            self.assertTrue(
                cli._path_contains_bin_dir(self.paths.bin_dir, {"PATH": path_value}),
                f"Expected PATH={path_value!r} to match {bin_str}",
            )

        for env in ({}, {"PATH": ""}, {"PATH": "/usr/bin:~/.local/bin2"}, {"PATH": f"{bin_str}2"}):
            self.assertFalse(
                cli._path_contains_bin_dir(self.paths.bin_dir, env),
                f"Expected env={env!r} not to match {bin_str}",
            )

    def test_desktop_exec_escaping_spaces_percent_quotes_and_control_chars(self) -> None:
        # Plain safe path stays unquoted
        plain = Path("/home/user/.local/bin/antigravity")
        self.assertEqual(cli._format_desktop_exec_arg(plain), str(plain))

        # Percent alone is escaped to %%
        pct = Path("/home/100%/.local/bin/antigravity")
        self.assertEqual(cli._format_desktop_exec_arg(pct), "/home/100%%/.local/bin/antigravity")

        # Spaces are double-quoted; quotes, $, `, \ are escaped per Desktop Entry Spec
        spaced = Path('/home/my user/a"b$c`d\\e%f/.local/bin/antigravity')
        formatted = cli._format_desktop_exec_arg(spaced)
        self.assertTrue(formatted.startswith('"') and formatted.endswith('"'))
        self.assertIn("%%f", formatted)
        self.assertIn('\\\\"', formatted)
        self.assertIn("\\\\$", formatted)
        self.assertIn("\\\\`", formatted)
        self.assertIn("\\\\\\\\", formatted)

        # render_desktop_entry escapes both bin_path and cli_path
        spaced_cli = Path("/home/my user/.local/bin/antigravity-update")
        rendered = cli.render_desktop_entry(
            cli.VARIANTS["app"],
            Path("/home/my user/.local/bin/antigravity"),
            cli_path=spaced_cli,
        )
        self.assertIn(f'Exec="/home/my user/.local/bin/antigravity" {cli.WAYLAND_FLAGS} %F', rendered)
        self.assertIn(
            f'Exec="/home/my user/.local/bin/antigravity" {cli.WAYLAND_FLAGS} --new-window %F',
            rendered,
        )
        self.assertIn('Exec="/home/my user/.local/bin/antigravity-update" launch-update --mode app', rendered)

        # Control characters (\n, \r, \x00) are rejected with UpdaterError
        for bad in ("/home/u\n/bin", "/home/u\r/bin", "/home/u\x00/bin"):
            with self.subTest(bad=bad), self.assertRaises(cli.UpdaterError):
                cli._format_desktop_exec_arg(Path(bad))

    def test_fresh_install_prints_preserved_v1_legacy_desktop_notice(self) -> None:
        self.paths.applications_dir.mkdir(parents=True, exist_ok=True)
        self.paths.desktop_path("app").write_text(
            "[Desktop Entry]\nExec=/usr/share/antigravity/antigravity\n",
            encoding="utf-8",
        )
        routes, _ = hub_routes("2.36.0", "1")
        urlopen, _ = make_router(routes)
        out = io.StringIO()
        rc = cli.install_or_update_variant(
            "app",
            self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=out,
        )
        self.assertEqual(rc, 0)
        self.assertIn(
            "Preserved legacy v1.x launcher as antigravity-legacy.desktop.", out.getvalue()
        )


class TestRefreshDesktopCaches(BaseUpdaterTestCase):
    isolate_desktop_caches = False

    def test_refresh_desktop_caches_passes_double_dash_and_skips_when_tools_missing(self) -> None:
        hicolor = self.paths.xdg_data_home / "icons" / "hicolor"
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        # 1. Missing tools -> 0 calls
        with (
            mock.patch.object(cli.shutil, "which", return_value=None),
            mock.patch.object(cli.subprocess, "run", side_effect=fake_run),
        ):
            cli._refresh_desktop_caches(self.paths)
        self.assertEqual(recorded, [])

        # 2. Both tools present, hicolor missing -> only update-desktop-database runs
        with (
            mock.patch.object(cli.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            mock.patch.object(cli.subprocess, "run", side_effect=fake_run),
        ):
            cli._refresh_desktop_caches(self.paths)
        self.assertEqual(
            recorded,
            [["update-desktop-database", "--", str(self.paths.applications_dir)]],
        )

        # 3. Both tools and hicolor present -> both run with '--'
        recorded.clear()
        hicolor.mkdir(parents=True)
        with (
            mock.patch.object(cli.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            mock.patch.object(cli.subprocess, "run", side_effect=fake_run),
        ):
            cli._refresh_desktop_caches(self.paths)

        self.assertEqual(
            recorded,
            [
                ["update-desktop-database", "--", str(self.paths.applications_dir)],
                ["gtk-update-icon-cache", "-f", "-t", "--", str(hicolor)],
            ],
        )


class TestSelfUpdate(BaseUpdaterTestCase):
    def test_self_update_success_and_atomic_chmod(self) -> None:
        target = self.root / "antigravity-update"
        target.write_text("#!/usr/bin/env python3\nVERSION = '0.1.0'\n", encoding="utf-8")
        new_script = b"#!/usr/bin/env python3\nVERSION = '9.9.0'\nprint('ok')\n"
        new_sha = hashlib.sha256(new_script).hexdigest()

        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v9.9.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v9.9.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v9.9.0",
                "assets": [
                    {"name": "SHA256SUMS", "browser_download_url": sums_url},
                    {"name": "antigravity-update", "browser_download_url": bin_url},
                ],
            }
        ).encode()
        sums_body = f"{new_sha}  antigravity-update\n".encode()
        urlopen, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (sums_body, None),
                bin_url: (new_script, {"Content-Length": str(len(new_script))}),
            }
        )

        rc = cli.self_update(
            target_script=target,
            env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
            urlopen=urlopen,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(target.read_bytes(), new_script)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

    def test_self_update_rejects_bad_sha_missing_entry_and_syntax_error(self) -> None:
        target = self.root / "antigravity-update"
        original = b"#!/usr/bin/env python3\nVERSION = '0.1.0'\n"
        target.write_bytes(original)

        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v9.9.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v9.9.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v9.9.0",
                "assets": [
                    {"name": "SHA256SUMS", "browser_download_url": sums_url},
                    {"name": "antigravity-update", "browser_download_url": bin_url},
                ],
            }
        ).encode()

        # 1. Mismatched SHA-256
        urlopen, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (f"{'f' * 64}  antigravity-update\n".encode(), None),
                bin_url: (b"print('hi')\n", None),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen,
                out=io.StringIO(),
            )
        self.assertEqual(target.read_bytes(), original)

        # 2. Missing entry in SHA256SUMS
        urlopen, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (f"{'a' * 64}  other-file\n".encode(), None),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen,
                out=io.StringIO(),
            )

        # 3. Non-UTF-8 SHA256SUMS
        urlopen, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (b"\xff\xfe invalid utf-8", None),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen,
                out=io.StringIO(),
            )
        self.assertEqual(target.read_bytes(), original)

        # 4. Python SyntaxError
        bad_py = b"def broken(:\n"
        bad_sha = hashlib.sha256(bad_py).hexdigest()
        urlopen, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (f"{bad_sha}  antigravity-update\n".encode(), None),
                bin_url: (bad_py, None),
            }
        )
        with self.assertRaises(cli.UpdaterError):
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen,
                out=io.StringIO(),
            )
        self.assertEqual(target.read_bytes(), original)
        leftover_tmps = [p for p in target.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftover_tmps, [])

    def test_self_update_already_latest_and_dry_run(self) -> None:
        target = self.root / "antigravity-update"
        original = b"original\n"
        target.write_bytes(original)
        api_url = "https://api.github.com/repos/test/repo/releases/latest"

        same_json = json.dumps({"tag_name": f"v{cli.VERSION}", "assets": []}).encode()
        urlopen, _ = make_router({api_url: (same_json, None)})
        rc = cli.self_update(
            target_script=target,
            env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
            urlopen=urlopen,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(target.read_bytes(), original)

        newer_json = json.dumps({"tag_name": "v9.9.9", "assets": []}).encode()
        urlopen_new, _ = make_router({api_url: (newer_json, None)})
        out = io.StringIO()
        rc_dry = cli.self_update(
            target_script=target,
            dry_run=True,
            env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
            urlopen=urlopen_new,
            out=out,
        )
        self.assertEqual(rc_dry, 0)
        self.assertIn("[dry-run]", out.getvalue())
        self.assertEqual(target.read_bytes(), original)

    def test_self_update_fchmod_fsync_and_cleans_stale_tmps(self) -> None:
        target = self.root / "antigravity-update"
        target.write_text("#!/usr/bin/env python3\nVERSION = '0.1.0'\n", encoding="utf-8")
        stale_tmp = self.root / f".{target.name}.99999.deadbeef0000.tmp"
        stale_tmp.write_bytes(b"partial")
        unrelated_tmp = self.root / ".other-tool.1234.tmp"
        unrelated_tmp.write_bytes(b"keep")

        new_script = b"#!/usr/bin/env python3\nVERSION = '9.9.0'\nprint('ok')\n"
        new_sha = hashlib.sha256(new_script).hexdigest()

        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v9.9.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v9.9.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v9.9.0",
                "assets": [
                    {"name": "SHA256SUMS", "browser_download_url": sums_url},
                    {"name": "antigravity-update", "browser_download_url": bin_url},
                ],
            }
        ).encode()
        sums_body = f"{new_sha}  antigravity-update\n".encode()
        urlopen, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (sums_body, None),
                bin_url: (new_script, {"Content-Length": str(len(new_script))}),
            }
        )

        # dry_run does not remove stale .tmp files
        rc_dry = cli.self_update(
            target_script=target,
            dry_run=True,
            env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
            urlopen=urlopen,
            out=io.StringIO(),
        )
        self.assertEqual(rc_dry, 0)
        self.assertTrue(stale_tmp.is_file())

        # Real self_update cleans stale tmp and calls fchmod(0o755) + fsync before os.replace
        events: list[str] = []
        real_fchmod = os.fchmod
        real_fsync = os.fsync
        real_replace = os.replace

        def spy_fchmod(fd: int, mode: int) -> None:
            events.append(f"fchmod:{oct(mode)}")
            real_fchmod(fd, mode)

        def spy_fsync(fd: int) -> None:
            events.append("fsync")
            real_fsync(fd)

        def spy_replace(src: os.PathLike[str] | str, dst: os.PathLike[str] | str) -> None:
            events.append("replace")
            real_replace(src, dst)

        with mock.patch.object(cli.os, "fchmod", side_effect=spy_fchmod), mock.patch.object(
            cli.os, "fsync", side_effect=spy_fsync
        ), mock.patch.object(cli.os, "replace", side_effect=spy_replace):
            rc = cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen,
                out=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        self.assertFalse(stale_tmp.exists())
        self.assertTrue(unrelated_tmp.is_file())
        self.assertEqual(events, ["fchmod:0o755", "fsync", "replace"])
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

    def test_self_update_validates_release_repo(self) -> None:
        target = self.root / "antigravity-update"
        target.write_text("#!/usr/bin/env python3\nVERSION = '0.1.0'\n", encoding="utf-8")

        urlopen_never, seen_bad = make_router({})
        for bad_repo in (
            "../x",
            "./x",
            "x/..",
            "x/.",
            "a/b/c",
            "bad repo",
            "owner/repo?q=1",
            "owner/repo#frag",
            "owner/repo\n",
            " ",
        ):
            with self.subTest(repo=bad_repo):
                with self.assertRaises(cli.UpdaterError) as ctx:
                    cli.self_update(
                        target_script=target,
                        env={"ANTIGRAVITY_RELEASE_REPO": bad_repo},
                        urlopen=urlopen_never,
                        out=io.StringIO(),
                    )
                self.assertIn("ANTIGRAVITY_RELEASE_REPO", str(ctx.exception))
        self.assertEqual(seen_bad, [])

        # Valid custom owner/repo resolves to expected GitHub API URL
        api_url = "https://api.github.com/repos/custom-org/custom.repo/releases/latest"
        same_json = json.dumps({"tag_name": f"v{cli.VERSION}", "assets": []}).encode()
        urlopen_ok, seen_ok = make_router({api_url: (same_json, None)})
        rc = cli.self_update(
            target_script=target,
            env={"ANTIGRAVITY_RELEASE_REPO": "custom-org/custom.repo"},
            urlopen=urlopen_ok,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(seen_ok, [api_url])

    def test_parse_sha256sums_comments_prefixes_and_uppercase_hex(self) -> None:
        upper_sha = "A1B2C3D4" * 8
        content = (
            "\n"
            "# release checksums\n"
            "malformed-single-token-line\n"
            f"{'0' * 64}  other-file\n"
            f"{upper_sha} *./antigravity-update\n"
        )
        self.assertEqual(cli.parse_sha256sums(content, "antigravity-update"), upper_sha.lower())
        self.assertEqual(
            cli.parse_sha256sums(f"{upper_sha}  ./antigravity-update\n", "antigravity-update"),
            upper_sha.lower(),
        )
        self.assertEqual(
            cli.parse_sha256sums(f"{upper_sha} *antigravity-update\n", "antigravity-update"),
            upper_sha.lower(),
        )

    def test_self_update_github_payload_errors_and_non_utf8_script(self) -> None:
        target = self.root / "antigravity-update"
        original = b"#!/usr/bin/env python3\nVERSION = '0.1.0'\n"
        target.write_bytes(original)
        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v9.9.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v9.9.0/antigravity-update"

        # _cleanup_stale_self_update_tmps on absent parent is a safe no-op
        cli._cleanup_stale_self_update_tmps(self.root / "no-parent" / "antigravity-update")

        malformed_releases = (
            ("non_dict", json.dumps(["not-a-dict"]).encode(), "Unexpected GitHub release payload"),
            ("missing_tag", json.dumps({"assets": []}).encode(), "missing tag_name"),
            ("missing_assets", json.dumps({"tag_name": "v9.9.0"}).encode(), "missing assets list"),
            (
                "missing_sums_asset",
                json.dumps(
                    {
                        "tag_name": "v9.9.0",
                        "assets": [{"name": "antigravity-update", "browser_download_url": bin_url}],
                    }
                ).encode(),
                "missing SHA256SUMS asset",
            ),
            (
                "missing_script_asset",
                json.dumps(
                    {
                        "tag_name": "v9.9.0",
                        "assets": [{"name": "SHA256SUMS", "browser_download_url": sums_url}],
                    }
                ).encode(),
                "missing antigravity-update asset",
            ),
        )
        for label, payload, expected in malformed_releases:
            with self.subTest(case=label):
                urlopen, _ = make_router({api_url: (payload, None)})
                with self.assertRaises(cli.UpdaterError) as ctx:
                    cli.self_update(
                        target_script=target,
                        env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                        urlopen=urlopen,
                        out=io.StringIO(),
                    )
                self.assertIn(expected, str(ctx.exception))

        # Non-UTF-8 downloaded script with valid SHA-256 fails syntax/decode check cleanly
        bad_bytes = b"\xff\xfe\x00not-utf8"
        bad_sha = hashlib.sha256(bad_bytes).hexdigest()
        release_json = json.dumps(
            {
                "tag_name": "v9.9.0",
                "assets": [
                    {"name": "SHA256SUMS", "browser_download_url": sums_url},
                    {"name": "antigravity-update", "browser_download_url": bin_url},
                ],
            }
        ).encode()
        urlopen_utf8, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (f"{bad_sha}  antigravity-update\n".encode(), None),
                bin_url: (bad_bytes, None),
            }
        )
        with self.assertRaises(cli.UpdaterError) as ctx_utf8:
            cli.self_update(
                target_script=target,
                env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
                urlopen=urlopen_utf8,
                out=io.StringIO(),
            )
        self.assertIn("syntax check", str(ctx_utf8.exception))
        self.assertEqual(target.read_bytes(), original)

    def test_main_self_update_success_dry_run_and_error(self) -> None:
        target = self.root / "bin" / "antigravity-update"
        target.parent.mkdir(parents=True)
        original = b"#!/usr/bin/env python3\nVERSION = '0.1.0'\n"
        target.write_bytes(original)

        new_script = b"#!/usr/bin/env python3\nVERSION = '9.9.0'\n"
        new_sha = hashlib.sha256(new_script).hexdigest()
        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v9.9.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v9.9.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v9.9.0",
                "assets": [
                    {"name": "SHA256SUMS", "browser_download_url": sums_url},
                    {"name": "antigravity-update", "browser_download_url": bin_url},
                ],
            }
        ).encode()
        urlopen, _ = make_router(
            {
                api_url: (release_json, None),
                sums_url: (f"{new_sha}  antigravity-update\n".encode(), None),
                bin_url: (new_script, None),
            }
        )

        # 1. --dry-run does not create lock or modify target_script
        out_dry = io.StringIO()
        rc_dry = cli.main(
            ["self-update", "--dry-run"],
            paths=self.paths,
            target_script=target,
            env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
            urlopen=urlopen,
            is_tty=False,
            out=out_dry,
            err=io.StringIO(),
        )
        self.assertEqual(rc_dry, 0)
        self.assertIn("[dry-run]", out_dry.getvalue())
        self.assertFalse(self.paths.lock_path.exists())
        self.assertEqual(target.read_bytes(), original)

        # 2. Real self-update updates target_script with mode 0o755
        out_real = io.StringIO()
        rc_real = cli.main(
            ["self-update"],
            paths=self.paths,
            target_script=target,
            env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
            urlopen=urlopen,
            is_tty=False,
            out=out_real,
            err=io.StringIO(),
        )
        self.assertEqual(rc_real, 0)
        self.assertEqual(target.read_bytes(), new_script)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

        # 3. Error from GitHub release returns exit code 1 cleanly
        urlopen_bad, _ = make_router({api_url: (b"{}", None)})
        err_out = io.StringIO()
        rc_err = cli.main(
            ["self-update"],
            paths=self.paths,
            target_script=target,
            env={"ANTIGRAVITY_RELEASE_API_URL": api_url},
            urlopen=urlopen_bad,
            is_tty=False,
            out=io.StringIO(),
            err=err_out,
        )
        self.assertEqual(rc_err, 1)
        self.assertIn("tag_name", err_out.getvalue())


class TestCLIErgonomics(BaseUpdaterTestCase):
    def test_agent_alias_user_flag_dry_run_and_non_tty_error(self) -> None:
        # Non-TTY install without --mode exits non-zero
        err = io.StringIO()
        rc_err = cli.main(
            ["install"],
            paths=self.paths,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=err,
        )
        self.assertEqual(rc_err, 1)
        self.assertIn("--mode is required", err.getvalue())

        # --mode agent + --user + --dry-run writes no files
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "1"}).encode()
        urlopen, _ = make_router({cli.HUB_RELEASES_URL: (rel_json, None)})
        out = io.StringIO()
        rc = cli.main(
            ["install", "--mode", "agent", "--user", "--dry-run"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            env={},
            is_tty=False,
            out=out,
            err=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertIn("[dry-run]", out.getvalue())
        self.assertFalse(self.paths.variant_root("app").exists())
        self.assertFalse(self.paths.lock_path.exists())

    def _seed_installed_variant(self, variant_key: str, version: str) -> Path:
        return seed_installed_variant(self.paths, variant_key, version, with_binary=False)

    def test_main_check_json_and_human_output(self) -> None:
        self._seed_installed_variant("app", "2.36.0")
        app_r, _ = hub_routes("2.36.0", "10", include_download=False)
        ide_r, _ = ide_routes("2.9.0", "20", sha256="a" * 64, include_download=False)
        urlopen, _ = make_router({**app_r, **ide_r})

        json_out = io.StringIO()
        rc_json = cli.main(
            ["check", "--json"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            env={},
            is_tty=False,
            out=json_out,
            err=io.StringIO(),
        )
        self.assertEqual(rc_json, 0)
        payload = json.loads(json_out.getvalue())
        self.assertEqual(len(payload), 2)
        by_variant = {item["variant"]: item for item in payload}
        self.assertEqual(
            by_variant["app"],
            {
                "variant": "app",
                "name": cli.VARIANTS["app"].pretty_name,
                "installed": "2.36.0",
                "latest": "2.36.0",
                "update_available": False,
                "path": str(self.paths.current_link("app")),
            },
        )
        self.assertEqual(
            by_variant["ide"],
            {
                "variant": "ide",
                "name": cli.VARIANTS["ide"].pretty_name,
                "installed": None,
                "latest": "2.9.0",
                "update_available": True,
                "path": None,
            },
        )

        human_out = io.StringIO()
        rc_human = cli.main(
            ["check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            env={},
            is_tty=False,
            out=human_out,
            err=io.StringIO(),
        )
        self.assertEqual(rc_human, 0)
        text = human_out.getvalue()
        self.assertIn("Antigravity: installed=2.36.0, latest=2.36.0 (up to date)", text)
        self.assertIn("Antigravity IDE: installed=not installed, latest=2.9.0 (update available)", text)
        self.assertNotIn(" ".join(("Antigravity", "2.0")), text)

    def test_main_status_reports_variants_pids_and_timer_state(self) -> None:
        self._seed_installed_variant("app", "2.36.0")
        seed_running_pid(self.proc_root, self.paths, "app", 4242, version="2.36.0")

        out = io.StringIO()
        rc = cli.main(
            ["status"],
            paths=self.paths,
            env={},
            is_tty=False,
            out=out,
            err=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn(f"antigravity-update {cli.VERSION}", text)
        self.assertIn(
            f"Antigravity (app): 2.36.0 at {self.paths.current_link('app')} (running PIDs: 4242)",
            text,
        )
        self.assertNotIn(" ".join(("Antigravity", "2.0")), text)
        self.assertIn("Antigravity IDE (ide): not installed (running PIDs: none)", text)
        self.assertIn("Auto-update: disabled", text)
        self.assertIn("Background timer: not installed", text)

    def test_main_update_mode_all_empty_and_installed_only(self) -> None:
        urlopen_empty, seen_empty = make_router({})
        out_empty = io.StringIO()
        rc_empty = cli.main(
            ["update", "--mode", "all"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_empty,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=out_empty,
            err=io.StringIO(),
        )
        self.assertEqual(rc_empty, 0)
        self.assertIn("No Antigravity variants are currently installed.", out_empty.getvalue())
        self.assertEqual(seen_empty, [])
        self.assertFalse(self.paths.lock_path.exists())

        self._seed_installed_variant("app", "2.35.0")
        routes, _ = hub_routes("2.36.0", "77")
        urlopen, seen = make_router(routes)
        rc_upgrade = cli.main(
            ["update", "--mode", "all"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertEqual(rc_upgrade, 0)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")
        self.assertIsNone(cli.get_installed_version("ide", self.paths)[0])
        self.assertNotIn(cli.IDE_RELEASES_URL, seen)

    def test_cmd_check_all_uses_two_parallel_http_calls_with_deterministic_order_and_errors(
        self,
    ) -> None:
        self._seed_installed_variant("app", "2.37.0")  # newer than upstream 2.36.0 -> up to date
        self._seed_installed_variant("ide", "custom")  # custom -> up to date

        hub_rel = json.dumps({"version": "2.36.0", "execution_id": "10"}).encode()
        ide_rel = json.dumps({"version": "2.9.0"}).encode()
        barrier = threading.Barrier(2, timeout=5)
        seen_urls: list[str] = []
        seen_lock = threading.Lock()

        def parallel_urlopen(req: object, timeout: int = 30, context: object = None) -> FakeResponse:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            with seen_lock:
                seen_urls.append(url)
            if url == cli.HUB_RELEASES_URL:
                barrier.wait()
                return FakeResponse(hub_rel)
            if url == cli.IDE_RELEASES_URL:
                barrier.wait()
                return FakeResponse(ide_rel)
            raise AssertionError(f"Unexpected URL requested: {url}")

        json_out = io.StringIO()
        rc = cli.main(
            ["check", "--json"],
            paths=self.paths,
            machine="x86_64",
            urlopen=parallel_urlopen,
            env={},
            is_tty=False,
            out=json_out,
            err=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen_urls), 2)
        self.assertEqual(set(seen_urls), {cli.HUB_RELEASES_URL, cli.IDE_RELEASES_URL})
        payload = json.loads(json_out.getvalue())
        self.assertEqual([item["variant"] for item in payload], ["app", "ide"])
        self.assertFalse(payload[0]["update_available"])
        self.assertFalse(payload[1]["update_available"])

        # Deterministic error propagation: even if ide fails first, app's error is reported first
        ide_failed = threading.Event()

        def dual_failing_urlopen(req: object, timeout: int = 30, context: object = None) -> FakeResponse:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url == cli.IDE_RELEASES_URL:
                ide_failed.set()
                raise urllib.error.URLError("ide failure")
            if url == cli.HUB_RELEASES_URL:
                ide_failed.wait(timeout=5)
                raise urllib.error.URLError("app failure")
            raise AssertionError(f"Unexpected URL requested: {url}")

        err_out = io.StringIO()
        rc_err = cli.main(
            ["check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=dual_failing_urlopen,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=err_out,
        )
        self.assertEqual(rc_err, 1)
        self.assertIn("app failure", err_out.getvalue())

    def test_main_update_explicit_mode_uninstalled_and_under_lock_reread(self) -> None:
        urlopen_never, seen = make_router({})

        for mode_arg, canonical in (("ide", "ide"), ("agent", "app")):
            with self.subTest(mode=mode_arg):
                err = io.StringIO()
                rc = cli.main(
                    ["update", "--mode", mode_arg],
                    paths=self.paths,
                    machine="x86_64",
                    urlopen=urlopen_never,
                    disk_usage=self.ok_disk,
                    env={},
                    is_tty=False,
                    out=io.StringIO(),
                    err=err,
                )
                self.assertEqual(rc, 1)
                self.assertIn(f"install --mode {canonical}", err.getvalue())
                self.assertEqual(seen, [])
                self.assertFalse(self.paths.lock_path.exists())

        # Dry-run on uninstalled explicit variant fails cleanly without creating lock
        err_dry = io.StringIO()
        rc_dry = cli.main(
            ["update", "--mode", "ide", "--dry-run"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_never,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=err_dry,
        )
        self.assertEqual(rc_dry, 1)
        self.assertIn("install --mode ide", err_dry.getvalue())
        self.assertFalse(self.paths.lock_path.exists())

        # update --mode all re-reads installed variants inside FileLock
        self._seed_installed_variant("app", "2.35.0")
        real_enter = cli.FileLock.__enter__

        def uninstall_before_lock_returns(lock_self: object) -> object:
            res = real_enter(lock_self)
            cli._remove_path(self.paths.variant_root("app"))
            return res

        out_reread = io.StringIO()
        with mock.patch.object(cli.FileLock, "__enter__", uninstall_before_lock_returns):
            rc_reread = cli.main(
                ["update", "--mode", "all"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen_never,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                out=out_reread,
                err=io.StringIO(),
            )
        self.assertEqual(rc_reread, 0)
        self.assertIn("No Antigravity variants are currently installed.", out_reread.getvalue())
        self.assertEqual(seen, [])

    def test_top_level_help_lists_public_subcommands_and_hides_internal_plumbing(self) -> None:
        help_text = render_cli_help(["--help"])
        for cmd in ("install", "update", "check", "status", "self-update", "uninstall", "timer", "config"):
            self.assertIn(cmd, help_text)
        for hidden in ("background-check", "notify-wait", "launch-update"):
            self.assertNotIn(hidden, help_text)
        self.assertNotIn("(Hub)", help_text)

    def test_hidden_subcommands_remain_callable(self) -> None:
        parser = cli.build_parser()

        bg_args = parser.parse_args(["background-check"])
        self.assertEqual(bg_args.command, "background-check")

        notify_args = parser.parse_args(
            [
                "notify-wait",
                "--mode",
                "app",
                "--summary",
                "Update available",
                "--body",
                "2.36.0",
                "--icon",
                "/tmp/icon.png",
                "--timeout",
                "30",
            ]
        )
        self.assertEqual(notify_args.command, "notify-wait")
        self.assertEqual(notify_args.mode, "app")
        self.assertEqual(notify_args.timeout, 30)

        launch_args = parser.parse_args(["launch-update", "--mode", "ide"])
        self.assertEqual(launch_args.command, "launch-update")
        self.assertEqual(launch_args.mode, "ide")

    def test_public_subcommand_help_documents_flags_and_consistent_naming(self) -> None:
        legacy_label = " ".join(("Antigravity", "2.0"))
        self.assertEqual(cli.VARIANTS["app"].pretty_name, "Antigravity")
        app_desktop = cli.render_desktop_entry(
            cli.VARIANTS["app"], self.paths.bin_link("app"), self.paths.cli_bin_path
        )
        self.assertIn("Name=Antigravity\n", app_desktop)
        self.assertIn("GenericName=Agentic AI Workspace\n", app_desktop)
        self.assertIn("Comment=Agentic desktop application for AI-assisted development\n", app_desktop)
        self.assertIn("Categories=Development;IDE;\n", app_desktop)
        self.assertIn("Keywords=antigravity;ai;agent;workspace;development;\n", app_desktop)
        self.assertNotIn("GenericName=Text Editor\n", app_desktop)

        ide_desktop = cli.render_desktop_entry(
            cli.VARIANTS["ide"], self.paths.bin_link("ide"), self.paths.cli_bin_path
        )
        self.assertIn("Name=Antigravity IDE\n", ide_desktop)
        self.assertIn("GenericName=AI Code Editor\n", ide_desktop)
        self.assertIn("Comment=Agentic code editor and integrated development environment\n", ide_desktop)
        self.assertIn("Categories=Development;IDE;\n", ide_desktop)
        self.assertIn("Keywords=antigravity;ide;editor;vscode;ai;development;\n", ide_desktop)
        self.assertNotIn("GenericName=Text Editor\n", ide_desktop)
        top_help = render_cli_help(["--help"])
        self.assertNotIn(legacy_label, top_help)
        expected_flags = {
            "install": ["--mode", "--user", "--url", "--dry-run", "--yes", "--force", "--defer-if-running", "--no-timer"],
            "update": ["--mode", "--dry-run", "--yes", "--force", "--defer-if-running"],
            "check": ["--mode", "--json"],
            "status": [],
            "self-update": ["--dry-run", "--force"],
            "uninstall": ["--app", "--agent", "--ide", "--both", "--user", "--self", "--purge", "--dry-run", "--yes"],
            "timer": ["{enable,disable,status}"],
            "config": ["--auto-update", "--show"],
        }
        for cmd, flags in expected_flags.items():
            with self.subTest(command=cmd):
                sub_help = render_cli_help([cmd, "--help"])
                self.assertNotIn("(Hub)", sub_help)
                self.assertNotIn(legacy_label, sub_help)
                for flag in flags:
                    self.assertIn(flag, sub_help)
                entries = _parse_rendered_help_entries(sub_help)
                self.assertTrue(entries, f"{cmd} --help rendered no argument entries")
                for head, desc in entries:
                    self.assertTrue(desc, f"{cmd} flag/arg {head!r} missing help text")

    def test_prompt_install_mode_copy_and_choices(self) -> None:
        out_app = io.StringIO()
        self.assertEqual(cli._prompt_install_mode(lambda _p: "1", out_app), "app")
        prompt_text = out_app.getvalue()
        self.assertIn("1) Antigravity\n", prompt_text)
        self.assertIn("2) Antigravity IDE\n", prompt_text)
        self.assertNotIn("(Hub", prompt_text)
        self.assertNotIn(" ".join(("Antigravity", "2.0")), prompt_text)

        out_ide = io.StringIO()
        self.assertEqual(cli._prompt_install_mode(lambda _p: "2", out_ide), "ide")

    def test_paths_from_env_explicit_defaults_and_relative_xdg_ignored(self) -> None:
        # 1. Explicit absolute XDG vars
        p_explicit = cli.Paths.from_env(
            {
                "HOME": "/custom/home",
                "XDG_DATA_HOME": "/custom/data",
                "XDG_STATE_HOME": "/custom/state",
                "XDG_CONFIG_HOME": "/custom/config",
            }
        )
        self.assertEqual(p_explicit.home, Path("/custom/home"))
        self.assertEqual(p_explicit.xdg_data_home, Path("/custom/data"))
        self.assertEqual(p_explicit.xdg_state_home, Path("/custom/state"))
        self.assertEqual(p_explicit.xdg_config_home, Path("/custom/config"))

        # 2. Only HOME set -> standard XDG defaults
        p_defaults = cli.Paths.from_env({"HOME": "/only/home"})
        self.assertEqual(p_defaults.xdg_data_home, Path("/only/home/.local/share"))
        self.assertEqual(p_defaults.xdg_state_home, Path("/only/home/.local/state"))
        self.assertEqual(p_defaults.xdg_config_home, Path("/only/home/.config"))

        # 3. Empty or relative XDG vars ignored per XDG Base Directory Spec
        for xdg_env in (
            {"HOME": "/only/home", "XDG_DATA_HOME": "", "XDG_STATE_HOME": "", "XDG_CONFIG_HOME": ""},
            {
                "HOME": "/only/home",
                "XDG_DATA_HOME": "relative/share",
                "XDG_STATE_HOME": "./state",
                "XDG_CONFIG_HOME": "../config",
            },
        ):
            with self.subTest(xdg_env=xdg_env):
                p = cli.Paths.from_env(xdg_env)
                self.assertEqual(p.xdg_data_home, Path("/only/home/.local/share"))
                self.assertEqual(p.xdg_state_home, Path("/only/home/.local/state"))
                self.assertEqual(p.xdg_config_home, Path("/only/home/.config"))

        # 4. Empty HOME falls back to Path.home()
        p_fallback_home = cli.Paths.from_env({})
        self.assertEqual(p_fallback_home.home, Path.home())

    def test_main_interactive_install_and_update_explicit_modes(self) -> None:
        app_r, _ = hub_routes("2.36.0", "1")
        ide_r, _ = ide_routes("2.9.0", exec_id=None)
        urlopen, _ = make_router({**app_r, **ide_r})

        # 1. Interactive install choice "1" -> app, choice "2" -> ide, invalid -> exit 1
        for choice, expected_key, expected_ver in (("1", "app", "2.36.0"), ("2", "ide", "2.9.0")):
            with self.subTest(choice=choice):
                rc = cli.main(
                    ["install", "--no-timer"],
                    paths=self.paths,
                    machine="x86_64",
                    urlopen=urlopen,
                    disk_usage=self.ok_disk,
                    env={},
                    is_tty=True,
                    input_fn=lambda _p, _c=choice: _c,
                    out=io.StringIO(),
                    err=io.StringIO(),
                )
                self.assertEqual(rc, 0)
                self.assertEqual(cli.get_installed_version(expected_key, self.paths)[0], expected_ver)

        err_bad = io.StringIO()
        rc_bad = cli.main(
            ["install"],
            paths=self.paths,
            env={},
            is_tty=True,
            input_fn=lambda _p: "9",
            out=io.StringIO(),
            err=err_bad,
        )
        self.assertEqual(rc_bad, 1)
        self.assertIn("Invalid selection", err_bad.getvalue())

        # 2. update --mode app|ide|agent updates ONLY the targeted installed variant
        seed_installed_variant(self.paths, "app", "2.35.0", with_binary=True)
        seed_installed_variant(self.paths, "ide", "2.8.0", with_binary=True)
        for mode_arg, updated_key, expected_ver, untouched_key, untouched_ver in (
            ("app", "app", "2.36.0", "ide", "2.8.0"),
            ("ide", "ide", "2.9.0", "app", "2.36.0"),
        ):
            with self.subTest(update_mode=mode_arg):
                rc_u = cli.main(
                    ["update", "--mode", mode_arg],
                    paths=self.paths,
                    machine="x86_64",
                    urlopen=urlopen,
                    disk_usage=self.ok_disk,
                    env={},
                    is_tty=False,
                    out=io.StringIO(),
                    err=io.StringIO(),
                )
                self.assertEqual(rc_u, 0)
                self.assertEqual(cli.get_installed_version(updated_key, self.paths)[0], expected_ver)
                self.assertEqual(cli.get_installed_version(untouched_key, self.paths)[0], untouched_ver)

        seed_installed_variant(self.paths, "app", "2.35.0", with_binary=True)
        rc_agent = cli.main(
            ["update", "--mode", "agent"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertEqual(rc_agent, 0)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")


class TestFreshParserConstruction(BaseUpdaterTestCase):
    use_cached_parser = False

    def test_fresh_build_parser_bypasses_cache_and_parses_all_commands(self) -> None:
        fresh = cli.build_parser()
        self.assertIsNot(fresh, get_cached_parser())
        self.assertIsNot(fresh, cli.build_parser())

        ver_buf = io.StringIO()
        with contextlib.redirect_stdout(ver_buf), self.assertRaises(SystemExit) as ver_exit:
            fresh.parse_args(["--version"])
        self.assertEqual(ver_exit.exception.code, 0)
        self.assertIn(f"antigravity-update {cli.VERSION}", ver_buf.getvalue())

        top_help = render_cli_help(["--help"], parser=fresh)
        for cmd in ("install", "update", "check", "status", "self-update", "uninstall", "timer", "config"):
            self.assertIn(cmd, top_help)
        for hidden in ("background-check", "notify-wait", "launch-update"):
            self.assertNotIn(hidden, top_help)

        samples = (
            (["install", "--mode", "agent", "--user", "--dry-run", "-y", "--force", "--defer-if-running", "--no-timer"], "install"),
            (["update", "--mode", "all", "--dry-run", "--yes", "--force", "--defer-if-running"], "update"),
            (["check", "--mode", "ide", "--json"], "check"),
            (["status"], "status"),
            (["self-update", "--dry-run", "--force"], "self-update"),
            (["uninstall", "--agent", "--user", "--purge", "--dry-run", "-y"], "uninstall"),
            (["timer", "status"], "timer"),
            (["config", "--auto-update", "off", "--show"], "config"),
            (["background-check"], "background-check"),
            (["notify-wait", "--mode", "all", "--summary", "S", "--body", "B", "--icon", "I"], "notify-wait"),
            (["launch-update", "--mode", "app"], "launch-update"),
        )
        for argv, expected_cmd in samples:
            with self.subTest(argv=argv):
                ns = fresh.parse_args(argv)
                self.assertEqual(ns.command, expected_cmd)


if __name__ == "__main__":
    unittest.main()
