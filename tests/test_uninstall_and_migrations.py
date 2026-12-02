"""Unit tests for uninstall and legacy migration flows in antigravity-update."""

from __future__ import annotations

import hashlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

if __package__:
    from .support import (
        FAKE_PNG,
        BaseUpdaterTestCase,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        fake_completed,
        make_router,
    )
else:
    from support import (
        FAKE_PNG,
        BaseUpdaterTestCase,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        fake_completed,
        make_router,
    )


class BaseMigrationTestCase(BaseUpdaterTestCase):
    isolate_rpm = False

    def _seed_variant(self, key: str, version: str = "2.36.0") -> None:
        variant = cli.VARIANTS[key]
        ver_dir = self.paths.versions_dir(key) / version
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / "version.txt").write_text(f"{version}\n", encoding="utf-8")
        bin_file = ver_dir / variant.binary_name
        bin_file.write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(bin_file, 0o755)
        cli.atomic_symlink(Path("versions") / version, self.paths.current_link(key))
        cli.atomic_symlink(self.paths.current_link(key) / variant.binary_name, self.paths.bin_link(key))
        cli.atomic_write_bytes(self.paths.icon_path(key), FAKE_PNG, mode=0o644)
        self.paths.applications_dir.mkdir(parents=True, exist_ok=True)
        self.paths.desktop_path(key).write_text(
            f"[Desktop Entry]\nName={variant.pretty_name}\nExec={self.paths.bin_link(key)}\n",
            encoding="utf-8",
        )

    def _seed_legacy_opt(self, key: str, *, include_desktop: bool = True) -> None:
        variant = cli.VARIANTS[key]
        opt_dir = self.paths.legacy_opt_dirs(key)[0]
        opt_dir.mkdir(parents=True, exist_ok=True)
        (opt_dir / variant.binary_name).write_text("#!/bin/sh\n", encoding="utf-8")
        (self.sys_bin / variant.binary_name).write_text("#!/bin/sh\n", encoding="utf-8")
        if include_desktop:
            (self.sys_apps / f"{variant.short_name}.desktop").write_text(
                f"[Desktop Entry]\nExec=/opt/{opt_dir.name}/{variant.binary_name}\n",
                encoding="utf-8",
            )


