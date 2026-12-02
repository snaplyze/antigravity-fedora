"""Unit tests for the core antigravity-update CLI."""

from __future__ import annotations

import dataclasses
import email.message
import fcntl
import hashlib
import http.client
import io
import json
import os
import signal
import ssl
import stat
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
        make_router,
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
        make_router,
    )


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
        ver_dir = self.paths.versions_dir("app") / "2.36.0"
        ver_dir.mkdir(parents=True)
        (ver_dir / "version.txt").write_text("2.36.0\n", encoding="utf-8")
        cli.atomic_symlink(Path("versions") / "2.36.0", self.paths.current_link("app"))

        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "99"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-99/linux-x64/Antigravity.tar.gz"
        urlopen, seen = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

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

        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
        self.assertGreater(cli.version_key("2.10.0"), cli.version_key("2.9.0"))
        with self.assertRaises(cli.UpdaterError):
            cli.version_key("vv2.9.0")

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

    def test_is_update_available_prevents_downgrade_custom_overwrite_and_skips_lazy_ide_api(
        self,
    ) -> None:
        self.assertTrue(cli.is_update_available(None, "2.9.0"))
        self.assertTrue(cli.is_update_available("2.8.0", "2.9.0"))
        self.assertTrue(cli.is_update_available("2.9.0", "2.10.0"))
        self.assertFalse(cli.is_update_available("2.9.0", "2.9.0"))
        self.assertFalse(cli.is_update_available("2.10.0", "2.9.0"))
        self.assertFalse(cli.is_update_available("custom", "2.9.0"))
        self.assertFalse(cli.is_update_available("dev-snapshot", "2.9.0"))

        # Seed IDE at 2.10.0 while upstream reports 2.9.0 -> no silent downgrade and no IDE API call
        ver_dir = self.paths.versions_dir("ide") / "2.10.0"
        ver_dir.mkdir(parents=True)
        (ver_dir / "version.txt").write_text("2.10.0\n", encoding="utf-8")
        cli.atomic_symlink(Path("versions") / "2.10.0", self.paths.current_link("ide"))

        tarball = build_ide_tarball()
        sha = hashlib.sha256(tarball).hexdigest()
        dl_url = "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity%20IDE.tar.gz"
        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        ide_rel = json.dumps({"version": "2.9.0"}).encode()
        ide_api = json.dumps({"sha256hash": sha, "url": dl_url}).encode()
        urlopen, seen = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                api_url: (ide_api, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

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
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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

        # Up-to-date IDE (2.9.0 == 2.9.0) skips IDE_UPDATE_API_TMPL
        seen.clear()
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
        (self.paths.versions_dir("ide") / "2.9.0" / "version.txt").write_text("custom\n", encoding="utf-8")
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

        # Deferred running-process IDE update skips IDE_UPDATE_API_TMPL
        (self.paths.versions_dir("ide") / "2.9.0" / "version.txt").write_text("2.8.0\n", encoding="utf-8")
        pdir = self.proc_root / "7171"
        pdir.mkdir(parents=True, exist_ok=True)
        os.symlink(str(self.paths.versions_dir("ide") / "2.9.0" / "antigravity"), pdir / "exe")
        seen.clear()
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
        (self.paths.versions_dir("ide") / "2.9.0" / "version.txt").write_text("2.8.0\n", encoding="utf-8")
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

    def test_extract_tarball_missing_tar_raises_updater_error(self) -> None:
        archive = self.root / "dummy.tar.gz"
        archive.write_bytes(b"")
        with mock.patch.object(cli.subprocess, "run", side_effect=FileNotFoundError("tar")):
            with self.assertRaises(cli.UpdaterError) as ctx:
                cli.extract_tarball(archive, self.root / "extract")
        self.assertIn("tar", str(ctx.exception))

    def test_ide_sha256_valid_and_mismatch_preserves_current(self) -> None:
        # Pre-existing v1 install
        v1 = self.paths.versions_dir("ide") / "2.8.0"
        v1.mkdir(parents=True)
        (v1 / "version.txt").write_text("2.8.0\n", encoding="utf-8")
        cli.atomic_symlink(Path("versions") / "2.8.0", self.paths.current_link("ide"))

        tarball = build_ide_tarball()
        good_sha = hashlib.sha256(tarball).hexdigest()
        bad_sha = "0" * 64
        dl_url = "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity%20IDE.tar.gz"
        ide_rel = json.dumps({"version": "2.9.0", "execution_id": "2"}).encode()
        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")

        # Mismatch must fail and preserve current -> 2.8.0
        bad_update = json.dumps({"sha256hash": bad_sha, "url": dl_url}).encode()
        urlopen_bad, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                api_url: (bad_update, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )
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
        good_update = json.dumps({"sha256hash": good_sha, "url": dl_url}).encode()
        urlopen_good, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                api_url: (good_update, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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

        rel_json = json.dumps({"version": "2.36.0", "execution_id": "1"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-1/linux-x64/Antigravity.tar.gz"
        urlopen, seen = make_router({cli.HUB_RELEASES_URL: (rel_json, None)})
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
        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "5"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-5/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )
        observed_dirs: list[Path] = []
        orig_extract = cli.extract_tarball

        def spy_extract(archive_path: Path, extract_dir: Path) -> Path:
            observed_dirs.append(archive_path.parent)
            return orig_extract(archive_path, extract_dir)

        with mock.patch.object(cli, "extract_tarball", side_effect=spy_extract), mock.patch.object(
            cli, "_refresh_desktop_caches"
        ):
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

        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "11"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-11/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        saw_clean_before_disk_check = False

        def spy_disk_usage(path: Path) -> DiskUsage:
            nonlocal saw_clean_before_disk_check
            saw_clean_before_disk_check = not stale_dir.exists() and not stale_file.exists()
            return self.ok_disk(path)

        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
        ide_rel = json.dumps({"version": "2.9.0", "execution_id": "1"}).encode()
        ide_api = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        ide_update = json.dumps(
            {
                "sha256hash": "a" * 64,
                "url": "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity%20IDE.tar.gz",
            }
        ).encode()
        urlopen_ide, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                ide_api: (ide_update, None),
            }
        )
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

        with mock.patch.object(urllib.request.HTTPSHandler, "https_open", fake_https_open):
            with self.assertRaises(cli.UpdaterError) as ctx:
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

    def test_bounded_http_reads_and_download_overflow_abort_immediately(self) -> None:
        class CountingStreamResponse:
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

            def __enter__(self) -> CountingStreamResponse:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        # 1. http_get_json rejects oversized body via Content-Length and via chunked stream
        oversized_cl_resp = CountingStreamResponse(
            [b"{}"], headers={"Content-Length": str(cli.MAX_JSON_BYTES + 1)}
        )
        with self.assertRaises(cli.UpdaterError) as ctx_cl:
            cli.http_get_json(
                "https://example.com/releases",
                urlopen=lambda *_a, **_kw: oversized_cl_resp,
            )
        self.assertIn("maximum allowed size", str(ctx_cl.exception))
        self.assertEqual(oversized_cl_resp.reads, 0)

        stream_resp = CountingStreamResponse([b"x" * 64, b"y" * 64, b"z" * 64, b"w" * 64])
        with self.assertRaises(cli.UpdaterError) as ctx_stream:
            cli.http_get_json(
                "https://example.com/releases",
                urlopen=lambda *_a, **_kw: stream_resp,
                max_bytes=100,
            )
        self.assertIn("maximum allowed size", str(ctx_stream.exception))
        self.assertEqual(stream_resp.reads, 2)  # aborted immediately on chunk 2 without draining chunks 3-4

        # 2. self_update rejects SHA256SUMS exceeding MAX_SUMS_BYTES and script exceeding MAX_SELF_UPDATE_BYTES
        target = self.root / "antigravity-update"
        target.write_text("#!/usr/bin/env python3\nVERSION = '0.1.0'\n", encoding="utf-8")
        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v0.2.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v0.2.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v0.2.0",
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

        big_script_resp = CountingStreamResponse([b"a" * (64 * 1024)] * 50)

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

        # 3. download_and_verify rejects declared Content-Length > max_bytes before writing
        dest = self.root / "download.bin"
        too_big_cl = CountingStreamResponse([b"abc"], headers={"Content-Length": "500"})
        with self.assertRaises(cli.UpdaterError):
            cli.download_and_verify(
                "https://example.com/pkg.tar.gz",
                dest,
                max_bytes=100,
                urlopen=lambda *_a, **_kw: too_big_cl,
            )
        self.assertEqual(too_big_cl.reads, 0)
        self.assertFalse(dest.exists())

        # 4. download_and_verify aborts IMMEDIATELY when stream exceeds declared Content-Length
        overflow_resp = CountingStreamResponse(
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

        # 5. download_and_verify without Content-Length aborts immediately over max_bytes
        unbounded_resp = CountingStreamResponse([b"a" * 60, b"b" * 60, b"c" * 60, b"d" * 60])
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
            with self.subTest(open_exc=type(exc).__name__):
                with self.assertRaises(cli.UpdaterError):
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
        with mock.patch.object(cli, "atomic_write_bytes", side_effect=PermissionError("ro")):
            with self.assertRaises(cli.UpdaterError):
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

    def test_download_and_verify_skips_unused_sha256_and_unlinks_archive_early(self) -> None:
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

        # 4. Full app install skips SHA-256 hashing AND unlinks package.tar.gz before extract_icon
        hub_tar = build_hub_tarball()
        hub_rel = json.dumps({"version": "2.36.0", "execution_id": "22"}).encode()
        hub_dl = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-22/linux-x64/Antigravity.tar.gz"
        urlopen_hub, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (hub_rel, None),
                hub_dl: (hub_tar, {"Content-Length": str(len(hub_tar))}),
            }
        )
        archive_existed_at_icon: list[bool] = []
        real_extract_icon = cli.extract_icon

        def spy_extract_icon(variant_key: str, bundle_dir: Path) -> bytes:
            # staging_run / "extract" / "<top_dir>" -> archive was staging_run / "package.tar.gz"
            archive_file = bundle_dir.parent.parent / "package.tar.gz"
            archive_existed_at_icon.append(archive_file.exists())
            return real_extract_icon(variant_key, bundle_dir)

        with mock.patch.object(
            cli.hashlib, "sha256", side_effect=AssertionError("app install must not hash archive")
        ), mock.patch.object(cli, "extract_icon", side_effect=spy_extract_icon), mock.patch.object(
            cli, "_refresh_desktop_caches"
        ):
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

        # 5. Full ide install STILL verifies SHA-256 AND unlinks package.tar.gz before extract_icon
        ide_tar = build_ide_tarball()
        ide_sha = hashlib.sha256(ide_tar).hexdigest()
        ide_rel = json.dumps({"version": "2.9.0"}).encode()
        ide_dl = "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity%20IDE.tar.gz"
        ide_api = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        urlopen_ide, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                ide_api: (json.dumps({"sha256hash": ide_sha, "url": ide_dl}).encode(), None),
                ide_dl: (ide_tar, {"Content-Length": str(len(ide_tar))}),
            }
        )
        archive_existed_at_icon.clear()
        with mock.patch.object(cli, "extract_icon", side_effect=spy_extract_icon), mock.patch.object(
            cli, "_refresh_desktop_caches"
        ):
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
        tar1 = build_hub_tarball()
        rel1 = json.dumps({"version": "2.35.0", "execution_id": "1"}).encode()
        url1 = f"{cli.HUB_DOWNLOAD_BASE}/2.35.0-1/linux-x64/Antigravity.tar.gz"
        urlopen1, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel1, None),
                url1: (tar1, {"Content-Length": str(len(tar1))}),
            }
        )
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
        rel_bad = json.dumps({"version": "2.36.0", "execution_id": "2"}).encode()
        url_bad = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-2/linux-x64/Antigravity.tar.gz"
        urlopen_bad, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_bad, None),
                url_bad: (b"corrupt", {"Content-Length": "7"}),
            }
        )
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

        # Successful upgrade swaps to v2 and prunes v1
        tar2 = build_hub_tarball()
        urlopen2, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_bad, None),
                url_bad: (tar2, {"Content-Length": str(len(tar2))}),
            }
        )
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
        self.assertFalse(v1_dir.exists())

    def test_file_lock_blocks_concurrent_holder_and_succeeds_after_release(self) -> None:
        with cli.FileLock(self.paths.lock_path):
            with self.assertRaises(cli.LockError):
                with cli.FileLock(self.paths.lock_path):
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
            with mock.patch.object(cli.fcntl, "flock", side_effect=racing_flock):
                with self.assertRaises(cli.LockError):
                    with cli.FileLock(lock_path):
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

        with mock.patch.object(cli.os, "stat", side_effect=vanishing_stat):
            with self.assertRaises(cli.LockError):
                with cli.FileLock(lock_path):
                    pass

        # remove_on_exit unlinks lock_path and rmdirs parent strictly before LOCK_UN/close.
        unlock_saw_removed: list[bool] = []

        def spy_flock(fd: int, op: int) -> None:
            if op & fcntl.LOCK_UN:
                unlock_saw_removed.append(not lock_path.exists() and not lock_path.parent.exists())
            real_flock(fd, op)

        with mock.patch.object(cli.fcntl, "flock", side_effect=spy_flock):
            with cli.FileLock(lock_path, remove_on_exit=True):
                self.assertTrue(lock_path.exists())
        self.assertEqual(unlock_saw_removed, [True])
        self.assertFalse(lock_path.exists())
        self.assertFalse(lock_path.parent.exists())

    def test_file_lock_oserror_on_open_or_mkdir_raises_updater_error(self) -> None:
        # lock_path pointing to an existing directory triggers IsADirectoryError -> UpdaterError
        self.paths.lock_path.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(cli.UpdaterError) as ctx:
            with cli.FileLock(self.paths.lock_path):
                pass
        self.assertNotIsInstance(ctx.exception, cli.LockError)
        self.paths.lock_path.rmdir()

        with mock.patch.object(Path, "mkdir", side_effect=PermissionError("denied")):
            with self.assertRaises(cli.UpdaterError) as ctx_mkdir:
                with cli.FileLock(self.paths.lock_path):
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

        with mock.patch.object(cli.os, "open", side_effect=open_after_rmdir):
            with cli.FileLock(lock_path):
                self.assertTrue(lock_path.exists())
        self.assertEqual(attempts, 1)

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
        with mock.patch.object(cli.os, "fsync", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                cli.atomic_write_bytes(target_file, b"updated", mode=0o600)
        self.assertEqual(target_file.read_bytes(), b"original")
        self.assertEqual([p for p in target_file.parent.iterdir() if p.name.endswith(".tmp")], [])

        # 2. atomic_symlink cleans .tmp and preserves original on KeyboardInterrupt
        link_path = self.root / "ki" / "current"
        cli.atomic_symlink("old-target", link_path)
        with mock.patch.object(cli.os, "replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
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

    def test_force_reinstall_and_upgrade_atomic_symlink_failure_rolls_back(self) -> None:
        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "1"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-1/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        with mock.patch.object(cli, "_refresh_desktop_caches"):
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

                with mock.patch.object(cli, "atomic_symlink", side_effect=fail_symlink):
                    with self.assertRaises(OSError):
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
                    str(self.paths.current_link("app") / "antigravity"),
                )
                self.assertEqual(
                    [p.name for p in self.paths.versions_dir("app").iterdir() if ".bak-" in p.name],
                    [],
                )
                self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

        # Upgrade 2.36.0 -> 2.37.0 failing on bin_link restores current_link to 2.36.0
        rel_37 = json.dumps({"version": "2.37.0", "execution_id": "2"}).encode()
        url_37 = f"{cli.HUB_DOWNLOAD_BASE}/2.37.0-2/linux-x64/Antigravity.tar.gz"
        urlopen_37, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_37, None),
                url_37: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        def fail_bin_symlink(target: Path | str, link_path: Path) -> None:
            if link_path == self.paths.bin_link("app"):
                raise OSError("bin symlink failed")
            real_atomic_symlink(target, link_path)

        with mock.patch.object(cli, "atomic_symlink", side_effect=fail_bin_symlink):
            with self.assertRaises(OSError):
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

        # Broken symlink at target_dir is detected via _path_exists and replaced cleanly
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

        # Active process referencing backup_dir preserves backup_dir after successful swap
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

    def test_icon_and_desktop_integration_failure_rolls_back_swap_and_icon(self) -> None:
        old_icon = FAKE_PNG + b"-old"
        new_icon = FAKE_PNG + b"-new"
        tar_old = build_hub_tarball(icon_bytes=old_icon)
        tar_new = build_hub_tarball(icon_bytes=new_icon)

        rel1 = json.dumps({"version": "2.35.0", "execution_id": "1"}).encode()
        url1 = f"{cli.HUB_DOWNLOAD_BASE}/2.35.0-1/linux-x64/Antigravity.tar.gz"
        urlopen1, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel1, None),
                url1: (tar_old, {"Content-Length": str(len(tar_old))}),
            }
        )
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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

        rel2 = json.dumps({"version": "2.36.0", "execution_id": "2"}).encode()
        url2 = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-2/linux-x64/Antigravity.tar.gz"
        urlopen2, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel2, None),
                url2: (tar_new, {"Content-Length": str(len(tar_new))}),
            }
        )

        # 1. Icon write failure rolls back swap and preserves old icon
        real_atomic_write = cli.atomic_write_bytes

        def fail_icon_write(dest_path: Path, data: bytes, mode: int = 0o644) -> None:
            if dest_path == self.paths.icon_path("app"):
                raise OSError("icon write failed")
            real_atomic_write(dest_path, data, mode=mode)

        with mock.patch.object(cli, "atomic_write_bytes", side_effect=fail_icon_write):
            with self.assertRaises(OSError):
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
        with mock.patch.object(
            cli, "write_desktop_integration", side_effect=OSError("desktop write failed")
        ):
            with self.assertRaises(OSError):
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

        # 3. Fresh install failure in write_desktop_integration removes newly created icon and links
        ide_tar = build_ide_tarball(icon_bytes=new_icon)
        ide_sha = hashlib.sha256(ide_tar).hexdigest()
        ide_rel = json.dumps({"version": "2.9.0", "execution_id": "1"}).encode()
        ide_dl = "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity%20IDE.tar.gz"
        ide_api = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        ide_update = json.dumps({"sha256hash": ide_sha, "url": ide_dl}).encode()
        urlopen_ide, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                ide_api: (ide_update, None),
                ide_dl: (ide_tar, {"Content-Length": str(len(ide_tar))}),
            }
        )
        with mock.patch.object(
            cli, "write_desktop_integration", side_effect=OSError("desktop fail")
        ):
            with self.assertRaises(OSError):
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

        # 4. Mid-write_desktop_integration failure (e.g. KeyboardInterrupt in _refresh_desktop_caches)
        #    rolls back newly written .desktop AND preserved -legacy.desktop, plus icon and swap.
        self.paths.applications_dir.mkdir(parents=True, exist_ok=True)
        ide_desktop = self.paths.desktop_path("ide")
        ide_legacy = self.paths.applications_dir / "antigravity-ide-legacy.desktop"
        orig_legacy_content = "[Desktop Entry]\nExec=/usr/share/antigravity/ide\n"
        ide_desktop.write_text(orig_legacy_content, encoding="utf-8")

        with mock.patch.object(cli, "_refresh_desktop_caches", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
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

        # 5. _restore_symlink never deletes a regular file when prev_target is None
        regular_file = self.root / "keep-regular-file"
        regular_file.write_text("do not delete\n", encoding="utf-8")
        cli._restore_symlink(regular_file, None)
        self.assertTrue(regular_file.is_file())

    def test_version_txt_uses_atomic_write_and_fsync(self) -> None:
        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "3"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-3/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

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
        ), mock.patch.object(cli, "_refresh_desktop_caches"):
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
        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "4"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-4/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        orig_term = signal.getsignal(signal.SIGTERM)
        orig_hup = signal.getsignal(signal.SIGHUP)

        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sig=sig.name):
                def send_signal(_archive_path: Path, _extract_dir: Path, _sig=sig) -> Path:
                    os.kill(os.getpid(), _sig)
                    raise AssertionError(f"{_sig.name} handler should have raised SystemExit")

                with mock.patch.object(cli, "extract_tarball", side_effect=send_signal):
                    with self.assertRaises(SystemExit) as ctx:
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
        active_exe = self.paths.variant_root("app") / "versions" / "2.35.0" / "antigravity"
        self._add_fake_proc(101, str(active_exe))
        self._add_fake_proc(202, f"{active_exe} (deleted)")
        self._add_fake_proc(303, "/usr/bin/bash")
        (self.proc_root / "404").mkdir()  # vanished exe symlink
        (self.proc_root / "not-a-pid").mkdir()

        pids = cli.find_running_pids("app", self.paths)
        self.assertEqual(pids, [101, 202])

    def test_defer_non_interactive_and_interactive_decline_or_accept(self) -> None:
        active_exe = self.paths.variant_root("app") / "versions" / "2.35.0" / "antigravity"
        self._add_fake_proc(505, str(active_exe))

        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "1"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-1/linux-x64/Antigravity.tar.gz"
        urlopen, seen = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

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
        with mock.patch.object(cli, "_refresh_desktop_caches"), mock.patch.object(
            os, "kill"
        ) as mock_kill:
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

    def test_pre_swap_toctou_non_tty_without_defer_and_tty_new_pids(self) -> None:
        v1 = self.paths.versions_dir("app") / "2.35.0"
        v1.mkdir(parents=True)
        (v1 / "version.txt").write_text("2.35.0\n", encoding="utf-8")
        (v1 / "antigravity").write_text("#!/bin/sh\n", encoding="utf-8")
        cli.atomic_symlink(Path("versions") / "2.35.0", self.paths.current_link("app"))

        tarball = build_hub_tarball()
        rel_36 = json.dumps({"version": "2.36.0", "execution_id": "1"}).encode()
        url_36 = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-1/linux-x64/Antigravity.tar.gz"
        urlopen_36, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_36, None),
                url_36: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )
        real_extract_icon = cli.extract_icon

        # 1. Non-TTY WITHOUT --defer-if-running defers if PID starts during download
        def spawn_pid_7777(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            self._add_fake_proc(7777, str(v1 / "antigravity"))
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
        (self.proc_root / "7777" / "exe").unlink()
        (self.proc_root / "7777").rmdir()

        # 2. Interactive TTY with new PID appearing mid-download prompts and respects "n"
        prompts: list[str] = []

        def spawn_pid_8888(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            self._add_fake_proc(8888, str(v1 / "antigravity"))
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

        # 3. Interactive TTY does NOT re-prompt for already-confirmed initial PID (8888)
        prompts_once: list[str] = []
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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

        # 4. Interactive TTY with confirmed initial PID (8888) DOES prompt for new PID (9999)
        rel_37 = json.dumps({"version": "2.37.0", "execution_id": "2"}).encode()
        url_37 = f"{cli.HUB_DOWNLOAD_BASE}/2.37.0-2/linux-x64/Antigravity.tar.gz"
        urlopen_37, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_37, None),
                url_37: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )
        answers = iter(["y", "n"])
        prompt_count = 0

        def two_step_input(_p: str) -> str:
            nonlocal prompt_count
            prompt_count += 1
            return next(answers)

        def spawn_pid_9999(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            self._add_fake_proc(
                9999, str(self.paths.versions_dir("app") / "2.36.0" / "antigravity")
            )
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

        v_running = self.paths.versions_dir("app") / "2.35.0"
        v_running.mkdir(parents=True)
        (v_running / "version.txt").write_text("2.35.0\n", encoding="utf-8")
        (v_running / "antigravity").write_text("#!/bin/sh\n", encoding="utf-8")
        cli.atomic_symlink(Path("versions") / "2.35.0", self.paths.current_link("app"))
        self._add_fake_proc(505, str(v_running / "antigravity"))

        tarball = build_hub_tarball()
        rel_36 = json.dumps({"version": "2.36.0", "execution_id": "5"}).encode()
        url_36 = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-5/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_36, None),
                url_36: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        out = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
        app_exe = self.paths.variant_root("app") / "versions" / "2.36.0" / "antigravity"
        ide_exe = self.paths.variant_root("ide") / "versions" / "2.9.0" / "antigravity-ide"
        self._add_fake_proc(301, str(app_exe))
        self._add_fake_proc(102, f"{app_exe} (deleted)")
        self._add_fake_proc(205, str(ide_exe))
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


