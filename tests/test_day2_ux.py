"""Unit tests for Day-2 timer, clickable notifications, and opt-in auto-update."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import stat
import subprocess
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

if __package__:
    from .support import (
        BaseUpdaterTestCase,
        FakeResponse,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        fake_completed,
        make_router,
    )
else:
    from support import (
        BaseUpdaterTestCase,
        FakeResponse,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        fake_completed,
        make_router,
    )


class BaseDay2TestCase(BaseUpdaterTestCase):
    def _seed_installed(self, key: str, version: str = "2.35.0") -> None:
        variant = cli.VARIANTS[key]
        ver_dir = self.paths.versions_dir(key) / version
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / "version.txt").write_text(f"{version}\n", encoding="utf-8")
        bin_file = ver_dir / variant.binary_name
        bin_file.write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(bin_file, 0o755)
        cli.atomic_symlink(Path("versions") / version, self.paths.current_link(key))
        cli.atomic_symlink(
            self.paths.current_link(key) / variant.binary_name,
            self.paths.bin_link(key),
        )

    def _seed_running_pid(self, key: str, pid: int = 4242) -> None:
        pid_dir = self.proc_root / str(pid)
        pid_dir.mkdir(parents=True, exist_ok=True)
        exe_target = self.paths.current_link(key) / cli.VARIANTS[key].binary_name
        os.symlink(str(exe_target), pid_dir / "exe")

    def _hub_routes(self, version: str = "2.36.0", exec_id: str = "100"):
        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": version, "execution_id": exec_id}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/{version}-{exec_id}/linux-x64/Antigravity.tar.gz"
        return {
            cli.HUB_RELEASES_URL: (rel_json, None),
            dl_url: (tarball, {"Content-Length": str(len(tarball))}),
        }, dl_url

    def _ide_routes(self, version: str = "2.9.0", exec_id: str = "200"):
        tarball = build_ide_tarball()
        sha = hashlib.sha256(tarball).hexdigest()
        rel_json = json.dumps({"version": version, "execution_id": exec_id}).encode()
        dl_url = f"https://storage.googleapis.com/antigravity-public/ide/{version}/linux-x64/Antigravity%20IDE.tar.gz"
        api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        api_json = json.dumps({"sha256hash": sha, "url": dl_url}).encode()
        return {
            cli.IDE_RELEASES_URL: (rel_json, None),
            api_url: (api_json, None),
            dl_url: (tarball, {"Content-Length": str(len(tarball))}),
        }, dl_url


class TestSystemdTimerLifecycle(BaseDay2TestCase):
    def test_unit_file_contents_and_constraints(self) -> None:
        service = cli.render_service_unit()
        self.assertIn("Type=oneshot", service)
        self.assertIn("ExecStart=%h/.local/bin/antigravity-update background-check", service)
        self.assertNotIn("network-online.target", service)

        timer = cli.render_timer_unit()
        self.assertIn("Persistent=true", timer)
        self.assertIn("WantedBy=timers.target", timer)
        self.assertIn("OnBootSec=10m", timer)
        self.assertIn("OnUnitActiveSec=6h", timer)

    def test_install_enables_timer_by_default_and_respects_no_timer_dry_run_and_config(self) -> None:
        routes, _ = self._hub_routes("2.36.0")
        urlopen, _ = make_router(routes)
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        # 1. --dry-run writes no units and invokes no systemctl
        out_dry = io.StringIO()
        rc_dry = cli.main(
            ["install", "--mode", "app", "--dry-run"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            run_cmd=fake_run,
            out=out_dry,
        )
        self.assertEqual(rc_dry, 0)
        self.assertIn("[dry-run] Would install and enable systemd user timer.", out_dry.getvalue())
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertEqual(recorded, [])

        # 2. --no-timer writes no units and invokes no systemctl
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_no_timer = cli.main(
                ["install", "--mode", "app", "--no-timer"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
            )
        self.assertEqual(rc_no_timer, 0)
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertEqual(recorded, [])

        # 3. config timer_enabled=False skips timer installation
        cli.save_config(self.paths, {"timer_enabled": False, "auto_update": False})
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_cfg = cli.main(
                ["install", "--mode", "app", "--force"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
            )
        self.assertEqual(rc_cfg, 0)
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertEqual(recorded, [])

        # 4. Default (timer_enabled=True) installs units and calls daemon-reload + enable --now
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": False})
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_default = cli.main(
                ["install", "--mode", "app", "--force"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
            )
        self.assertEqual(rc_default, 0)
        self.assertTrue(self.paths.service_unit_path.is_file())
        self.assertTrue(self.paths.timer_unit_path.is_file())
        self.assertEqual(
            recorded,
            [
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", "--now", "antigravity-update.timer"],
            ],
        )

    def test_systemctl_missing_or_failing_degrades_gracefully(self) -> None:
        def missing_run(_cmd, **_kwargs):
            raise FileNotFoundError("systemctl")

        out_missing = io.StringIO()
        ok = cli.install_timer(self.paths, run_cmd=missing_run, out=out_missing)
        self.assertFalse(ok)
        self.assertTrue(self.paths.service_unit_path.is_file())
        self.assertIn("Warning:", out_missing.getvalue())

        out_status = io.StringIO()
        rc_status = cli.timer_status(self.paths, run_cmd=missing_run, out=out_status)
        self.assertEqual(rc_status, 0)
        self.assertIn("unavailable", out_status.getvalue())

        def failing_run(cmd, **_kwargs):
            return fake_completed(cmd, 1, stderr="Failed to connect to bus")

        out_fail = io.StringIO()
        ok_fail = cli.install_timer(self.paths, run_cmd=failing_run, out=out_fail)
        self.assertFalse(ok_fail)
        self.assertIn("Failed to connect to bus", out_fail.getvalue())

    def test_zero_variant_uninstall_teardown_and_partial_preservation(self) -> None:
        self._seed_installed("app")
        self._seed_installed("ide")
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        cli.install_timer(self.paths, run_cmd=fake_run, out=io.StringIO())
        cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})
        recorded.clear()

        # Removing only app keeps timer and state.json because ide remains
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_partial = cli.main(
                ["uninstall", "--app", "--user"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc_partial, 0)
        self.assertTrue(self.paths.timer_unit_path.is_file())
        self.assertTrue(self.paths.notify_state_path.is_file())
        self.assertEqual(recorded, [])

        # Dry-run of removing the last variant prints planned teardown without mutating
        out_dry = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_dry = cli.main(
                ["uninstall", "--ide", "--user", "--dry-run"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=out_dry,
                env={},
            )
        self.assertEqual(rc_dry, 0)
        self.assertIn("[dry-run] Would disable and remove systemd user timer.", out_dry.getvalue())
        self.assertTrue(self.paths.timer_unit_path.is_file())
        self.assertEqual(recorded, [])

        # Removing the last variant disables/removes timer and cleans state.json
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_last = cli.main(
                ["uninstall", "--ide", "--user"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc_last, 0)
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.notify_state_path.exists())
        self.assertEqual(
            recorded,
            [
                ["systemctl", "--user", "disable", "--now", "antigravity-update.timer"],
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "stop", "antigravity-notify.service"],
            ],
        )

        # Subsequent uninstall when no timer files exist makes zero systemctl calls
        recorded.clear()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_empty = cli.main(
                ["uninstall", "--both", "--user"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc_empty, 0)
        self.assertEqual(recorded, [])

    def test_timer_subcommands_and_status_output(self) -> None:
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            if "show" in cmd:
                return fake_completed(
                    cmd,
                    0,
                    stdout="ActiveState=active\nLoadState=loaded\nUnitFileState=enabled\n",
                )
            return fake_completed(cmd, 0)

        rc_en = cli.main(
            ["timer", "enable"],
            paths=self.paths,
            run_cmd=fake_run,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_en, 0)
        self.assertTrue(cli.load_config(self.paths)["timer_enabled"])
        self.assertTrue(self.paths.timer_unit_path.is_file())

        recorded.clear()
        out_tstatus = io.StringIO()
        rc_ts = cli.main(
            ["timer", "status"],
            paths=self.paths,
            run_cmd=fake_run,
            out=out_tstatus,
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_ts, 0)
        self.assertEqual(len(recorded), 1)
        self.assertEqual(
            recorded[0],
            [
                "systemctl",
                "--user",
                "show",
                "--property=LoadState,UnitFileState,ActiveState",
                "antigravity-update.timer",
            ],
        )
        self.assertIn("Unit files: installed", out_tstatus.getvalue())
        self.assertIn("Enabled: enabled", out_tstatus.getvalue())
        self.assertIn("Active: active", out_tstatus.getvalue())

        out_status = io.StringIO()
        rc_s = cli.main(["status"], paths=self.paths, out=out_status, env={}, is_tty=False)
        self.assertEqual(rc_s, 0)
        self.assertIn("Auto-update: disabled", out_status.getvalue())
        self.assertIn("Background timer: installed", out_status.getvalue())

        rc_dis = cli.main(
            ["timer", "disable"],
            paths=self.paths,
            run_cmd=fake_run,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_dis, 0)
        self.assertFalse(cli.load_config(self.paths)["timer_enabled"])
        self.assertFalse(self.paths.timer_unit_path.exists())

    def test_timer_and_config_mutations_require_lock_while_read_only_skips_lock(self) -> None:
        def fake_run(cmd, **_kwargs):
            return fake_completed(cmd, 0, stdout="inactive\n")

        # Read-only commands never create update.lock or state_dir
        self.assertEqual(
            cli.main(
                ["timer", "status"],
                paths=self.paths,
                run_cmd=fake_run,
                out=io.StringIO(),
                err=io.StringIO(),
                env={},
                is_tty=False,
            ),
            0,
        )
        self.assertEqual(
            cli.main(
                ["config", "--show"],
                paths=self.paths,
                out=io.StringIO(),
                err=io.StringIO(),
                env={},
                is_tty=False,
            ),
            0,
        )
        self.assertEqual(
            cli.main(
                ["config"],
                paths=self.paths,
                out=io.StringIO(),
                err=io.StringIO(),
                env={},
                is_tty=False,
            ),
            0,
        )
        self.assertFalse(self.paths.lock_path.exists())
        self.assertFalse(self.paths.state_dir.exists())

        # Mutating commands fail with LockError while FileLock is held; read-only still succeeds
        with cli.FileLock(self.paths.lock_path):
            with self.assertRaises(cli.LockError):
                cli.cmd_timer("enable", self.paths, run_cmd=fake_run, out=io.StringIO())
            with self.assertRaises(cli.LockError):
                cli.cmd_timer("disable", self.paths, run_cmd=fake_run, out=io.StringIO())
            with self.assertRaises(cli.LockError):
                cli.cmd_config(self.paths, auto_update="on", out=io.StringIO())

            err_timer = io.StringIO()
            self.assertEqual(
                cli.main(
                    ["timer", "enable"],
                    paths=self.paths,
                    run_cmd=fake_run,
                    out=io.StringIO(),
                    err=err_timer,
                    env={},
                    is_tty=False,
                ),
                1,
            )
            self.assertIn("holds", err_timer.getvalue())

            err_cfg = io.StringIO()
            self.assertEqual(
                cli.main(
                    ["config", "--auto-update", "on"],
                    paths=self.paths,
                    out=io.StringIO(),
                    err=err_cfg,
                    env={},
                    is_tty=False,
                ),
                1,
            )
            self.assertIn("holds", err_cfg.getvalue())

            self.assertEqual(
                cli.main(
                    ["timer", "status"],
                    paths=self.paths,
                    run_cmd=fake_run,
                    out=io.StringIO(),
                    err=io.StringIO(),
                    env={},
                    is_tty=False,
                ),
                0,
            )
            self.assertEqual(
                cli.main(
                    ["config", "--show"],
                    paths=self.paths,
                    out=io.StringIO(),
                    err=io.StringIO(),
                    env={},
                    is_tty=False,
                ),
                0,
            )

        # main("install") invokes install_timer strictly inside FileLock
        routes, _ = self._hub_routes("2.36.0")
        urlopen, _ = make_router(routes)
        lock_held_during_install_timer: list[bool] = []
        real_install_timer = cli.install_timer

        def spy_install_timer(paths, **kwargs):
            try:
                with cli.FileLock(paths.lock_path):
                    lock_held_during_install_timer.append(False)
            except cli.LockError:
                lock_held_during_install_timer.append(True)
            return real_install_timer(paths, **kwargs)

        with mock.patch.object(cli, "install_timer", side_effect=spy_install_timer), mock.patch.object(
            cli, "_refresh_desktop_caches"
        ):
            rc = cli.main(
                ["install", "--mode", "app"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                err=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        self.assertEqual(lock_held_during_install_timer, [True])

    def test_cancelled_or_deferred_install_does_not_create_timer_units(self) -> None:
        self._seed_installed("app", "2.35.0")
        routes, _ = self._hub_routes("2.36.0")
        urlopen, _ = make_router(routes)
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        self._seed_running_pid("app", pid=5555)

        # 1. Interactive decline ("n") does not create timer units
        out_no = io.StringIO()
        rc_no = cli.main(
            ["install", "--mode", "app"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            input_fn=lambda _p: "n",
            run_cmd=fake_run,
            out=out_no,
            err=io.StringIO(),
        )
        self.assertEqual(rc_no, 0)
        self.assertIn("Update cancelled.", out_no.getvalue())
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertEqual(recorded, [])

        # 2. --defer-if-running on TTY does not create timer units
        rc_defer = cli.main(
            ["install", "--mode", "app", "--defer-if-running"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            run_cmd=fake_run,
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertEqual(rc_defer, 0)
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertEqual(recorded, [])

        # 3. Non-TTY pre-download defer does not create timer units
        rc_non_tty = cli.main(
            ["install", "--mode", "app"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            run_cmd=fake_run,
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertEqual(rc_non_tty, 0)
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertEqual(recorded, [])

        # 4. Non-TTY pre-swap TOCTOU defer (without --defer-if-running) does not create timer units
        (self.proc_root / "5555" / "exe").unlink()
        (self.proc_root / "5555").rmdir()
        real_extract_icon = cli.extract_icon

        def spawn_before_swap(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            self._seed_running_pid(variant_key, pid=6666)
            return data

        with mock.patch.object(cli, "extract_icon", side_effect=spawn_before_swap):
            rc_toctou = cli.main(
                ["install", "--mode", "app"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                err=io.StringIO(),
            )
        self.assertEqual(rc_toctou, 0)
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertEqual(recorded, [])
        self.assertEqual(list(self.paths.staging_dir("app").iterdir()), [])

    def test_install_timer_is_idempotent_and_timer_status_parses_show_states(self) -> None:
        recorded: list[list[str]] = []
        show_stdout = "ActiveState=active\nUnitFileState=enabled\nLoadState=loaded\n"

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            if "show" in cmd:
                return fake_completed(cmd, 0, stdout=show_stdout)
            return fake_completed(cmd, 0)

        # 1. First install writes both unit files and runs daemon-reload + enable --now
        self.assertTrue(cli.install_timer(self.paths, run_cmd=fake_run, out=io.StringIO()))
        self.assertEqual(
            recorded,
            [
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", "--now", "antigravity-update.timer"],
            ],
        )

        # 2. Second install with identical units and already enabled+active skips writes, daemon-reload, and enable
        recorded.clear()
        with mock.patch.object(cli, "atomic_write_bytes", side_effect=AssertionError("must not rewrite")):
            self.assertTrue(cli.install_timer(self.paths, run_cmd=fake_run, out=io.StringIO()))
        self.assertEqual(len(recorded), 1)
        self.assertIn("show", recorded[0])

        # 3. Identical units while timer is inactive/disabled skips writes & daemon-reload, runs only enable --now
        recorded.clear()
        show_stdout = "LoadState=loaded\nUnitFileState=disabled\nActiveState=inactive\n"
        with mock.patch.object(cli, "atomic_write_bytes", side_effect=AssertionError("must not rewrite")):
            self.assertTrue(cli.install_timer(self.paths, run_cmd=fake_run, out=io.StringIO()))
        self.assertEqual(
            recorded,
            [
                [
                    "systemctl",
                    "--user",
                    "show",
                    "--property=LoadState,UnitFileState,ActiveState",
                    "antigravity-update.timer",
                ],
                ["systemctl", "--user", "enable", "--now", "antigravity-update.timer"],
            ],
        )

        # 4. Changed timer unit rewrites ONLY the changed unit and runs daemon-reload + enable --now
        self.paths.timer_unit_path.write_text("[Timer]\nOnUnitActiveSec=12h\n", encoding="utf-8")
        written_paths: list[Path] = []
        real_write = cli.atomic_write_bytes

        def spy_write(dest: Path, data: bytes, mode: int = 0o644) -> None:
            written_paths.append(dest)
            real_write(dest, data, mode=mode)

        recorded.clear()
        with mock.patch.object(cli, "atomic_write_bytes", side_effect=spy_write):
            self.assertTrue(cli.install_timer(self.paths, run_cmd=fake_run, out=io.StringIO()))
        self.assertEqual(written_paths, [self.paths.timer_unit_path])
        self.assertEqual(
            recorded,
            [
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", "--now", "antigravity-update.timer"],
            ],
        )

        # 5. timer_status maps LoadState=not-found and empty UnitFileState cleanly
        for raw_out, exp_enabled, exp_active in (
            ("LoadState=not-found\nActiveState=inactive\nUnitFileState=\n", "not-found", "inactive"),
            ("ActiveState=inactive\nLoadState=loaded\nUnitFileState=\n", "disabled", "inactive"),
        ):
            with self.subTest(exp_enabled=exp_enabled):
                out_ts = io.StringIO()
                rc = cli.timer_status(
                    self.paths,
                    run_cmd=lambda cmd, _o=raw_out, **_kw: fake_completed(cmd, 0, stdout=_o),
                    out=out_ts,
                )
                self.assertEqual(rc, 0)
                self.assertIn(f"Enabled: {exp_enabled}", out_ts.getvalue())
                self.assertIn(f"Active: {exp_active}", out_ts.getvalue())


class TestOfflineGuardAndBackgroundResilience(BaseDay2TestCase):
    def test_nm_online_offline_exits_zero_without_http(self) -> None:
        self._seed_installed("app", "2.35.0")
        self.nm_online.write_text("#!/bin/sh\n", encoding="utf-8")

        called_http = False

        def fail_urlopen(*_args, **_kwargs):
            nonlocal called_http
            called_http = True
            raise AssertionError("Should not query upstream when offline")

        def offline_run(cmd, **_kwargs):
            return fake_completed(cmd, 1)

        rc = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=fail_urlopen,
            run_cmd=offline_run,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc, 0)
        self.assertFalse(called_http)

    def test_nm_online_online_proceeds_to_upstream(self) -> None:
        self._seed_installed("app", "2.36.0")
        self.nm_online.write_text("#!/bin/sh\n", encoding="utf-8")
        routes, _ = self._hub_routes("2.36.0")
        urlopen, seen = make_router(routes)

        def online_run(cmd, **_kwargs):
            return fake_completed(cmd, 0)

        rc = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=online_run,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc, 0)
        self.assertIn(cli.HUB_RELEASES_URL, seen)

    def test_missing_nm_online_and_network_error_exits_zero_silently(self) -> None:
        self._seed_installed("app", "2.35.0")

        def network_fail(*_args, **_kwargs):
            raise urllib.error.URLError("Temporary failure in name resolution")

        rc = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=network_fail,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc, 0)

    def test_lock_held_and_zero_variants_exit_zero(self) -> None:
        called = False

        def fail_run(*_args, **_kwargs):
            nonlocal called
            called = True
            raise AssertionError("Should not run commands when zero variants are installed")

        # Zero variants installed
        self.nm_online.write_text("#!/bin/sh\n", encoding="utf-8")
        rc_none = cli.main(
            ["background-check"],
            paths=self.paths,
            run_cmd=fail_run,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_none, 0)
        self.assertFalse(called)

        # Lock held by another process
        self._seed_installed("app", "2.35.0")
        self.nm_online.unlink()
        with cli.FileLock(self.paths.lock_path):
            rc_locked = cli.main(
                ["background-check"],
                paths=self.paths,
                urlopen=fail_run,
                out=io.StringIO(),
                env={},
                is_tty=False,
            )
        self.assertEqual(rc_locked, 0)

    def test_background_check_rereads_installed_under_lock_after_nm_online(self) -> None:
        # 1. All variants uninstalled during nm-online -> exits 0 with 0 HTTP calls and no notification/reinstall
        self._seed_installed("app", "2.35.0")
        self.nm_online.write_text("#!/bin/sh\n", encoding="utf-8")
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})

        def uninstall_all_during_nm_online(cmd, **_kwargs):
            cli._remove_path(self.paths.variant_root("app"))
            return fake_completed(cmd, 0)

        urlopen_never, seen_empty = make_router({})
        rc_gone = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_never,
            disk_usage=self.ok_disk,
            run_cmd=uninstall_all_during_nm_online,
            which=lambda name: f"/usr/bin/{name}",
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_gone, 0)
        self.assertEqual(seen_empty, [])
        self.assertIsNone(cli.get_installed_version("app", self.paths)[0])

        # 2. Only ide uninstalled during nm-online -> updates app only and never queries or reinstalls ide
        self._seed_installed("app", "2.35.0")
        self._seed_installed("ide", "2.8.0")
        hub_routes, hub_dl = self._hub_routes("2.36.0")
        urlopen_hub, seen_hub = make_router(hub_routes)

        def uninstall_ide_during_nm_online(cmd, **_kwargs):
            if cmd[0] == str(self.nm_online):
                cli._remove_path(self.paths.variant_root("ide"))
            return fake_completed(cmd, 0)

        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_partial = cli.main(
                ["background-check"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen_hub,
                disk_usage=self.ok_disk,
                run_cmd=uninstall_ide_during_nm_online,
                out=io.StringIO(),
                env={},
                is_tty=False,
            )
        self.assertEqual(rc_partial, 0)
        self.assertEqual(seen_hub, [cli.HUB_RELEASES_URL, hub_dl])
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")
        self.assertIsNone(cli.get_installed_version("ide", self.paths)[0])

    def test_background_check_handles_incomplete_read_and_save_state_oserror_cleanly(self) -> None:
        self._seed_installed("app", "2.35.0")

        for exc in (
            http.client.IncompleteRead(b"partial", 16),
            ConnectionResetError("connection reset"),
        ):
            with self.subTest(exc=type(exc).__name__):
                out = io.StringIO()
                rc = cli.main(
                    ["background-check"],
                    paths=self.paths,
                    machine="x86_64",
                    urlopen=lambda *_a, _e=exc, **_kw: (_ for _ in ()).throw(_e),
                    out=out,
                    err=io.StringIO(),
                    env={},
                    is_tty=False,
                )
                self.assertEqual(rc, 0)
                self.assertIn("Background check skipped app:", out.getvalue())

        # save_state raising OSError after notification dispatch exits 0 cleanly without traceback
        routes_36, _ = self._hub_routes("2.36.0")
        urlopen_36, _ = make_router(routes_36)
        out_save_err = io.StringIO()
        err_save_err = io.StringIO()
        with mock.patch.object(cli, "atomic_write_bytes", side_effect=PermissionError("ro state")):
            rc_save = cli.main(
                ["background-check"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen_36,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 0),
                which=lambda name: "/usr/bin/notify-send" if name == "notify-send" else None,
                out=out_save_err,
                err=err_save_err,
                env={},
                is_tty=False,
            )
        self.assertEqual(rc_save, 0)
        self.assertIn("Background check failed to save state:", out_save_err.getvalue())
        self.assertEqual(err_save_err.getvalue(), "")

    def test_background_check_skips_downgrade_and_custom_builds(self) -> None:
        self._seed_installed("app", "2.37.0")  # newer than upstream 2.36.0
        self._seed_installed("ide", "custom")  # custom build
        hub_routes, hub_dl = self._hub_routes("2.36.0")
        ide_routes, ide_dl = self._ide_routes("2.9.0")
        urlopen, seen = make_router({**hub_routes, **ide_routes})

        for auto_update in (False, True):
            with self.subTest(auto_update=auto_update):
                cli.save_config(self.paths, {"timer_enabled": True, "auto_update": auto_update})
                seen.clear()
                recorded: list[list[str]] = []
                rc = cli.main(
                    ["background-check"],
                    paths=self.paths,
                    machine="x86_64",
                    urlopen=urlopen,
                    disk_usage=self.ok_disk,
                    run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
                    which=lambda name: f"/usr/bin/{name}",
                    out=io.StringIO(),
                    env={},
                    is_tty=False,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(recorded, [])
                self.assertNotIn(hub_dl, seen)
                self.assertNotIn(ide_dl, seen)
                self.assertNotIn(cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64"), seen)
                self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.37.0")
                self.assertEqual(cli.get_installed_version("ide", self.paths)[0], "custom")


class TestNotificationDedupAndDispatch(BaseDay2TestCase):
    def test_dedup_re_notify_on_newer_version_and_clear_on_update(self) -> None:
        self._seed_installed("app", "2.35.0")
        routes_36, _ = self._hub_routes("2.36.0")
        urlopen_36, _ = make_router(routes_36)

        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        fake_which = lambda name: f"/usr/bin/{name}" if name in {"notify-send", "systemd-run", "systemctl"} else None

        # 1. First check dispatches transient sh unit directly (no upfront systemctl stop) and records state
        rc1 = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_36,
            run_cmd=fake_run,
            which=fake_which,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc1, 0)
        self.assertEqual(len(recorded), 1)
        self.assertEqual(
            recorded[0][:9],
            [
                "systemd-run",
                "--user",
                "--unit=antigravity-notify",
                "--collect",
                "--property=RuntimeMaxSec=300",
                "--",
                "sh",
                "-c",
                cli._NOTIFY_WAIT_SH,
            ],
        )
        self.assertEqual(recorded[0][9:12], ["_", str(self.paths.cli_bin_path), "app"])
        self.assertEqual(recorded[0][-1], str(cli.NOTIFY_TIMEOUT_SECONDS))
        self.assertEqual(cli.load_state(self.paths)["last_notified"], {"app": "2.36.0"})

        # 2. Second check for same version skips notification
        recorded.clear()
        rc2 = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_36,
            run_cmd=fake_run,
            which=fake_which,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc2, 0)
        self.assertEqual(recorded, [])

        # 3. Newer version re-notifies and updates state.json
        routes_37, _ = self._hub_routes("2.37.0")
        urlopen_37, _ = make_router(routes_37)
        rc3 = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_37,
            run_cmd=fake_run,
            which=fake_which,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc3, 0)
        self.assertEqual(len(recorded), 1)
        self.assertEqual(cli.load_state(self.paths)["last_notified"], {"app": "2.37.0"})

        # 4. Updating clears last_notified for that variant
        with mock.patch.object(cli, "_refresh_desktop_caches"):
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
        self.assertNotIn("app", cli.load_state(self.paths)["last_notified"])

    def test_combined_notification_fallback_missing_notify_send_and_corrupt_state(self) -> None:
        self._seed_installed("app", "2.35.0")
        self._seed_installed("ide", "2.8.0")
        hub_routes, _ = self._hub_routes("2.36.0")
        ide_routes, _ = self._ide_routes("2.9.0")
        urlopen, _ = make_router({**hub_routes, **ide_routes})

        # Corrupt state.json recovers cleanly
        self.paths.notify_state_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.notify_state_path.write_text("{corrupt-json", encoding="utf-8")

        # Combined update passes --mode all
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        fake_which_all = lambda name: f"/usr/bin/{name}" if name in {"notify-send", "systemd-run", "systemctl"} else None
        rc = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=fake_run,
            which=fake_which_all,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc, 0)
        systemd_cmd = recorded[-1]
        self.assertEqual(systemd_cmd[0], "systemd-run")
        self.assertEqual(systemd_cmd[9:12], ["_", str(self.paths.cli_bin_path), "all"])
        self.assertEqual(
            cli.load_state(self.paths)["last_notified"],
            {"app": "2.36.0", "ide": "2.9.0"},
        )

        # Fallback when systemd-run is missing uses non-blocking notify-send without --action/--wait
        self.paths.notify_state_path.unlink()
        recorded.clear()
        fake_which_no_sr = lambda name: "/usr/bin/notify-send" if name == "notify-send" else None
        rc_fb = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=fake_run,
            which=fake_which_no_sr,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_fb, 0)
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0][0], "notify-send")
        self.assertNotIn("-A", recorded[0])
        self.assertNotIn("--action", recorded[0])
        self.assertNotIn("--wait", recorded[0])
        self.assertNotIn("Click 'Update Now'", recorded[0][-1])
        self.assertIn("antigravity-update update", recorded[0][-1])

        # Fallback when systemd-run fails (non-zero) also falls back to notify-send
        self.paths.notify_state_path.unlink()
        recorded.clear()

        def failing_sr_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            if cmd[0] == "systemd-run":
                return fake_completed(cmd, 1, stderr="bus error")
            return fake_completed(cmd, 0)

        rc_sr_fail = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=failing_sr_run,
            which=fake_which_all,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_sr_fail, 0)
        self.assertEqual(recorded[-1][0], "notify-send")
        self.assertNotIn("-A", recorded[-1])
        self.assertNotIn("Click 'Update Now'", recorded[-1][-1])
        self.assertIn("antigravity-update update", recorded[-1][-1])

        # Single-variant non-interactive fallback includes --mode <variant>
        recorded.clear()
        ok_single = cli.dispatch_update_notification(
            {"app": "2.36.0"},
            self.paths,
            run_cmd=fake_run,
            which=fake_which_no_sr,
        )
        self.assertTrue(ok_single)
        self.assertEqual(recorded[0][0], "notify-send")
        self.assertNotIn("Click 'Update Now'", recorded[0][-1])
        self.assertIn("antigravity-update update --mode app", recorded[0][-1])

        # Missing notify-send degrades gracefully and does NOT mark notified
        self.paths.notify_state_path.unlink()
        recorded.clear()
        rc_none = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=fake_run,
            which=lambda _name: None,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_none, 0)
        self.assertEqual(recorded, [])
        self.assertFalse(self.paths.notify_state_path.exists())

    def test_dispatch_notification_retries_with_stop_only_on_conflict_and_works_without_which_sh(
        self,
    ) -> None:
        recorded: list[list[str]] = []
        sr_attempts = 0

        def conflict_once_run(cmd, **_kwargs):
            nonlocal sr_attempts
            recorded.append(list(cmd))
            if cmd[0] == "systemd-run":
                sr_attempts += 1
                return fake_completed(cmd, 1 if sr_attempts == 1 else 0, stderr="unit exists")
            return fake_completed(cmd, 0)

        fake_which_all = lambda name: (
            f"/usr/bin/{name}" if name in {"notify-send", "systemd-run", "systemctl"} else None
        )
        ok = cli.dispatch_update_notification(
            {"app": "2.36.0"},
            self.paths,
            run_cmd=conflict_once_run,
            which=fake_which_all,
        )
        self.assertTrue(ok)
        self.assertEqual(len(recorded), 3)
        self.assertEqual(recorded[0][0], "systemd-run")
        self.assertEqual(recorded[1], ["systemctl", "--user", "stop", "antigravity-notify.service"])
        self.assertEqual(recorded[2][0], "systemd-run")

        # Works when which() only returns notify-send and systemd-run (not sh)
        recorded_min: list[list[str]] = []
        ok_min = cli.dispatch_update_notification(
            {"ide": "2.9.0"},
            self.paths,
            run_cmd=lambda cmd, **_kw: recorded_min.append(list(cmd)) or fake_completed(cmd, 0),
            which=lambda name: f"/usr/bin/{name}" if name in {"notify-send", "systemd-run"} else None,
        )
        self.assertTrue(ok_min)
        self.assertEqual(len(recorded_min), 1)
        self.assertEqual(recorded_min[0][0], "systemd-run")

        # Fallback notify-send includes '--' before summary & body
        recorded_fb: list[list[str]] = []
        ok_fb = cli.dispatch_update_notification(
            {"app": "2.36.0"},
            self.paths,
            run_cmd=lambda cmd, **_kw: recorded_fb.append(list(cmd)) or fake_completed(cmd, 0),
            which=lambda name: "/usr/bin/notify-send" if name == "notify-send" else None,
        )
        self.assertTrue(ok_fb)
        self.assertEqual(recorded_fb[0][-3], "--")

    def test_notify_wait_sh_behavioral_click_dismiss_and_shell_injection_safety(self) -> None:
        mock_bin = self.root / "notify-bin"
        mock_bin.mkdir()
        notify_log = self.root / "notify-args.txt"
        cli_log = self.root / "cli-args.txt"

        # Mock notify-send prints MOCK_NOTIFY_ACTION and logs exact NUL-separated argv
        mock_notify = mock_bin / "notify-send"
        mock_notify.write_text(
            "#!/bin/sh\n"
            'printf "%s\\0" "$@" > "$MOCK_NOTIFY_LOG"\n'
            'if [ -n "${MOCK_NOTIFY_EXIT:-}" ]; then exit "$MOCK_NOTIFY_EXIT"; fi\n'
            'printf "%s\\n" "${MOCK_NOTIFY_ACTION:-}"\n',
            encoding="utf-8",
        )
        os.chmod(mock_notify, 0o755)

        # Mock CLI in a directory containing spaces
        spaced_dir = self.root / "my bin dir"
        spaced_dir.mkdir()
        mock_cli = spaced_dir / "antigravity-update"
        mock_cli.write_text(
            "#!/bin/sh\n"
            'printf "%s\\0" "$@" > "$MOCK_CLI_LOG"\n',
            encoding="utf-8",
        )
        os.chmod(mock_cli, 0o755)

        pwn1 = self.root / "pwn1"
        pwn2 = self.root / "pwn2"
        pwn3 = self.root / "pwn3"
        summary = f"--help $(touch {pwn1}) `touch {pwn2}` 'a' \"b\" $HOME"
        body = f"-e ; touch {pwn3}"
        env = {
            "PATH": f"{mock_bin}:/usr/bin:/bin",
            "MOCK_NOTIFY_LOG": str(notify_log),
            "MOCK_CLI_LOG": str(cli_log),
            "MOCK_NOTIFY_ACTION": "update",
        }

        # 1. Click with hostile metacharacters executes CLI safely without shell injection
        res_click = subprocess.run(
            ["sh", "-c", cli._NOTIFY_WAIT_SH, "_", str(mock_cli), "all", summary, body, "antigravity", "5"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_click.returncode, 0, res_click.stderr)
        self.assertFalse(pwn1.exists())
        self.assertFalse(pwn2.exists())
        self.assertFalse(pwn3.exists())
        notify_argv = [arg for arg in notify_log.read_text(encoding="utf-8").split("\0") if arg]
        self.assertEqual(
            notify_argv,
            [
                "-a",
                "Antigravity Updater",
                "-i",
                "antigravity",
                "-A",
                "update=Update Now",
                "--",
                summary,
                body,
            ],
        )
        cli_argv = [arg for arg in cli_log.read_text(encoding="utf-8").split("\0") if arg]
        self.assertEqual(cli_argv, ["launch-update", "--mode", "all"])

        # 2. Dismiss (empty stdout) does not invoke CLI
        cli_log.unlink()
        res_dismiss = subprocess.run(
            ["sh", "-c", cli._NOTIFY_WAIT_SH, "_", str(mock_cli), "app", "Title", "Body", "", "5"],
            env={**env, "MOCK_NOTIFY_ACTION": ""},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_dismiss.returncode, 0)
        self.assertFalse(cli_log.exists())
        notify_argv_no_icon = [arg for arg in notify_log.read_text(encoding="utf-8").split("\0") if arg]
        self.assertNotIn("-i", notify_argv_no_icon)

        # 3. Timeout / non-zero notify-send exits 0 cleanly without invoking CLI
        res_fail = subprocess.run(
            ["sh", "-c", cli._NOTIFY_WAIT_SH, "_", str(mock_cli), "app", "Title", "Body", "antigravity", "5"],
            env={**env, "MOCK_NOTIFY_EXIT": "124"},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_fail.returncode, 0)
        self.assertFalse(cli_log.exists())


class TestNotifyWaitTerminalAndDesktopAction(BaseDay2TestCase):
    def test_notify_wait_click_dismiss_and_timeout(self) -> None:
        spawned: list[tuple[list[str], dict]] = []

        def fake_popen(cmd, **kwargs):
            spawned.append((list(cmd), kwargs))
            return mock.MagicMock()

        which_ptyxis = lambda name: "/usr/bin/ptyxis" if name == "ptyxis" else None

        # Click "update" spawns terminal launcher
        captured_kwargs: dict = {}

        def click_run(cmd, **kwargs):
            captured_kwargs.update(kwargs)
            return fake_completed(cmd, 0, stdout="update\n")

        rc_click = cli.main(
            [
                "notify-wait",
                "--mode",
                "app",
                "--summary",
                "Update",
                "--body",
                "Body",
                "--icon",
                "antigravity",
                "--timeout",
                "120",
            ],
            paths=self.paths,
            env={},
            is_tty=False,
            run_cmd=click_run,
            which=which_ptyxis,
            popen=fake_popen,
            out=io.StringIO(),
        )
        self.assertEqual(rc_click, 0)
        self.assertEqual(captured_kwargs.get("timeout"), 120)
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0][0][:2], ["/usr/bin/ptyxis", "--"])
        self.assertTrue(spawned[0][1].get("start_new_session"))

        # Dismiss (empty stdout) does not launch terminal
        spawned.clear()
        rc_dismiss = cli.cmd_notify_wait(
            "app",
            "Update",
            "Body",
            "antigravity",
            self.paths,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 0, stdout=""),
            which=which_ptyxis,
            popen=fake_popen,
        )
        self.assertEqual(rc_dismiss, 0)
        self.assertEqual(spawned, [])

        # TimeoutExpired exits 0 without launching terminal
        def timeout_run(cmd, **_kw):
            raise subprocess.TimeoutExpired(cmd, 300)

        rc_timeout = cli.cmd_notify_wait(
            "app",
            "Update",
            "Body",
            "antigravity",
            self.paths,
            run_cmd=timeout_run,
            which=which_ptyxis,
            popen=fake_popen,
        )
        self.assertEqual(rc_timeout, 0)
        self.assertEqual(spawned, [])

    def test_notify_wait_rejects_non_positive_timeout_and_passes_double_dash(self) -> None:
        recorded: list[list[str]] = []

        for bad_timeout in (0, -5, True, False):
            with self.subTest(timeout=bad_timeout):
                with self.assertRaises(cli.UpdaterError):
                    cli.cmd_notify_wait(
                        "app",
                        "Summary",
                        "Body",
                        "antigravity",
                        self.paths,
                        timeout=bad_timeout,
                        run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
                    )
        self.assertEqual(recorded, [])

        for bad_arg in ("0", "-10"):
            err = io.StringIO()
            rc = cli.main(
                [
                    "notify-wait",
                    "--mode",
                    "app",
                    "--summary",
                    "S",
                    "--body",
                    "B",
                    "--icon",
                    "antigravity",
                    "--timeout",
                    bad_arg,
                ],
                paths=self.paths,
                env={},
                is_tty=False,
                run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
                out=io.StringIO(),
                err=err,
            )
            self.assertEqual(rc, 1)
            self.assertIn("--timeout", err.getvalue())
        self.assertEqual(recorded, [])

        # Summary starting with '--' is strictly separated by '--'
        rc_dash = cli.cmd_notify_wait(
            "app",
            "--help",
            "-e",
            "antigravity",
            self.paths,
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0, stdout=""),
        )
        self.assertEqual(rc_dash, 0)
        self.assertEqual(recorded[0][-3:], ["--", "--help", "-e"])

    def test_launch_update_in_terminal_uses_transient_unit_and_falls_back_to_popen(self) -> None:
        recorded_runs: list[list[str]] = []
        spawned: list[tuple[list[str], dict]] = []

        def fake_popen(cmd, **kwargs):
            spawned.append((list(cmd), kwargs))
            return mock.MagicMock()

        which_both = lambda name: f"/usr/bin/{name}" if name in {"systemd-run", "alacritty"} else None

        # Clicking "Update Now" launches terminal in its own transient systemd-run unit
        def click_and_launch_run(cmd, **_kwargs):
            recorded_runs.append(list(cmd))
            if cmd[0] == "notify-send":
                return fake_completed(cmd, 0, stdout="update\n")
            return fake_completed(cmd, 0)

        rc = cli.cmd_notify_wait(
            "app",
            "Update",
            "Body",
            "antigravity",
            self.paths,
            run_cmd=click_and_launch_run,
            which=which_both,
            popen=fake_popen,
        )
        self.assertEqual(rc, 0)
        self.assertEqual(spawned, [])
        self.assertEqual(len(recorded_runs), 2)
        self.assertEqual(
            recorded_runs[1][:6],
            ["systemd-run", "--user", "--collect", "--", "/usr/bin/alacritty", "-e"],
        )

        # Fallback to popen when systemd-run fails with non-zero exit
        recorded_runs.clear()
        spawned.clear()
        rc_fail = cli.main(
            ["launch-update", "--mode", "ide"],
            paths=self.paths,
            env={},
            is_tty=False,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1, stderr="bus error"),
            which=which_both,
            popen=fake_popen,
            out=io.StringIO(),
        )
        self.assertEqual(rc_fail, 0)
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0][0][:2], ["/usr/bin/alacritty", "-e"])
        self.assertTrue(spawned[0][1].get("start_new_session"))

        # Fallback to popen when systemd-run raises OSError
        spawned.clear()

        def raise_oserror(_cmd, **_kw):
            raise OSError("exec failed")

        cli.launch_update_in_terminal(
            "app",
            self.paths,
            run_cmd=raise_oserror,
            which=which_both,
            popen=fake_popen,
        )
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0][0][:2], ["/usr/bin/alacritty", "-e"])
        self.assertTrue(spawned[0][1].get("start_new_session"))

    def test_terminal_fallback_order_and_missing_error(self) -> None:
        inner = ["bash", "-c", "echo hi"]

        cmd_xdg = cli.build_terminal_command(
            inner,
            which=lambda name: f"/usr/bin/{name}" if name in {"xdg-terminal-exec", "ptyxis"} else None,
        )
        self.assertEqual(cmd_xdg, ["/usr/bin/xdg-terminal-exec", *inner])

        cmd_ptyxis = cli.build_terminal_command(
            inner,
            which=lambda name: f"/usr/bin/{name}" if name in {"ptyxis", "konsole"} else None,
        )
        self.assertEqual(cmd_ptyxis, ["/usr/bin/ptyxis", "--", *inner])

        cmd_konsole = cli.build_terminal_command(
            inner,
            which=lambda name: f"/usr/bin/{name}" if name in {"konsole", "xterm"} else None,
        )
        self.assertEqual(cmd_konsole, ["/usr/bin/konsole", "-e", *inner])

        cmd_gnome = cli.build_terminal_command(
            inner,
            which=lambda name: f"/usr/bin/{name}" if name == "gnome-terminal" else None,
        )
        self.assertEqual(cmd_gnome, ["/usr/bin/gnome-terminal", "--", *inner])

        cmd_xterm = cli.build_terminal_command(
            inner,
            which=lambda name: f"/usr/bin/{name}" if name == "xterm" else None,
        )
        self.assertEqual(cmd_xterm, ["/usr/bin/xterm", "-e", *inner])

        with self.assertRaises(cli.UpdaterError):
            cli.build_terminal_command(inner, which=lambda _name: None)

    def test_desktop_entry_check_updates_action_without_terminal_true(self) -> None:
        for key in ("app", "ide"):
            content = cli.render_desktop_entry(
                cli.VARIANTS[key],
                self.paths.bin_link(key),
                cli_path=self.paths.cli_bin_path,
            )
            self.assertIn("Actions=new-empty-window;check-updates;", content)
            self.assertIn("[Desktop Action check-updates]", content)
            action_section = content.split("[Desktop Action check-updates]", 1)[1]
            self.assertIn("Name=Check for Updates", action_section)
            self.assertIn(
                f"Exec={self.paths.cli_bin_path} launch-update --mode {key}",
                action_section,
            )
            self.assertNotIn("Terminal=true", action_section)


class TestOptInAutoUpdate(BaseDay2TestCase):
    def test_config_defaults_and_toggle_atomic_write(self) -> None:
        out_show = io.StringIO()
        rc = cli.main(["config", "--show"], paths=self.paths, out=out_show, env={}, is_tty=False)
        self.assertEqual(rc, 0)
        parsed = json.loads(out_show.getvalue())
        self.assertEqual(parsed, {"timer_enabled": True, "auto_update": False})
        self.assertFalse(self.paths.config_path.exists())

        out_on = io.StringIO()
        rc_on = cli.main(["config", "--auto-update", "on"], paths=self.paths, out=out_on, env={}, is_tty=False)
        self.assertEqual(rc_on, 0)
        self.assertIn("Auto-update enabled.", out_on.getvalue())
        self.assertTrue(cli.load_config(self.paths)["auto_update"])
        self.assertEqual(stat.S_IMODE(self.paths.config_path.stat().st_mode), 0o600)

        out_off = io.StringIO()
        rc_off = cli.main(["config", "--auto-update", "off"], paths=self.paths, out=out_off, env={}, is_tty=False)
        self.assertEqual(rc_off, 0)
        self.assertFalse(cli.load_config(self.paths)["auto_update"])

    def test_config_strict_save_and_corrupt_load_warning(self) -> None:
        for bad_cfg in (
            {"auto_update": "false"},
            {"timer_enabled": 1},
            {"auto_update": None},
        ):
            with self.subTest(bad_cfg=bad_cfg):
                with self.assertRaises(cli.UpdaterError):
                    cli.save_config(self.paths, bad_cfg)
                self.assertFalse(self.paths.config_path.exists())

        self.paths.config_path.parent.mkdir(parents=True, exist_ok=True)
        for raw_text in ("{corrupt-json", "[1, 2, 3]", '{"auto_update": "true", "timer_enabled": 1}'):
            with self.subTest(raw_text=raw_text):
                self.paths.config_path.write_text(raw_text, encoding="utf-8")
                err = io.StringIO()
                out = io.StringIO()
                rc = cli.main(
                    ["config", "--show"],
                    paths=self.paths,
                    out=out,
                    err=err,
                    env={},
                    is_tty=False,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out.getvalue()), {"timer_enabled": True, "auto_update": False})
                self.assertIn("Warning:", err.getvalue())

    def test_auto_update_swaps_atomically_when_not_running(self) -> None:
        self._seed_installed("app", "2.35.0")
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        routes, _ = self._hub_routes("2.36.0")
        urlopen, _ = make_router(routes)

        recorded_cmds: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded_cmds.append(list(cmd))
            return fake_completed(cmd, 0)

        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.main(
                ["background-check"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        ver, _ = cli.get_installed_version("app", self.paths)
        self.assertEqual(ver, "2.36.0")
        self.assertFalse(any(cmd[0] == "sudo" for cmd in recorded_cmds))

    def test_auto_update_defers_when_running_before_download(self) -> None:
        self._seed_installed("app", "2.35.0")
        self._seed_running_pid("app", pid=5555)
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        routes, dl_url = self._hub_routes("2.36.0")
        urlopen, seen = make_router(routes)

        rc = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertNotIn(dl_url, seen)
        ver, _ = cli.get_installed_version("app", self.paths)
        self.assertEqual(ver, "2.35.0")

    def test_toctou_guard_defers_if_process_starts_before_swap_and_cleans_staging(self) -> None:
        self._seed_installed("app", "2.35.0")
        routes, _ = self._hub_routes("2.36.0")
        urlopen, _ = make_router(routes)

        real_extract_icon = cli.extract_icon

        def extract_and_launch(variant_key: str, bundle_dir: Path) -> bytes:
            data = real_extract_icon(variant_key, bundle_dir)
            self._seed_running_pid(variant_key, pid=7777)
            return data

        out = io.StringIO()
        with mock.patch.object(cli, "extract_icon", side_effect=extract_and_launch):
            rc = cli.install_or_update_variant(
                "app",
                self.paths,
                defer_if_running=True,
                assume_yes=False,
                env={},
                is_tty=False,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                out=out,
            )

        self.assertEqual(rc, 0)
        self.assertIn("deferring update", out.getvalue())
        ver, _ = cli.get_installed_version("app", self.paths)
        self.assertEqual(ver, "2.35.0")
        self.assertEqual(os.readlink(self.paths.current_link("app")), str(Path("versions") / "2.35.0"))
        staging_entries = list(self.paths.staging_dir("app").iterdir())
        self.assertEqual(staging_entries, [])

    def test_background_check_auto_update_parallel_metadata_and_single_fetch_per_endpoint(
        self,
    ) -> None:
        self._seed_installed("app", "2.35.0")
        self._seed_installed("ide", "2.8.0")
        hub_routes, hub_dl = self._hub_routes("2.36.0")
        ide_routes, ide_dl = self._ide_routes("2.9.0")
        ide_api = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        all_routes = {**hub_routes, **ide_routes}

        # 1. Notify mode (auto_update=False): only 2 metadata calls total, 0 calls to IDE_UPDATE_API_TMPL
        urlopen_notify, seen_notify = make_router(all_routes)
        rc_notify = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_notify,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 0),
            which=lambda name: "/usr/bin/notify-send" if name == "notify-send" else None,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_notify, 0)
        self.assertEqual(set(seen_notify), {cli.HUB_RELEASES_URL, cli.IDE_RELEASES_URL})
        self.assertEqual(len(seen_notify), 2)
        self.assertNotIn(ide_api, seen_notify)

        # 2. Auto-update mode: parallel releases check (barrier proves 2 threads) + exact 1 call per endpoint
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        barrier = threading.Barrier(2, timeout=5)
        seen_auto: list[str] = []
        seen_lock = threading.Lock()

        def parallel_auto_urlopen(req: object, timeout: int = 30, context: object = None) -> FakeResponse:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            with seen_lock:
                seen_auto.append(url)
            if url in (cli.HUB_RELEASES_URL, cli.IDE_RELEASES_URL):
                barrier.wait()
            if url not in all_routes:
                raise AssertionError(f"Unexpected URL requested: {url}")
            body, headers = all_routes[url]
            return FakeResponse(body, headers)

        with mock.patch.object(cli, "_refresh_desktop_caches") as mock_refresh, mock.patch.object(
            cli, "report_legacy_rpms"
        ) as mock_report_rpms:
            rc_auto = cli.main(
                ["background-check"],
                paths=self.paths,
                machine="x86_64",
                urlopen=parallel_auto_urlopen,
                disk_usage=self.ok_disk,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 0),
                out=io.StringIO(),
                env={},
                is_tty=False,
            )
        self.assertEqual(rc_auto, 0)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")
        self.assertEqual(cli.get_installed_version("ide", self.paths)[0], "2.9.0")
        self.assertEqual(seen_auto.count(cli.HUB_RELEASES_URL), 1)
        self.assertEqual(seen_auto.count(cli.IDE_RELEASES_URL), 1)
        self.assertEqual(seen_auto.count(ide_api), 1)
        self.assertEqual(seen_auto.count(hub_dl), 1)
        self.assertEqual(seen_auto.count(ide_dl), 1)
        self.assertEqual(len(seen_auto), 5)
        self.assertEqual(mock_refresh.call_count, 1)
        mock_report_rpms.assert_called_once()
        self.assertEqual(mock_report_rpms.call_args[0][0], ["app", "ide"])


if __name__ == "__main__":
    unittest.main()
