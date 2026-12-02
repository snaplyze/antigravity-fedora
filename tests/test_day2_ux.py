"""Unit tests for Day-2 timer, clickable notifications, and opt-in auto-update."""

from __future__ import annotations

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
        cli,
        fake_completed,
        hub_routes,
        ide_routes,
        make_router,
        seed_installed_variant,
        seed_running_pid,
    )
else:
    from support import (
        BaseUpdaterTestCase,
        FakeResponse,
        cli,
        fake_completed,
        hub_routes,
        ide_routes,
        make_router,
        seed_installed_variant,
        seed_running_pid,
    )


class BaseDay2TestCase(BaseUpdaterTestCase):
    def _seed_installed(self, key: str, version: str = "2.35.0") -> Path:
        return seed_installed_variant(self.paths, key, version, with_binary=True)

    def _seed_running_pid(
        self,
        key: str,
        pid: int = 4242,
        *,
        version: str | None = None,
        deleted: bool = False,
    ) -> Path:
        return seed_running_pid(
            self.proc_root,
            self.paths,
            key,
            pid,
            version=version,
            deleted=deleted,
        )

    def _split_systemd_run(self, cmd: list[str]) -> tuple[list[str], list[str]]:
        self.assertEqual(cmd[0], "systemd-run")
        self.assertIn("--", cmd)
        sep = cmd.index("--")
        return cmd[1:sep], cmd[sep + 1 :]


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

    def test_install_dry_run_and_no_timer_skip_systemd_units(self) -> None:
        routes, _ = hub_routes("2.36.0")
        urlopen, _ = make_router(routes)
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        # --dry-run writes no units and invokes no systemctl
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

        # --no-timer writes no units and invokes no systemctl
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

    def test_install_respects_config_timer_enabled_and_enables_by_default(self) -> None:
        routes, _ = hub_routes("2.36.0")
        urlopen, _ = make_router(routes)
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        # config timer_enabled=False skips timer installation
        cli.save_config(self.paths, {"timer_enabled": False, "auto_update": False})
        rc_cfg = cli.main(
            ["install", "--mode", "app"],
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

        # Default (timer_enabled=True) installs units and calls daemon-reload + enable --now
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": False})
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

    def test_read_only_timer_and_config_never_create_or_block_on_lock(self) -> None:
        fake_run = lambda cmd, **_kwargs: fake_completed(cmd, 0, stdout="inactive\n")

        for argv in (["timer", "status"], ["config", "--show"], ["config"]):
            with self.subTest(argv=argv):
                rc = cli.main(
                    argv,
                    paths=self.paths,
                    run_cmd=fake_run,
                    out=io.StringIO(),
                    err=io.StringIO(),
                    env={},
                    is_tty=False,
                )
                self.assertEqual(rc, 0)
        self.assertFalse(self.paths.lock_path.exists())
        self.assertFalse(self.paths.state_dir.exists())

        with cli.FileLock(self.paths.lock_path):
            for argv in (["timer", "status"], ["config", "--show"]):
                with self.subTest(locked_argv=argv):
                    rc = cli.main(
                        argv,
                        paths=self.paths,
                        run_cmd=fake_run,
                        out=io.StringIO(),
                        err=io.StringIO(),
                        env={},
                        is_tty=False,
                    )
                    self.assertEqual(rc, 0)

    def test_mutating_timer_and_config_fail_when_lock_held(self) -> None:
        fake_run = lambda cmd, **_kwargs: fake_completed(cmd, 0, stdout="inactive\n")

        with cli.FileLock(self.paths.lock_path):
            with self.assertRaises(cli.LockError):
                cli.cmd_timer("enable", self.paths, run_cmd=fake_run, out=io.StringIO())
            with self.assertRaises(cli.LockError):
                cli.cmd_timer("disable", self.paths, run_cmd=fake_run, out=io.StringIO())
            with self.assertRaises(cli.LockError):
                cli.cmd_config(self.paths, auto_update="on", out=io.StringIO())

            for argv in (["timer", "enable"], ["config", "--auto-update", "on"]):
                with self.subTest(argv=argv):
                    err = io.StringIO()
                    rc = cli.main(
                        argv,
                        paths=self.paths,
                        run_cmd=fake_run,
                        out=io.StringIO(),
                        err=err,
                        env={},
                        is_tty=False,
                    )
                    self.assertEqual(rc, 1)
                    self.assertIn("holds", err.getvalue())

    def test_install_invokes_install_timer_inside_file_lock(self) -> None:
        fake_run = lambda cmd, **_kwargs: fake_completed(cmd, 0, stdout="inactive\n")
        routes, _ = hub_routes("2.36.0")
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

        with mock.patch.object(cli, "install_timer", side_effect=spy_install_timer):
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

    def test_pre_download_cancelled_or_deferred_install_skips_timer(self) -> None:
        self._seed_installed("app", "2.35.0")
        self._seed_running_pid("app", pid=5555)
        routes, _ = hub_routes("2.36.0")
        urlopen, _ = make_router(routes)
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        cases = (
            ("interactive_decline", ["install", "--mode", "app"], True, lambda _p: "n", "Update cancelled."),
            ("defer_flag_tty", ["install", "--mode", "app", "--defer-if-running"], True, input, None),
            ("non_tty_defer", ["install", "--mode", "app"], False, input, None),
        )
        for label, argv, is_tty, input_fn, expected_text in cases:
            with self.subTest(case=label):
                out = io.StringIO()
                rc = cli.main(
                    argv,
                    paths=self.paths,
                    machine="x86_64",
                    urlopen=urlopen,
                    disk_usage=self.ok_disk,
                    env={},
                    is_tty=is_tty,
                    input_fn=input_fn,
                    run_cmd=fake_run,
                    out=out,
                    err=io.StringIO(),
                )
                self.assertEqual(rc, 0)
                if expected_text is not None:
                    self.assertIn(expected_text, out.getvalue())
                self.assertFalse(self.paths.service_unit_path.exists())
                self.assertFalse(self.paths.timer_unit_path.exists())
                self.assertEqual(recorded, [])

    def test_pre_swap_toctou_deferred_install_skips_timer(self) -> None:
        self._seed_installed("app", "2.35.0")
        routes, _ = hub_routes("2.36.0")
        urlopen, _ = make_router(routes)
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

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

    def test_install_timer_unchanged_units_missing_systemctl_and_write_if_changed_oserror(
        self,
    ) -> None:
        # 1. Pre-existing identical unit files + missing systemctl -> warns and returns False
        cli.atomic_write_bytes(
            self.paths.service_unit_path, cli.render_service_unit().encode("utf-8"), mode=0o644
        )
        cli.atomic_write_bytes(
            self.paths.timer_unit_path, cli.render_timer_unit().encode("utf-8"), mode=0o644
        )

        def missing_systemctl(_cmd, **_kwargs):
            raise FileNotFoundError("systemctl")

        out = io.StringIO()
        self.assertFalse(cli.install_timer(self.paths, run_cmd=missing_systemctl, out=out))
        self.assertIn("'systemctl' not found", out.getvalue())

        # 2. _write_if_changed handles OSError when reading existing file and still writes
        target = self.root / "unit.service"
        target.write_bytes(b"old")
        with mock.patch.object(Path, "read_bytes", side_effect=OSError("unreadable")):
            self.assertTrue(cli._write_if_changed(target, b"new", mode=0o644))
        self.assertEqual(target.read_bytes(), b"new")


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
        routes, _ = hub_routes("2.36.0")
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
        app_routes, hub_dl = hub_routes("2.36.0")
        urlopen_hub, seen_hub = make_router(app_routes)

        def uninstall_ide_during_nm_online(cmd, **_kwargs):
            if cmd[0] == str(self.nm_online):
                cli._remove_path(self.paths.variant_root("ide"))
            return fake_completed(cmd, 0)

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
        routes_36, _ = hub_routes("2.36.0")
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
        app_routes, hub_dl = hub_routes("2.36.0")
        ide_r, ide_dl = ide_routes("2.9.0")
        urlopen, seen = make_router({**app_routes, **ide_r})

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
                    run_cmd=lambda cmd, _rec=recorded, **_kw: _rec.append(list(cmd)) or fake_completed(cmd, 0),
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

    def test_is_online_oserror_and_background_check_partial_variant_errors(self) -> None:
        # 1. is_online fails open when nm-online invocation raises OSError
        self.nm_online.write_text("#!/bin/sh\n", encoding="utf-8")

        def raise_oserror(_cmd, **_kwargs):
            raise OSError("exec failed")

        self.assertTrue(cli.is_online(self.paths, run_cmd=raise_oserror))
        self.nm_online.unlink()

        # 2. Upstream resolution failure for app does not block notification for ide
        self._seed_installed("app", "2.35.0")
        self._seed_installed("ide", "2.8.0")
        ide_r, _ = ide_routes("2.9.0")
        urlopen_ide, _ = make_router(ide_r)

        def app_fails_ide_ok(req: object, timeout: int = 30, context: object = None) -> FakeResponse:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url == cli.HUB_RELEASES_URL:
                raise urllib.error.URLError("hub unreachable")
            return urlopen_ide(req, timeout=timeout, context=context)

        out_partial = io.StringIO()
        recorded: list[list[str]] = []
        rc_partial = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=app_fails_ide_ok,
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
            which=lambda name: "/usr/bin/notify-send" if name == "notify-send" else None,
            out=out_partial,
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_partial, 0)
        self.assertIn("Background check skipped app:", out_partial.getvalue())
        self.assertEqual(cli.load_state(self.paths)["last_notified"], {"ide": "2.9.0"})

        # 3. auto_update failure for app prints message and still auto-updates ide
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        bad_hub_r, _ = hub_routes("2.36.0", tarball=b"not-a-tarball")
        urlopen_mixed, _ = make_router({**bad_hub_r, **ide_r})
        out_auto = io.StringIO()
        rc_auto = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_mixed,
            disk_usage=self.ok_disk,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 0),
            out=out_auto,
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_auto, 0)
        self.assertIn("Background auto-update failed for app:", out_auto.getvalue())
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.35.0")
        self.assertEqual(cli.get_installed_version("ide", self.paths)[0], "2.9.0")