class TestDesktopIntegration(BaseUpdaterTestCase):
    def test_desktop_entry_content_and_v1_coexistence(self) -> None:
        # User legacy v1.x desktop
        self.paths.applications_dir.mkdir(parents=True)
        user_legacy = self.paths.desktop_path("app")
        user_legacy.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/bin\n", encoding="utf-8")

        # System legacy v1.x desktop for IDE
        sys_ide = self.sys_apps / "antigravity-ide.desktop"
        sys_ide.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/ide\n", encoding="utf-8")

        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
            with self.subTest(bad=bad):
                with self.assertRaises(cli.UpdaterError):
                    cli._format_desktop_exec_arg(Path(bad))

    def test_refresh_desktop_caches_passes_double_dash(self) -> None:
        hicolor = self.paths.xdg_data_home / "icons" / "hicolor"
        hicolor.mkdir(parents=True)
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return mock.Mock(returncode=0)

        with mock.patch.object(cli.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), mock.patch.object(
            cli.subprocess, "run", side_effect=fake_run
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
        new_script = b"#!/usr/bin/env python3\nVERSION = '0.2.0'\nprint('ok')\n"
        new_sha = hashlib.sha256(new_script).hexdigest()

        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v0.2.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v0.2.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v0.2.0",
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
        sums_url = "https://github.com/test/repo/releases/download/v0.2.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v0.2.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v0.2.0",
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

        new_script = b"#!/usr/bin/env python3\nVERSION = '0.2.0'\nprint('ok')\n"
        new_sha = hashlib.sha256(new_script).hexdigest()

        api_url = "https://api.github.com/repos/test/repo/releases/latest"
        sums_url = "https://github.com/test/repo/releases/download/v0.2.0/SHA256SUMS"
        bin_url = "https://github.com/test/repo/releases/download/v0.2.0/antigravity-update"
        release_json = json.dumps(
            {
                "tag_name": "v0.2.0",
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
        ver_dir = self.paths.versions_dir(variant_key) / version
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / "version.txt").write_text(f"{version}\n", encoding="utf-8")
        cli.atomic_symlink(Path("versions") / version, self.paths.current_link(variant_key))
        return ver_dir

    def test_main_check_json_and_human_output(self) -> None:
        self._seed_installed_variant("app", "2.36.0")
        hub_rel = json.dumps({"version": "2.36.0", "execution_id": "10"}).encode()
        ide_rel = json.dumps({"version": "2.9.0", "execution_id": "20"}).encode()
        ide_api = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        ide_update = json.dumps(
            {
                "sha256hash": "a" * 64,
                "url": "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity IDE.tar.gz",
            }
        ).encode()
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (hub_rel, None),
                cli.IDE_RELEASES_URL: (ide_rel, None),
                ide_api: (ide_update, None),
            }
        )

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
        self.assertIn("Antigravity 2.0: installed=2.36.0, latest=2.36.0 (up to date)", text)
        self.assertIn("Antigravity IDE: installed=not installed, latest=2.9.0 (update available)", text)

    def test_main_status_reports_variants_pids_and_timer_state(self) -> None:
        ver_dir = self._seed_installed_variant("app", "2.36.0")
        pdir = self.proc_root / "4242"
        pdir.mkdir(parents=True)
        os.symlink(str(ver_dir / "antigravity"), pdir / "exe")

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
            f"Antigravity 2.0 (app): 2.36.0 at {self.paths.current_link('app')} (running PIDs: 4242)",
            text,
        )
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
        tarball = build_hub_tarball()
        hub_rel = json.dumps({"version": "2.36.0", "execution_id": "77"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-77/linux-x64/Antigravity.tar.gz"
        urlopen, seen = make_router(
            {
                cli.HUB_RELEASES_URL: (hub_rel, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
        help_text = cli.build_parser().format_help()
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
        parser = cli.build_parser()
        subparsers_action = next(
            action for action in parser._actions if isinstance(action, cli.argparse._SubParsersAction)
        )
        expected_flags = {
            "install": ["--mode", "--user", "--url", "--dry-run", "--yes", "--force", "--defer-if-running", "--no-timer"],
            "update": ["--mode", "--dry-run", "--yes", "--force", "--defer-if-running"],
            "check": ["--mode", "--json"],
            "status": [],
            "self-update": ["--dry-run", "--force"],
            "uninstall": ["--app", "--agent", "--ide", "--both", "--user", "--self", "--purge", "--dry-run", "--yes"],
            "timer": ["action"],
            "config": ["--auto-update", "--show"],
        }
        for cmd, flags in expected_flags.items():
            subparser = subparsers_action.choices[cmd]
            sub_help = subparser.format_help()
            self.assertNotIn("(Hub)", sub_help)
            for flag in flags:
                self.assertIn(flag, sub_help)
            for action in subparser._actions:
                if action.dest == "help":
                    continue
                self.assertTrue(action.help, f"{cmd} flag {action.option_strings or action.dest} missing help text")

    def test_prompt_install_mode_copy_and_choices(self) -> None:
        out_app = io.StringIO()
        self.assertEqual(cli._prompt_install_mode(lambda _p: "1", out_app), "app")
        prompt_text = out_app.getvalue()
        self.assertIn("1) Antigravity 2.0", prompt_text)
        self.assertIn("2) Antigravity IDE", prompt_text)
        self.assertNotIn("(Hub", prompt_text)

        out_ide = io.StringIO()
        self.assertEqual(cli._prompt_install_mode(lambda _p: "2", out_ide), "ide")


if __name__ == "__main__":
    unittest.main()