class TestUninstallCLIAndTargets(BaseMigrationTestCase):
    def test_app_agent_ide_and_both_flags(self) -> None:
        self._seed_variant("app")
        self._seed_variant("ide")

        recorded: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        # --agent removes only app
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.main(
                ["uninstall", "--agent"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertFalse(self.paths.variant_root("app").exists())
        self.assertFalse(self.paths.bin_link("app").is_symlink())
        self.assertFalse(self.paths.desktop_path("app").exists())
        self.assertTrue(self.paths.variant_root("ide").is_dir())
        self.assertEqual([c for c in recorded if c[0] != "rpm"], [])
        self.assertEqual(len(recorded), 1)

        # --ide removes ide
        recorded.clear()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_ide = cli.main(
                ["uninstall", "--ide"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc_ide, 0)
        self.assertFalse(self.paths.variant_root("ide").exists())
        self.assertEqual([c for c in recorded if c[0] != "rpm"], [])
        self.assertEqual(len(recorded), 1)

        # Re-seed both and remove with --both
        recorded.clear()
        self._seed_variant("app")
        self._seed_variant("ide")
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_both = cli.main(
                ["uninstall", "--both"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc_both, 0)
        self.assertFalse(self.paths.variant_root("app").exists())
        self.assertFalse(self.paths.variant_root("ide").exists())
        self.assertEqual([c for c in recorded if c[0] != "rpm"], [])
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0], ["rpm", "-q", "--qf", "%{NAME}\n", "--", "antigravity2", "antigravity2-ide"])

    def test_interactive_menu_choices_and_invalid_input(self) -> None:
        no_rpm = lambda cmd, **_kw: fake_completed(cmd, 1)

        # Choice 1 -> App only
        self._seed_variant("app")
        self._seed_variant("ide")
        out1 = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc1 = cli.main(
                ["uninstall"],
                paths=self.paths,
                is_tty=True,
                input_fn=lambda _p: "1",
                run_cmd=no_rpm,
                out=out1,
                env={},
            )
        self.assertEqual(rc1, 0)
        self.assertFalse(self.paths.variant_root("app").exists())
        self.assertTrue(self.paths.variant_root("ide").is_dir())
        menu_text = out1.getvalue()
        self.assertIn("1) Antigravity 2.0", menu_text)
        self.assertIn("2) Antigravity IDE", menu_text)
        self.assertIn("3) Both", menu_text)
        self.assertNotIn("(Hub)", menu_text)

        # Choice 2 -> IDE only
        self._seed_variant("app")
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc2 = cli.main(
                ["uninstall"],
                paths=self.paths,
                is_tty=True,
                input_fn=lambda _p: "2",
                run_cmd=no_rpm,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc2, 0)
        self.assertFalse(self.paths.variant_root("ide").exists())
        self.assertTrue(self.paths.variant_root("app").is_dir())

        # Choice 3 -> Both
        self._seed_variant("ide")
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc3 = cli.main(
                ["uninstall"],
                paths=self.paths,
                is_tty=True,
                input_fn=lambda _p: "3",
                run_cmd=no_rpm,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc3, 0)
        self.assertFalse(self.paths.variant_root("app").exists())
        self.assertFalse(self.paths.variant_root("ide").exists())

        # Invalid choice
        err = io.StringIO()
        rc_bad = cli.main(
            ["uninstall"],
            paths=self.paths,
            is_tty=True,
            input_fn=lambda _p: "9",
            run_cmd=no_rpm,
            out=io.StringIO(),
            err=err,
            env={},
        )
        self.assertEqual(rc_bad, 1)
        self.assertIn("Invalid selection", err.getvalue())

    def test_non_tty_without_flag_errors_and_empty_uninstall_succeeds(self) -> None:
        err = io.StringIO()
        rc_err = cli.main(
            ["uninstall"],
            paths=self.paths,
            env={},
            is_tty=False,
            out=io.StringIO(),
            err=err,
        )
        self.assertEqual(rc_err, 1)
        self.assertIn("--app/--agent", err.getvalue())

        recorded: list[list[str]] = []
        out = io.StringIO()
        rc_empty = cli.main(
            ["uninstall", "--both"],
            paths=self.paths,
            is_tty=False,
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
            out=out,
            env={},
        )
        self.assertEqual(rc_empty, 0)
        self.assertEqual([c for c in recorded if c[0] != "rpm"], [])
        self.assertEqual(len(recorded), 1)
        self.assertIn("No installed Antigravity files found", out.getvalue())

    def test_uninstall_dry_run_and_running_process_warning_without_kill(self) -> None:
        self._seed_variant("app")
        pdir = self.proc_root / "777"
        pdir.mkdir()
        os.symlink(str(self.paths.variant_root("app") / "versions" / "2.36.0" / "antigravity"), pdir / "exe")

        out = io.StringIO()
        with mock.patch.object(os, "kill") as mock_kill:
            rc = cli.main(
                ["uninstall", "--app", "--dry-run"],
                paths=self.paths,
                is_tty=False,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
                out=out,
                env={},
            )
        self.assertEqual(rc, 0)
        mock_kill.assert_not_called()
        self.assertIn("777", out.getvalue())
        self.assertIn("[dry-run]", out.getvalue())
        self.assertTrue(self.paths.variant_root("app").is_dir())
        self.assertFalse(self.paths.lock_path.exists())


class TestSudoSafetyAndLegacyPreservation(BaseMigrationTestCase):
    def test_user_flag_skips_opt_and_legacy_desktops_and_config_are_preserved(self) -> None:
        self._seed_variant("app")
        self._seed_legacy_opt("app")

        # User & system *-legacy.desktop + v1.x system desktop + ~/.config/Antigravity
        user_legacy = self.paths.applications_dir / "antigravity-legacy.desktop"
        user_legacy.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/bin\n", encoding="utf-8")
        sys_legacy = self.sys_apps / "antigravity-legacy.desktop"
        sys_legacy.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/bin\n", encoding="utf-8")
        sys_ide_legacy = self.sys_apps / "antigravity-ide-legacy.desktop"
        sys_ide_legacy.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/ide\n", encoding="utf-8")
        config_file = self.home / ".config" / "Antigravity" / "settings.json"
        config_file.parent.mkdir(parents=True)
        config_file.write_text('{"theme":"dark"}\n', encoding="utf-8")

        recorded: list[list[str]] = []
        out = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.main(
                ["uninstall", "--app", "--user"],
                paths=self.paths,
                is_tty=True,
                run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
                out=out,
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertEqual(recorded, [])
        self.assertNotIn("sudo", out.getvalue())
        self.assertTrue(self.paths.legacy_opt_dirs("app")[0].is_dir())
        self.assertTrue(user_legacy.is_file())
        self.assertTrue(sys_legacy.is_file())
        self.assertTrue(sys_ide_legacy.is_file())
        self.assertTrue(config_file.is_file())

    def test_v1_system_and_user_desktop_with_legacy_marker_not_removed(self) -> None:
        self._seed_legacy_opt("app", include_desktop=False)
        v1_sys = self.sys_apps / "antigravity.desktop"
        v1_sys.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/antigravity\n", encoding="utf-8")
        sys_legacy = self.sys_apps / "antigravity-legacy.desktop"
        sys_legacy.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/antigravity\n", encoding="utf-8")

        self.paths.applications_dir.mkdir(parents=True, exist_ok=True)
        v1_user = self.paths.desktop_path("app")
        v1_user.write_text("[Desktop Entry]\nExec=/usr/share/antigravity/antigravity\n", encoding="utf-8")

        found = cli.find_legacy_system_paths(["app"], self.paths)
        self.assertNotIn(v1_sys, found)
        self.assertNotIn(sys_legacy, found)
        self.assertIn(self.paths.legacy_opt_dirs("app")[0], found)

        with mock.patch.object(cli, "_refresh_desktop_caches"):
            cli.uninstall_variants(["app"], self.paths, user_only=True, is_tty=False, out=io.StringIO())
        self.assertTrue(v1_user.is_file())

    def test_legacy_opt_non_tty_never_runs_sudo_even_with_yes(self) -> None:
        self._seed_legacy_opt("app")
        recorded: list[list[str]] = []

        for extra_flags in ([], ["-y"]):
            recorded.clear()
            out = io.StringIO()
            rc = cli.main(
                ["uninstall", "--app", *extra_flags],
                paths=self.paths,
                is_tty=False,
                run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
                out=out,
                env={},
            )
            self.assertEqual(rc, 0)
            self.assertEqual([c for c in recorded if c[0] != "rpm"], [])
            text = out.getvalue()
            self.assertIn("sudo rm -rf --", text)
            self.assertIn("sudo update-desktop-database", text)

    def test_legacy_opt_interactive_decline_accept_and_failure(self) -> None:
        self._seed_legacy_opt("app")
        recorded: list[list[str]] = []

        # Decline
        rc_no = cli.main(
            ["uninstall", "--app"],
            paths=self.paths,
            is_tty=True,
            input_fn=lambda _p: "n",
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
            out=io.StringIO(),
            env={},
        )
        self.assertEqual(rc_no, 0)
        self.assertEqual([c for c in recorded if c[0] != "rpm"], [])

        # Accept -> exact argv list invoked
        recorded.clear()
        rc_yes = cli.main(
            ["uninstall", "--app"],
            paths=self.paths,
            is_tty=True,
            input_fn=lambda _p: "y",
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
            out=io.StringIO(),
            env={},
        )
        self.assertEqual(rc_yes, 0)
        sudo_calls = [c for c in recorded if c[0] != "rpm"]
        self.assertEqual(len(sudo_calls), 2)
        self.assertEqual(sudo_calls[0][:4], ["sudo", "rm", "-rf", "--"])
        self.assertIn(str(self.paths.legacy_opt_dirs("app")[0]), sudo_calls[0])
        self.assertEqual(sudo_calls[1], ["sudo", "update-desktop-database", str(self.sys_apps)])

        # Non-zero sudo exit fails cleanly with exit 1
        err = io.StringIO()
        rc_fail = cli.main(
            ["uninstall", "--app", "-y"],
            paths=self.paths,
            is_tty=True,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
            out=io.StringIO(),
            err=err,
            env={},
        )
        self.assertEqual(rc_fail, 1)
        self.assertIn("Legacy system cleanup failed", err.getvalue())

        # Missing sudo binary fails cleanly with exit 1
        err_missing = io.StringIO()

        def raise_fnf(_cmd, **_kw):
            raise FileNotFoundError("sudo")

        rc_fnf = cli.main(
            ["uninstall", "--app", "-y"],
            paths=self.paths,
            is_tty=True,
            run_cmd=raise_fnf,
            out=io.StringIO(),
            err=err_missing,
            env={},
        )
        self.assertEqual(rc_fnf, 1)
        self.assertIn("sudo", err_missing.getvalue())

    def test_shared_system_pixmap_preserved_until_last_opt_variant(self) -> None:
        self._seed_legacy_opt("app")
        self._seed_legacy_opt("ide")
        sys_pixmap = self.sys_pixmaps / "antigravity.png"
        sys_pixmap.write_bytes(FAKE_PNG)

        # Removing only app while ide /opt still exists preserves shared pixmap
        found_app_only = cli.find_legacy_system_paths(["app"], self.paths)
        self.assertNotIn(sys_pixmap, found_app_only)

        # Removing both includes shared pixmap
        found_both = cli.find_legacy_system_paths(["app", "ide"], self.paths)
        self.assertIn(sys_pixmap, found_both)


class TestStateCleanupAndSelfPurge(BaseMigrationTestCase):
    def test_state_preserved_when_other_variant_remains_and_cleaned_on_last(self) -> None:
        self._seed_variant("app")
        self._seed_variant("ide")
        self.paths.cli_bin_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.cli_bin_path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        no_rpm = lambda cmd, **_kw: fake_completed(cmd, 1)

        # Remove app only -> state_dir and shared data root remain
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc1 = cli.main(
                ["uninstall", "--app"],
                paths=self.paths,
                is_tty=False,
                run_cmd=no_rpm,
                out=io.StringIO(),
                env={},
            )
        self.assertEqual(rc1, 0)
        self.assertTrue(self.paths.state_dir.is_dir())
        self.assertTrue(self.paths.app_data_root.is_dir())

        # Remove last remaining variant (ide) -> state_dir and empty data root removed,
        # cli_bin_path kept by default and printed
        out = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc2 = cli.main(
                ["uninstall", "--ide"],
                paths=self.paths,
                is_tty=False,
                run_cmd=no_rpm,
                out=out,
                env={},
            )
        self.assertEqual(rc2, 0)
        self.assertFalse(self.paths.state_dir.exists())
        self.assertFalse(self.paths.app_data_root.exists())
        self.assertTrue(self.paths.cli_bin_path.is_file())
        self.assertIn(str(self.paths.cli_bin_path), out.getvalue())

    def test_uninstall_last_variant_removes_state_dir_via_file_lock_exit(self) -> None:
        self._seed_variant("app")
        cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})
        fake_run = lambda cmd, **_kw: fake_completed(cmd, 0)

        observed_exit: list[tuple[bool, bool, bool]] = []
        real_exit = cli.FileLock.__exit__

        def spy_exit(lock_self, exc_type, exc, tb):
            # Inside __exit__ before releasing lock: state.json is already gone, update.lock still exists,
            # and remove_on_exit is enabled so FileLock.__exit__ cleans update.lock and state_dir atomically.
            observed_exit.append(
                (
                    lock_self.remove_on_exit,
                    self.paths.notify_state_path.exists(),
                    self.paths.lock_path.exists(),
                )
            )
            return real_exit(lock_self, exc_type, exc, tb)

        with mock.patch.object(cli.FileLock, "__exit__", spy_exit), mock.patch.object(
            cli, "_refresh_desktop_caches"
        ):
            rc = cli.main(
                ["uninstall", "--app", "--user"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                err=io.StringIO(),
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertEqual(observed_exit, [(True, False, True)])
        self.assertFalse(self.paths.lock_path.exists())
        self.assertFalse(self.paths.state_dir.exists())

        # Concurrent lock holder blocks uninstall cleanly without modifying files
        self._seed_variant("app")
        cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})
        err = io.StringIO()
        with cli.FileLock(self.paths.lock_path):
            rc_locked = cli.main(
                ["uninstall", "--app", "--user"],
                paths=self.paths,
                is_tty=False,
                run_cmd=fake_run,
                out=io.StringIO(),
                err=err,
                env={},
            )
        self.assertEqual(rc_locked, 1)
        self.assertIn("holds", err.getvalue())
        self.assertTrue(self.paths.variant_root("app").is_dir())
        self.assertTrue(self.paths.notify_state_path.is_file())

    def test_self_and_purge_flags_and_dry_run(self) -> None:
        no_rpm = lambda cmd, **_kw: fake_completed(cmd, 1)
        app_settings = self.home / ".config" / "Antigravity" / "settings.json"
        app_settings.parent.mkdir(parents=True, exist_ok=True)
        app_settings.write_text('{"theme":"dark"}\n', encoding="utf-8")

        for flag in ("--self", "--purge"):
            self._seed_variant("app")
            self.paths.cli_bin_path.parent.mkdir(parents=True, exist_ok=True)
            self.paths.cli_bin_path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})

            # Dry-run leaves cli_bin_path and updater config intact
            out_dry = io.StringIO()
            rc_dry = cli.main(
                ["uninstall", "--app", flag, "--dry-run"],
                paths=self.paths,
                is_tty=False,
                run_cmd=no_rpm,
                out=out_dry,
                env={},
            )
            self.assertEqual(rc_dry, 0)
            self.assertTrue(self.paths.cli_bin_path.is_file())
            self.assertTrue(self.paths.config_path.is_file())
            self.assertIn(str(self.paths.config_path), out_dry.getvalue())

            # Real run removes cli_bin_path and updater config, keeping ~/.config/Antigravity/
            with mock.patch.object(cli, "_refresh_desktop_caches"):
                rc = cli.main(
                    ["uninstall", "--app", flag],
                    paths=self.paths,
                    is_tty=False,
                    run_cmd=no_rpm,
                    out=io.StringIO(),
                    env={},
                )
            self.assertEqual(rc, 0)
            self.assertFalse(self.paths.cli_bin_path.exists())
            self.assertFalse(self.paths.config_path.exists())
            self.assertFalse(self.paths.config_dir.exists())
            self.assertTrue(app_settings.is_file())

        # --self/--purge help text documents updater config removal and preserving ~/.config/Antigravity/
        parser = cli.build_parser()
        subparsers_action = next(
            a for a in parser._actions if isinstance(a, cli.argparse._SubParsersAction)
        )
        uninstall_help = " ".join(subparsers_action.choices["uninstall"].format_help().split())
        self.assertIn("updater config", uninstall_help)
        self.assertIn("~/.config/Antigravity/", uninstall_help)

    def test_kept_cli_note_omitted_when_cli_bin_missing(self) -> None:
        self._seed_variant("app")
        self.assertFalse(self.paths.cli_bin_path.exists())
        no_rpm = lambda cmd, **_kw: fake_completed(cmd, 1)

        out = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.main(
                ["uninstall", "--app"],
                paths=self.paths,
                is_tty=False,
                run_cmd=no_rpm,
                out=out,
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertNotIn("was kept. Pass --self or --purge", out.getvalue())

        out_empty = io.StringIO()
        rc_empty = cli.main(
            ["uninstall", "--both"],
            paths=self.paths,
            is_tty=False,
            run_cmd=no_rpm,
            out=out_empty,
            env={},
        )
        self.assertEqual(rc_empty, 0)
        self.assertNotIn("was kept", out_empty.getvalue())

    def test_self_and_purge_rejected_when_other_variant_remains_without_mutating(self) -> None:
        self._seed_variant("app")
        self._seed_variant("ide")
        self.paths.cli_bin_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.cli_bin_path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})
        self.paths.service_unit_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.service_unit_path.write_text(cli.render_service_unit(), encoding="utf-8")
        self.paths.timer_unit_path.write_text(cli.render_timer_unit(), encoding="utf-8")

        recorded: list[list[str]] = []

        def fail_if_called(cmd, **_kw):
            recorded.append(list(cmd))
            return fake_completed(cmd, 0)

        for argv in (
            ["uninstall", "--app", "--self"],
            ["uninstall", "--app", "--purge"],
            ["uninstall", "--app", "--self", "--dry-run"],
        ):
            with self.subTest(argv=argv):
                err = io.StringIO()
                rc = cli.main(
                    argv,
                    paths=self.paths,
                    is_tty=False,
                    run_cmd=fail_if_called,
                    out=io.StringIO(),
                    err=err,
                    env={},
                )
                self.assertEqual(rc, 1)
                self.assertIn("--both --self", err.getvalue())
                self.assertEqual(recorded, [])
                self.assertTrue(self.paths.variant_root("app").is_dir())
                self.assertTrue(self.paths.variant_root("ide").is_dir())
                self.assertTrue(self.paths.cli_bin_path.is_file())
                self.assertTrue(self.paths.config_path.is_file())
                self.assertTrue(self.paths.timer_unit_path.is_file())
                self.assertTrue(self.paths.notify_state_path.is_file())

    def test_empty_staging_from_failed_install_does_not_block_teardown_or_purge(self) -> None:
        self._seed_variant("app")
        # Simulate a failed IDE install that left empty staging/ and a stale stage-* dir.
        ide_staging = self.paths.staging_dir("ide")
        (ide_staging / "stage-leftover").mkdir(parents=True)
        self.paths.cli_bin_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.cli_bin_path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})
        self.paths.service_unit_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.service_unit_path.write_text(cli.render_service_unit(), encoding="utf-8")
        self.paths.timer_unit_path.write_text(cli.render_timer_unit(), encoding="utf-8")

        self.assertFalse(cli._has_installed_variant("ide", self.paths))
        self.assertFalse(cli._has_any_installed_variant(self.paths, exclude=["app"]))

        recorded: list[list[str]] = []
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.main(
                ["uninstall", "--app", "--purge", "--user"],
                paths=self.paths,
                is_tty=False,
                run_cmd=lambda cmd, **_kw: recorded.append(list(cmd)) or fake_completed(cmd, 0),
                out=io.StringIO(),
                err=io.StringIO(),
                env={},
            )
        self.assertEqual(rc, 0)
        self.assertFalse(self.paths.app_data_root.exists())
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.notify_state_path.exists())
        self.assertFalse(self.paths.state_dir.exists())
        self.assertFalse(self.paths.cli_bin_path.exists())
        self.assertFalse(self.paths.config_path.exists())
        self.assertFalse(self.paths.config_dir.exists())
        self.assertIn(["systemctl", "--user", "stop", "antigravity-notify.service"], recorded)

    def test_sudo_failure_completes_local_teardown_and_returns_one(self) -> None:
        self._seed_variant("app")
        self._seed_legacy_opt("app")
        self.paths.cli_bin_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.cli_bin_path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        cli.save_config(self.paths, {"timer_enabled": True, "auto_update": True})
        cli.save_state(self.paths, {"last_notified": {"app": "2.36.0"}})
        self.paths.service_unit_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.service_unit_path.write_text(cli.render_service_unit(), encoding="utf-8")
        self.paths.timer_unit_path.write_text(cli.render_timer_unit(), encoding="utf-8")
        app_settings = self.home / ".config" / "Antigravity" / "settings.json"
        app_settings.parent.mkdir(parents=True, exist_ok=True)
        app_settings.write_text('{"keep":true}\n', encoding="utf-8")

        recorded: list[list[str]] = []

        def fake_run(cmd, **_kw):
            recorded.append(list(cmd))
            if cmd[0] == "sudo":
                return fake_completed(cmd, 1, stderr="sudo auth failed")
            if cmd[0] == "rpm":
                return fake_completed(cmd, 1)
            return fake_completed(cmd, 0)

        err = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.main(
                ["uninstall", "--app", "--purge", "--yes"],
                paths=self.paths,
                is_tty=True,
                run_cmd=fake_run,
                out=io.StringIO(),
                err=err,
                env={},
            )
        self.assertEqual(rc, 1)
        self.assertIn("Legacy system cleanup failed", err.getvalue())
        # All local artifacts were cleanly torn down despite sudo failure
        self.assertFalse(self.paths.app_data_root.exists())
        self.assertFalse(self.paths.timer_unit_path.exists())
        self.assertFalse(self.paths.service_unit_path.exists())
        self.assertFalse(self.paths.notify_state_path.exists())
        self.assertFalse(self.paths.lock_path.exists())
        self.assertFalse(self.paths.state_dir.exists())
        self.assertFalse(self.paths.cli_bin_path.exists())
        self.assertFalse(self.paths.config_path.exists())
        self.assertFalse(self.paths.config_dir.exists())
        self.assertTrue(app_settings.is_file())
        self.assertIn(["systemctl", "--user", "stop", "antigravity-notify.service"], recorded)

    def test_atomic_and_rpm_owned_paths_excluded_from_sudo_rm(self) -> None:
        # 1. Fedora Atomic + legacy RPM owning /usr desktop & pixmap, writable /opt unowned
        self.ostree_booted.write_text("", encoding="utf-8")
        self._seed_legacy_opt("app")
        sys_pixmap = self.sys_pixmaps / "antigravity.png"
        sys_pixmap.write_bytes(FAKE_PNG)
        sys_desktop = self.sys_apps / "antigravity.desktop"
        opt_dir = self.paths.legacy_opt_dirs("app")[0]
        sys_bin = self.sys_bin / "antigravity"

        recorded: list[list[str]] = []

        def atomic_rpm_run(cmd, **_kw):
            recorded.append(list(cmd))
            if cmd[:2] == ["rpm", "-q"]:
                return fake_completed(cmd, 0, stdout="antigravity2\n")
            if cmd[:2] == ["rpm", "-qf"]:
                target = cmd[-1]
                if target in (str(sys_desktop), str(sys_pixmap)):
                    return fake_completed(cmd, 0, stdout="antigravity2\n")
                return fake_completed(cmd, 1)
            return fake_completed(cmd, 0)

        out_atomic = io.StringIO()
        rc_atomic = cli.main(
            ["uninstall", "--app", "-y"],
            paths=self.paths,
            is_tty=True,
            run_cmd=atomic_rpm_run,
            out=out_atomic,
            env={},
        )
        self.assertEqual(rc_atomic, 0)
        sudo_calls = [c for c in recorded if c[0] == "sudo"]
        self.assertEqual(len(sudo_calls), 1)
        self.assertEqual(sudo_calls[0][:4], ["sudo", "rm", "-rf", "--"])
        self.assertIn(str(opt_dir), sudo_calls[0])
        self.assertIn(str(sys_bin), sudo_calls[0])
        self.assertNotIn(str(sys_desktop), sudo_calls[0])
        self.assertNotIn(str(sys_pixmap), sudo_calls[0])
        self.assertIn("rpm-ostree uninstall antigravity2", out_atomic.getvalue())

        # 2. Fedora Atomic without RPM binary (FileNotFoundError): read-only sys_apps/sys_pixmaps still skipped
        cli._remove_path(opt_dir)
        cli._remove_path(sys_bin)
        recorded.clear()

        def atomic_no_rpm(cmd, **_kw):
            recorded.append(list(cmd))
            if cmd[0] == "rpm":
                raise FileNotFoundError("rpm")
            return fake_completed(cmd, 0)

        out_ro = io.StringIO()
        rc_ro = cli.main(
            ["uninstall", "--app", "-y"],
            paths=self.paths,
            is_tty=True,
            run_cmd=atomic_no_rpm,
            out=out_ro,
            env={},
        )
        self.assertEqual(rc_ro, 0)
        self.assertFalse(any(c[0] == "sudo" for c in recorded))
        self.assertIn("read-only system path(s) on Fedora Atomic", out_ro.getvalue())
        self.assertIn("rpm-ostree uninstall", out_ro.getvalue())

        # 3. Traditional Fedora with all legacy paths owned by RPM -> zero sudo calls, recommends dnf
        self.ostree_booted.unlink()
        self._seed_legacy_opt("app")
        recorded.clear()

        def trad_all_owned(cmd, **_kw):
            recorded.append(list(cmd))
            if cmd[:2] == ["rpm", "-q"]:
                return fake_completed(cmd, 0, stdout="antigravity2\n")
            if cmd[:2] == ["rpm", "-qf"]:
                return fake_completed(cmd, 0, stdout="antigravity2\n")
            return fake_completed(cmd, 0)

        out_trad = io.StringIO()
        rc_trad = cli.main(
            ["uninstall", "--app", "-y"],
            paths=self.paths,
            is_tty=True,
            run_cmd=trad_all_owned,
            out=out_trad,
            env={},
        )
        self.assertEqual(rc_trad, 0)
        self.assertFalse(any(c[0] == "sudo" for c in recorded))
        self.assertIn("sudo dnf remove antigravity2", out_trad.getvalue())

        # 4. rpm -qf returning rc=0 with non-package text or empty stdout is NOT treated as RPM-owned
        recorded.clear()
        out_unowned = io.StringIO()
        rc_unowned = cli.main(
            ["uninstall", "--app", "-y"],
            paths=self.paths,
            is_tty=True,
            run_cmd=lambda cmd, **_kw: recorded.append(list(cmd))
            or fake_completed(cmd, 0, stdout="file is not owned by any package\n"),
            out=out_unowned,
            env={},
        )
        self.assertEqual(rc_unowned, 0)
        self.assertTrue(any(c[:4] == ["sudo", "rm", "-rf", "--"] for c in recorded))


