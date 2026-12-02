"""Unit tests for the core antigravity-update CLI."""

from __future__ import annotations

import email.message
import fcntl
import hashlib
import io
import json
import os
import signal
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