class TestNotificationDedupAndDispatch(BaseDay2TestCase):
    def test_dedup_re_notify_on_newer_version_and_clear_on_update(self) -> None:
        self._seed_installed("app", "2.35.0")
        routes_36, _ = hub_routes("2.36.0")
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
        flags, payload = self._split_systemd_run(recorded[0])
        self.assertIn("--user", flags)
        self.assertIn("--collect", flags)
        self.assertIn("--unit=antigravity-notify", flags)
        self.assertIn(f"--property=RuntimeMaxSec={cli.NOTIFY_TIMEOUT_SECONDS}", flags)
        self.assertEqual(
            payload[:6],
            ["sh", "-c", cli._NOTIFY_WAIT_SH, "_", str(self.paths.cli_bin_path), "app"],
        )
        self.assertEqual(payload[-1], str(cli.NOTIFY_TIMEOUT_SECONDS))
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
        routes_37, _ = hub_routes("2.37.0")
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

    def test_combined_notification_recovers_corrupt_state_and_passes_mode_all(self) -> None:
        self._seed_installed("app", "2.35.0")
        self._seed_installed("ide", "2.8.0")
        app_routes, _ = hub_routes("2.36.0")
        ide_r, _ = ide_routes("2.9.0")
        urlopen, _ = make_router({**app_routes, **ide_r})

        # Corrupt state.json recovers cleanly
        self.paths.notify_state_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.notify_state_path.write_text("{corrupt-json", encoding="utf-8")

        recorded: list[list[str]] = []
        fake_which_all = lambda name: (
            f"/usr/bin/{name}" if name in {"notify-send", "systemd-run", "systemctl"} else None
        )
        rc = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
            which=fake_which_all,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc, 0)
        flags, payload = self._split_systemd_run(recorded[-1])
        self.assertIn("--user", flags)
        self.assertIn("--collect", flags)
        self.assertIn("--unit=antigravity-notify", flags)
        self.assertEqual(
            payload[:6],
            ["sh", "-c", cli._NOTIFY_WAIT_SH, "_", str(self.paths.cli_bin_path), "all"],
        )
        self.assertEqual(
            cli.load_state(self.paths)["last_notified"],
            {"app": "2.36.0", "ide": "2.9.0"},
        )

    def test_notification_fallback_when_systemd_run_missing_or_failing(self) -> None:
        self._seed_installed("app", "2.35.0")
        self._seed_installed("ide", "2.8.0")
        app_routes, _ = hub_routes("2.36.0")
        ide_r, _ = ide_routes("2.9.0")
        urlopen, _ = make_router({**app_routes, **ide_r})

        fake_which_no_sr = lambda name: "/usr/bin/notify-send" if name == "notify-send" else None
        fake_which_all = lambda name: (
            f"/usr/bin/{name}" if name in {"notify-send", "systemd-run", "systemctl"} else None
        )

        # Fallback when systemd-run is missing uses non-blocking notify-send without --action/--wait
        recorded: list[list[str]] = []
        rc_fb = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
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
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
            which=fake_which_no_sr,
        )
        self.assertTrue(ok_single)
        self.assertEqual(recorded[0][0], "notify-send")
        self.assertNotIn("Click 'Update Now'", recorded[0][-1])
        self.assertIn("antigravity-update update --mode app", recorded[0][-1])

    def test_missing_notify_send_degrades_gracefully_without_marking_state(self) -> None:
        self._seed_installed("app", "2.35.0")
        self._seed_installed("ide", "2.8.0")
        app_routes, _ = hub_routes("2.36.0")
        ide_r, _ = ide_routes("2.9.0")
        urlopen, _ = make_router({**app_routes, **ide_r})

        recorded: list[list[str]] = []
        rc_none = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen,
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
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

    def test_dispatch_notification_oserror_fallback_and_notify_send_oserror(self) -> None:
        # 1. systemd-run raising OSError falls back cleanly to direct notify-send
        recorded: list[list[str]] = []

        def sr_oserror_notify_ok(cmd, **_kwargs):
            recorded.append(list(cmd))
            if cmd[0] == "systemd-run":
                raise OSError("systemd-run exec error")
            return fake_completed(cmd, 0)

        which_both = lambda name: f"/usr/bin/{name}" if name in {"notify-send", "systemd-run"} else None
        ok_fb = cli.dispatch_update_notification(
            {"app": "2.36.0"},
            self.paths,
            run_cmd=sr_oserror_notify_ok,
            which=which_both,
        )
        self.assertTrue(ok_fb)
        self.assertEqual([c[0] for c in recorded], ["systemd-run", "notify-send"])

        # 2. Fallback notify-send raising OSError returns False cleanly
        def notify_oserror(_cmd, **_kwargs):
            raise OSError("notify-send exec error")

        ok_fail = cli.dispatch_update_notification(
            {"app": "2.36.0"},
            self.paths,
            run_cmd=notify_oserror,
            which=lambda name: "/usr/bin/notify-send" if name == "notify-send" else None,
        )
        self.assertFalse(ok_fail)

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

    def test_notification_daemon_busctl_availability_gate_and_fail_open(self) -> None:
        self._seed_installed("app", "2.35.0")
        routes_36, _ = hub_routes("2.36.0")
        urlopen_36, _ = make_router(routes_36)
        which_with_busctl = lambda name: (
            f"/usr/bin/{name}" if name in {"notify-send", "systemd-run", "busctl"} else None
        )

        # 1. busctl lists bus without org.freedesktop.Notifications (even with near-miss prefix) ->
        #    returns False, 0 systemd-run/notify-send calls, last_notified NOT recorded.
        recorded: list[list[str]] = []

        def run_no_daemon(cmd, **_kwargs):
            recorded.append(list(cmd))
            if cmd[0] == "busctl":
                return fake_completed(
                    cmd,
                    0,
                    stdout=(
                        ":1.1 100 systemd user :1.1 user@1000.service - -\n"
                        "org.freedesktop.Notifications.Other 200 other user :1.2 - - -\n"
                    ),
                )
            return fake_completed(cmd, 0)

        rc_no_daemon = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_36,
            run_cmd=run_no_daemon,
            which=which_with_busctl,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_no_daemon, 0)
        self.assertEqual(recorded, [["busctl", "--user", "list", "--no-legend"]])
        self.assertEqual(cli.load_state(self.paths)["last_notified"], {})

        # 2. busctl returns rc=1 (no user D-Bus session) -> returns False, no dispatch, no state write
        recorded.clear()

        def run_no_bus(cmd, **_kwargs):
            recorded.append(list(cmd))
            if cmd[0] == "busctl":
                return fake_completed(cmd, 1, stderr="Failed to connect to bus")
            return fake_completed(cmd, 0)

        rc_no_bus = cli.main(
            ["background-check"],
            paths=self.paths,
            machine="x86_64",
            urlopen=urlopen_36,
            run_cmd=run_no_bus,
            which=which_with_busctl,
            out=io.StringIO(),
            env={},
            is_tty=False,
        )
        self.assertEqual(rc_no_bus, 0)
        self.assertEqual(recorded, [["busctl", "--user", "list", "--no-legend"]])
        self.assertEqual(cli.load_state(self.paths)["last_notified"], {})

        # 3. Active OR (activatable) org.freedesktop.Notifications -> dispatches and records state
        busctl_outputs = (
            (
                "active",
                "org.freedesktop.Notifications 1234 mako user :1.5 user@1000.service - -\n",
            ),
            (
                "activatable",
                "org.freedesktop.Notifications - - - (activatable) - - -\n",
            ),
            ("empty_stdout_fail_open", ""),
        )
        for label, bus_out in busctl_outputs:
            with self.subTest(busctl=label):
                self.paths.notify_state_path.unlink(missing_ok=True)
                recorded.clear()

                def run_present(cmd, _out=bus_out, **_kwargs):
                    recorded.append(list(cmd))
                    if cmd[0] == "busctl":
                        return fake_completed(cmd, 0, stdout=_out)
                    return fake_completed(cmd, 0)

                rc = cli.main(
                    ["background-check"],
                    paths=self.paths,
                    machine="x86_64",
                    urlopen=urlopen_36,
                    run_cmd=run_present,
                    which=which_with_busctl,
                    out=io.StringIO(),
                    env={},
                    is_tty=False,
                )
                self.assertEqual(rc, 0)
                self.assertEqual([c[0] for c in recorded], ["busctl", "systemd-run"])
                self.assertEqual(cli.load_state(self.paths)["last_notified"], {"app": "2.36.0"})

        # 4. busctl absent OR raises OSError / TimeoutExpired -> fails open cleanly
        for label, which_fn, exc in (
            ("missing_busctl", lambda n: f"/usr/bin/{n}" if n in {"notify-send", "systemd-run"} else None, None),
            ("busctl_oserror", which_with_busctl, OSError("exec failed")),
            ("busctl_timeout", which_with_busctl, subprocess.TimeoutExpired(["busctl"], 5)),
        ):
            with self.subTest(fail_open=label):
                recorded.clear()

                def run_fail_open(cmd, _exc=exc, **_kwargs):
                    recorded.append(list(cmd))
                    if cmd[0] == "busctl" and _exc is not None:
                        raise _exc
                    return fake_completed(cmd, 0)

                ok = cli.dispatch_update_notification(
                    {"app": "2.36.0"},
                    self.paths,
                    run_cmd=run_fail_open,
                    which=which_fn,
                )
                self.assertTrue(ok)
                self.assertEqual(recorded[-1][0], "systemd-run")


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

        # Missing notify-send (FileNotFoundError) exits 0 without launching terminal
        def missing_notify(_cmd, **_kw):
            raise FileNotFoundError("notify-send")

        rc_missing = cli.cmd_notify_wait(
            "app",
            "Update",
            "Body",
            "antigravity",
            self.paths,
            run_cmd=missing_notify,
            which=which_ptyxis,
            popen=fake_popen,
        )
        self.assertEqual(rc_missing, 0)
        self.assertEqual(spawned, [])

    def test_notify_wait_rejects_non_positive_timeout_and_passes_double_dash(self) -> None:
        recorded: list[list[str]] = []

        for bad_timeout in (0, -5, True, False):
            with self.subTest(timeout=bad_timeout), self.assertRaises(cli.UpdaterError):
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
        flags, payload = self._split_systemd_run(recorded_runs[1])
        self.assertIn("--user", flags)
        self.assertIn("--collect", flags)
        self.assertEqual(payload[:2], ["/usr/bin/alacritty", "-e"])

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

        # Partial config (single key present) keeps default for the omitted key
        self.paths.config_path.write_text('{"auto_update": true}\n', encoding="utf-8")
        err_partial = io.StringIO()
        loaded_partial = cli.load_config(self.paths, err=err_partial)
        self.assertEqual(loaded_partial, {"timer_enabled": True, "auto_update": True})
        self.assertEqual(err_partial.getvalue(), "")

    def test_auto_update_swaps_atomically_when_not_running(self) -> None:
        self._seed_installed("app", "2.35.0")
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        routes, _ = hub_routes("2.36.0")
        urlopen, _ = make_router(routes)

        recorded_cmds: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded_cmds.append(list(cmd))
            return fake_completed(cmd, 0)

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
        routes, dl_url = hub_routes("2.36.0")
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
        routes, _ = hub_routes("2.36.0")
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
        app_routes, hub_dl = hub_routes("2.36.0")
        ide_r, ide_dl = ide_routes("2.9.0")
        ide_api = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        all_routes = {**app_routes, **ide_r}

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

        assert self.mock_refresh_desktop_caches is not None
        self.mock_refresh_desktop_caches.reset_mock()
        with mock.patch.object(cli, "report_legacy_rpms") as mock_report_rpms:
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
        self.assertEqual(self.mock_refresh_desktop_caches.call_count, 1)
        mock_report_rpms.assert_called_once()
        self.assertEqual(mock_report_rpms.call_args[0][0], ["app", "ide"])


if __name__ == "__main__":
    unittest.main()