class TestOptMigrationDuringInstall(BaseMigrationTestCase):
    def _hub_router(self, version: str = "2.36.0"):
        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": version, "execution_id": "42"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/{version}-42/linux-x64/Antigravity.tar.gz"
        return make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

    def test_fresh_install_with_opt_non_tty_interactive_and_sudo_failure(self) -> None:
        self._seed_legacy_opt("app")
        urlopen, _ = self._hub_router()
        recorded: list[list[str]] = []

        def fake_run_non_tty(cmd, **_kw):
            recorded.append(list(cmd))
            if cmd[0] == "rpm":
                return fake_completed(cmd, 1)
            return fake_completed(cmd, 0)

        # Non-TTY completes install and prints sudo command without running sudo
        out = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=fake_run_non_tty,
                out=out,
            )
        self.assertEqual(rc, 0)
        self.assertTrue(self.paths.current_link("app").is_symlink())
        self.assertFalse(any(c[0] == "sudo" for c in recorded))
        text = out.getvalue()
        self.assertIn("~/.local", text)
        self.assertIn("~/.config/", text)
        self.assertIn("sudo rm -rf --", text)

        # Interactive confirmation runs sudo; if sudo fails, install still returns 0 with warning
        sudo_calls: list[list[str]] = []

        def fake_run_sudo_fail(cmd, **_kw):
            if cmd[0] == "rpm":
                return fake_completed(cmd, 1)
            sudo_calls.append(list(cmd))
            return fake_completed(cmd, 1)

        out_fail = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc_fail = cli.install_or_update_variant(
                "app",
                self.paths,
                force=True,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=True,
                input_fn=lambda _p: "y",
                run_cmd=fake_run_sudo_fail,
                out=out_fail,
            )
        self.assertEqual(rc_fail, 0)
        self.assertEqual(len(sudo_calls), 1)
        self.assertEqual(sudo_calls[0][:4], ["sudo", "rm", "-rf", "--"])
        self.assertIn("Warning:", out_fail.getvalue())

    def test_dry_run_reports_opt_without_running_sudo(self) -> None:
        self._seed_legacy_opt("app")
        urlopen, _ = self._hub_router()
        recorded: list[list[str]] = []

        def fake_run(cmd, **_kw):
            recorded.append(list(cmd))
            return fake_completed(cmd, 1)

        out = io.StringIO()
        rc = cli.install_or_update_variant(
            "app",
            self.paths,
            dry_run=True,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=True,
            run_cmd=fake_run,
            out=out,
        )
        self.assertEqual(rc, 0)
        self.assertFalse(any(c[0] == "sudo" for c in recorded))
        self.assertIn("sudo rm -rf --", out.getvalue())
        self.assertIn("[dry-run]", out.getvalue())


class TestRPMAndOSDetection(BaseMigrationTestCase):
    def test_traditional_fedora_vs_atomic_and_absent_rpm(self) -> None:
        # Traditional Fedora (ostree_booted_path does not exist)
        out_trad = io.StringIO()
        detected = cli.report_legacy_rpm(
            "app",
            self.paths,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 0, stdout="antigravity2-2.0\n"),
            out=out_trad,
        )
        self.assertTrue(detected)
        self.assertIn("sudo dnf remove antigravity2", out_trad.getvalue())

        # Fedora Atomic (ostree_booted_path exists)
        self.ostree_booted.write_text("", encoding="utf-8")
        out_atomic = io.StringIO()
        detected_ide = cli.report_legacy_rpm(
            "ide",
            self.paths,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 0, stdout="antigravity2-ide-2.0\n"),
            out=out_atomic,
        )
        self.assertTrue(detected_ide)
        self.assertIn("rpm-ostree uninstall antigravity2-ide", out_atomic.getvalue())

        # RPM not installed (rc=1)
        out_none = io.StringIO()
        self.assertFalse(
            cli.report_legacy_rpm(
                "app",
                self.paths,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
                out=out_none,
            )
        )
        self.assertEqual(out_none.getvalue(), "")

        # Missing rpm binary (FileNotFoundError)
        def raise_fnf(_cmd, **_kw):
            raise FileNotFoundError("rpm")

        out_fnf = io.StringIO()
        self.assertFalse(cli.report_legacy_rpm("app", self.paths, run_cmd=raise_fnf, out=out_fnf))
        self.assertEqual(out_fnf.getvalue(), "")

    def test_batched_rpm_query_avoids_prefix_collision_and_batches_update_all(self) -> None:
        # 1. Partial rc=1 with only antigravity2-ide installed must NOT match antigravity2
        calls: list[list[str]] = []

        def only_ide_run(cmd, **_kw):
            calls.append(list(cmd))
            return fake_completed(
                cmd,
                1,
                stdout="package antigravity2 is not installed\nantigravity2-ide\n",
            )

        detected = cli.detect_installed_rpms(["app", "ide"], self.paths, run_cmd=only_ide_run)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], ["rpm", "-q", "--qf", "%{NAME}\n", "--", "antigravity2", "antigravity2-ide"])
        self.assertIsNone(detected["app"])
        self.assertEqual(detected["ide"], ("antigravity2-ide", "sudo dnf remove antigravity2-ide"))

        # 2. Localized missing message + only antigravity2 installed
        calls.clear()

        def only_app_localized(cmd, **_kw):
            calls.append(list(cmd))
            return fake_completed(
                cmd,
                1,
                stdout="antigravity2\nпакет antigravity2-ide не установлен\n",
            )

        detected_app = cli.detect_installed_rpms(["app", "ide"], self.paths, run_cmd=only_app_localized)
        self.assertEqual(len(calls), 1)
        self.assertEqual(detected_app["app"], ("antigravity2", "sudo dnf remove antigravity2"))
        self.assertIsNone(detected_app["ide"])

        # 3. update --mode all refreshes desktop caches ONCE and calls rpm -q ONCE
        self._seed_variant("app", "2.35.0")
        self._seed_variant("ide", "2.8.0")
        hub_tar = build_hub_tarball()
        ide_tar = build_ide_tarball()
        ide_sha = hashlib.sha256(ide_tar).hexdigest()
        hub_dl = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-11/linux-x64/Antigravity.tar.gz"
        ide_dl = "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity%20IDE.tar.gz"
        ide_api = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (json.dumps({"version": "2.36.0", "execution_id": "11"}).encode(), None),
                hub_dl: (hub_tar, {"Content-Length": str(len(hub_tar))}),
                cli.IDE_RELEASES_URL: (json.dumps({"version": "2.9.0"}).encode(), None),
                ide_api: (json.dumps({"sha256hash": ide_sha, "url": ide_dl}).encode(), None),
                ide_dl: (ide_tar, {"Content-Length": str(len(ide_tar))}),
            }
        )

        rpm_calls: list[list[str]] = []

        def track_rpm(cmd, **_kw):
            rpm_calls.append(list(cmd))
            return fake_completed(cmd, 1)

        with mock.patch.object(cli, "_refresh_desktop_caches") as mock_refresh:
            rc = cli.main(
                ["update", "--mode", "all"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=track_rpm,
                out=io.StringIO(),
                err=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        self.assertEqual(mock_refresh.call_count, 1)
        self.assertEqual(
            rpm_calls,
            [["rpm", "-q", "--qf", "%{NAME}\n", "--", "antigravity2", "antigravity2-ide"]],
        )

        # Up-to-date update --mode all makes 0 desktop cache refreshes and still 1 batched rpm -q
        rpm_calls.clear()
        with mock.patch.object(cli, "_refresh_desktop_caches") as mock_refresh_noop:
            rc_noop = cli.main(
                ["update", "--mode", "all"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=track_rpm,
                out=io.StringIO(),
                err=io.StringIO(),
            )
        self.assertEqual(rc_noop, 0)
        self.assertEqual(mock_refresh_noop.call_count, 0)
        self.assertEqual(
            rpm_calls,
            [["rpm", "-q", "--qf", "%{NAME}\n", "--", "antigravity2", "antigravity2-ide"]],
        )

        # Partial failure in update --mode all (app updates, ide fails) STILL refreshes caches once
        self._seed_variant("app", "2.35.0")
        self._seed_variant("ide", "2.8.0")
        urlopen_partial, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (json.dumps({"version": "2.36.0", "execution_id": "11"}).encode(), None),
                hub_dl: (hub_tar, {"Content-Length": str(len(hub_tar))}),
                cli.IDE_RELEASES_URL: (b"{bad-json", None),
            }
        )
        rpm_calls.clear()
        with mock.patch.object(cli, "_refresh_desktop_caches") as mock_refresh_partial:
            rc_partial = cli.main(
                ["update", "--mode", "all"],
                paths=self.paths,
                machine="x86_64",
                urlopen=urlopen_partial,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=track_rpm,
                out=io.StringIO(),
                err=io.StringIO(),
            )
        self.assertEqual(rc_partial, 1)
        self.assertEqual(mock_refresh_partial.call_count, 1)
        self.assertEqual(rpm_calls, [["rpm", "-q", "--qf", "%{NAME}\n", "--", "antigravity2"]])


class TestLegacyUserUpgradeAndPixmapMigration(BaseMigrationTestCase):
    def test_upgrade_from_legacy_user_dir_and_pixmap_cleans_up(self) -> None:
        legacy_dir = self.paths.legacy_user_dirs("app")[0]
        legacy_dir.mkdir(parents=True)
        (legacy_dir / "version.txt").write_text("2.35.0\n", encoding="utf-8")
        self.paths.pixmaps_dir.mkdir(parents=True)
        old_pixmap = self.paths.pixmaps_dir / "antigravity.png"
        old_pixmap.write_bytes(FAKE_PNG)

        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "7"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-7/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        # Dry-run leaves legacy dir and pixmap intact
        rc_dry = cli.install_or_update_variant(
            "app",
            self.paths,
            dry_run=True,
            machine="x86_64",
            urlopen=urlopen,
            disk_usage=self.ok_disk,
            env={},
            is_tty=False,
            run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
            out=io.StringIO(),
        )
        self.assertEqual(rc_dry, 0)
        self.assertTrue(legacy_dir.is_dir())
        self.assertTrue(old_pixmap.is_file())

        # Real upgrade extracts hicolor icon, removes old pixmap + empty pixmaps/, removes legacy dir
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
                out=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        self.assertTrue(self.paths.icon_path("app").is_file())
        self.assertFalse(old_pixmap.exists())
        self.assertFalse(self.paths.pixmaps_dir.exists())
        self.assertFalse(legacy_dir.exists())

    def test_active_pid_in_legacy_user_dir_protects_it_from_cleanup(self) -> None:
        legacy_dir = self.paths.legacy_user_dirs("app")[0]
        legacy_dir.mkdir(parents=True)
        (legacy_dir / "version.txt").write_text("2.35.0\n", encoding="utf-8")
        (legacy_dir / "antigravity").write_text("#!/bin/sh\n", encoding="utf-8")

        pdir = self.proc_root / "606"
        pdir.mkdir(parents=True)
        os.symlink(f"{legacy_dir / 'antigravity'} (deleted)", pdir / "exe")

        tarball = build_hub_tarball()
        rel_json = json.dumps({"version": "2.36.0", "execution_id": "8"}).encode()
        dl_url = f"{cli.HUB_DOWNLOAD_BASE}/2.36.0-8/linux-x64/Antigravity.tar.gz"
        urlopen, _ = make_router(
            {
                cli.HUB_RELEASES_URL: (rel_json, None),
                dl_url: (tarball, {"Content-Length": str(len(tarball))}),
            }
        )

        out = io.StringIO()
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.install_or_update_variant(
                "app",
                self.paths,
                assume_yes=True,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=True,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
                out=out,
            )
        self.assertEqual(rc, 0)
        self.assertEqual(cli.get_installed_version("app", self.paths)[0], "2.36.0")
        self.assertTrue(legacy_dir.is_dir())
        self.assertIn(str(legacy_dir), out.getvalue())

        # Once the process exits, legacy_dir is cleaned up normally
        (pdir / "exe").unlink()
        pdir.rmdir()
        removed = cli._cleanup_legacy_user_dirs("app", self.paths)
        self.assertEqual(removed, [legacy_dir])
        self.assertFalse(legacy_dir.exists())

    def test_up_to_date_legacy_user_migrates_pixmap_and_preserves_shared_for_other_variant(self) -> None:
        # App is already up to date in legacy user dir, without hicolor icon yet
        legacy_app = self.paths.legacy_user_dirs("app")[0]
        legacy_app.mkdir(parents=True)
        (legacy_app / "version.txt").write_text("2.36.0\n", encoding="utf-8")

        # IDE also has an unmigrated legacy user dir without hicolor icon
        legacy_ide = self.paths.legacy_user_dirs("ide")[0]
        legacy_ide.mkdir(parents=True)
        (legacy_ide / "version.txt").write_text("2.8.0\n", encoding="utf-8")

        self.paths.pixmaps_dir.mkdir(parents=True)
        shared_pixmap = self.paths.pixmaps_dir / "antigravity.png"
        shared_pixmap.write_bytes(FAKE_PNG)

        rel_json = json.dumps({"version": "2.36.0", "execution_id": "1"}).encode()
        urlopen, _ = make_router({cli.HUB_RELEASES_URL: (rel_json, None)})

        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.install_or_update_variant(
                "app",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
                out=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        # App got its hicolor icon, but shared pixmap is preserved because IDE still needs it
        self.assertEqual(self.paths.icon_path("app").read_bytes(), FAKE_PNG)
        self.assertTrue(shared_pixmap.is_file())

        # Once IDE gets its hicolor icon, migrating removes shared pixmap and empty pixmaps/
        cli.atomic_write_bytes(self.paths.icon_path("ide"), FAKE_PNG, mode=0o644)
        with mock.patch.object(cli, "_refresh_desktop_caches"):
            migrated = cli.migrate_legacy_user_pixmap("app", self.paths, out=io.StringIO())
        self.assertTrue(migrated)
        self.assertFalse(shared_pixmap.exists())
        self.assertFalse(self.paths.pixmaps_dir.exists())

    def test_up_to_date_legacy_user_ide_updates_desktop_icon_and_skips_v1_marker(self) -> None:
        legacy_ide = self.paths.legacy_user_dirs("ide")[0]
        legacy_ide.mkdir(parents=True)
        (legacy_ide / "version.txt").write_text("2.9.0\n", encoding="utf-8")

        self.paths.pixmaps_dir.mkdir(parents=True)
        shared_pixmap = self.paths.pixmaps_dir / "antigravity.png"
        shared_pixmap.write_bytes(FAKE_PNG)

        self.paths.applications_dir.mkdir(parents=True, exist_ok=True)
        ide_desktop = self.paths.desktop_path("ide")
        ide_desktop.write_text(
            "[Desktop Entry]\n"
            "Name=Antigravity IDE\n"
            f"Exec={self.paths.bin_link('ide')} %F\n"
            "Icon=antigravity\n"
            "\n"
            "[Desktop Action new-empty-window]\n"
            "Name=New Empty Window\n"
            "Icon=antigravity\n",
            encoding="utf-8",
        )

        ide_rel = json.dumps({"version": "2.9.0", "execution_id": "1"}).encode()
        ide_api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
        ide_api = json.dumps(
            {
                "sha256hash": "a" * 64,
                "url": "https://storage.googleapis.com/antigravity-public/ide/2.9.0/linux-x64/Antigravity%20IDE.tar.gz",
            }
        ).encode()
        urlopen, _ = make_router(
            {
                cli.IDE_RELEASES_URL: (ide_rel, None),
                ide_api_url: (ide_api, None),
            }
        )

        with mock.patch.object(cli, "_refresh_desktop_caches") as mock_refresh:
            rc = cli.install_or_update_variant(
                "ide",
                self.paths,
                machine="x86_64",
                urlopen=urlopen,
                disk_usage=self.ok_disk,
                env={},
                is_tty=False,
                run_cmd=lambda cmd, **_kw: fake_completed(cmd, 1),
                out=io.StringIO(),
            )
        self.assertEqual(rc, 0)
        self.assertEqual(self.paths.icon_path("ide").read_bytes(), FAKE_PNG)
        self.assertFalse(shared_pixmap.exists())
        updated_desktop = ide_desktop.read_text(encoding="utf-8")
        self.assertNotIn("Icon=antigravity\n", updated_desktop)
        self.assertEqual(updated_desktop.count("Icon=antigravity-ide\n"), 2)
        mock_refresh.assert_called_once()

        # v1.x legacy desktop with LEGACY_MARKER is never modified
        ide_desktop.write_text(
            "[Desktop Entry]\n"
            "Exec=/usr/share/antigravity/antigravity-ide\n"
            "Icon=antigravity\n",
            encoding="utf-8",
        )
        self.assertFalse(cli._update_legacy_desktop_icon("ide", self.paths))
        self.assertIn("Icon=antigravity\n", ide_desktop.read_text(encoding="utf-8"))

    def test_v1_url_handler_and_system_pixmap_preserved(self) -> None:
        self._seed_legacy_opt("app")
        url_handler = self.sys_apps / "antigravity-url-handler.desktop"
        url_handler.write_text(
            "[Desktop Entry]\nExec=/usr/share/antigravity/antigravity --open-url %U\n",
            encoding="utf-8",
        )
        sys_pixmap = self.sys_pixmaps / "antigravity.png"
        sys_pixmap.write_bytes(FAKE_PNG)
        self.legacy_v1_dir.mkdir()

        found = cli.find_legacy_system_paths(["app"], self.paths)
        self.assertNotIn(url_handler, found)
        self.assertNotIn(sys_pixmap, found)

        # Without v1.x markers, both legacy system files are included in cleanup
        url_handler.write_text(
            "[Desktop Entry]\nExec=/opt/antigravity-Linux/antigravity --open-url %U\n",
            encoding="utf-8",
        )
        self.legacy_v1_dir.rmdir()
        found_without_v1 = cli.find_legacy_system_paths(["app"], self.paths)
        self.assertIn(url_handler, found_without_v1)
        self.assertIn(sys_pixmap, found_without_v1)

    def test_main_uninstall_removes_lock_even_when_legacy_cleanup_fails(self) -> None:
        self._seed_variant("app")
        self._seed_legacy_opt("app")

        def fail_sudo(cmd: list[str], **_kwargs: object) -> mock.Mock:
            return mock.Mock(returncode=1, stdout="", stderr="sudo failed")

        with mock.patch.object(cli, "_refresh_desktop_caches"):
            rc = cli.main(
                ["uninstall", "--app", "--yes"],
                paths=self.paths,
                env={},
                is_tty=True,
                run_cmd=fail_sudo,
                out=io.StringIO(),
                err=io.StringIO(),
            )
        self.assertEqual(rc, 1)
        self.assertFalse(self.paths.lock_path.exists())
        self.assertFalse(self.paths.state_dir.exists())


if __name__ == "__main__":
    unittest.main()
