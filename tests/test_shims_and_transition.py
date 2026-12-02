"""Offline unit and subprocess tests for shell shims and transition scripts."""

from __future__ import annotations

import json
import shutil
import stat
import unittest
from pathlib import Path

if __package__:
    from .support import (
        INSTALL_SH,
        README_MD,
        UNINSTALL_SH,
        ShimTestCase,
        write_release_dir,
        write_stub_cli,
    )
else:
    from support import (
        INSTALL_SH,
        README_MD,
        UNINSTALL_SH,
        ShimTestCase,
        write_release_dir,
        write_stub_cli,
    )


class TestInstallShim(ShimTestCase):
    def test_local_sibling_bootstrap_and_flag_forwarding(self) -> None:
        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(INSTALL_SH, clone_dir / "install.sh")
        write_stub_cli(clone_dir / "antigravity-update", "local-sibling")

        args = [
            "--mode",
            "app",
            "--user",
            "-y",
            "--url",
            "https://example.com/Antigravity IDE.tar.gz",
            "--no-timer",
        ]
        res = self.run_shim(clone_dir / "install.sh", args)
        self.assertEqual(res.returncode, 0, res.stderr)

        installed = self.home / ".local" / "bin" / "antigravity-update"
        self.assertTrue(installed.is_file())
        self.assertEqual(stat.S_IMODE(installed.stat().st_mode), 0o755)

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "local-sibling")
        self.assertEqual(recorded["argv"], ["install", *args])
        self.assertEqual(Path(recorded["executable"]).resolve(), installed.resolve())

    def test_remote_download_verifies_sha256_and_installs(self) -> None:
        release_dir = self.root / "release"
        write_release_dir(release_dir, tag="remote-release")

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "ide", "-y"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": release_dir.as_uri()},
        )
        self.assertEqual(res.returncode, 0, res.stderr)

        installed = self.home / ".local" / "bin" / "antigravity-update"
        self.assertTrue(installed.is_file())
        self.assertEqual(stat.S_IMODE(installed.stat().st_mode), 0o755)

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "remote-release")
        self.assertEqual(recorded["argv"], ["install", "--mode", "ide", "-y"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_help_flags_exit_zero_without_writing_or_downloading(self) -> None:
        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                res = self.run_shim(
                    INSTALL_SH,
                    [flag],
                    {"ANTIGRAVITY_RELEASE_BASE_URL": "file:///nonexistent/release"},
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn("--mode", res.stdout)
                self.assertIn("--dry-run", res.stdout)
                self.assertIn("--no-timer", res.stdout)
                self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
                self.assertFalse(self.record.exists())

    def test_dry_run_local_sibling_does_not_write_local_bin(self) -> None:
        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(INSTALL_SH, clone_dir / "install.sh")
        write_stub_cli(clone_dir / "antigravity-update", "local-dry-run")

        res = self.run_shim(clone_dir / "install.sh", ["--dry-run", "--mode", "app"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "local-dry-run")
        self.assertEqual(recorded["argv"], ["install", "--dry-run", "--mode", "app"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_dry_run_remote_download_does_not_write_local_bin_and_cleans_tmp(self) -> None:
        release_dir = self.root / "release"
        write_release_dir(release_dir, tag="remote-dry-run")

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "ide", "--dry-run"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": release_dir.as_uri()},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "remote-dry-run")
        self.assertEqual(recorded["argv"], ["install", "--mode", "ide", "--dry-run"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_install_defaults_to_project_repo(self) -> None:
        self.assertIn("snaplyze/antigravity-fedora", INSTALL_SH.read_text(encoding="utf-8"))

    def test_mismatched_sha256_fails_without_executing_or_installing(self) -> None:
        release_dir = self.root / "bad-sha"
        write_release_dir(release_dir, tag="bad", corrupt_sha=True)

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "app"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": release_dir.as_uri()},
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("SHA-256", res.stderr)
        self.assertFalse(self.record.exists())
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_missing_sha256_entry_fails(self) -> None:
        release_dir = self.root / "missing-entry"
        write_release_dir(release_dir, tag="missing", omit_entry=True)

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "app"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": release_dir.as_uri()},
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("SHA256SUMS", res.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_missing_python3_fails_clearly(self) -> None:
        empty_path = self.root / "empty-path"
        empty_path.mkdir()

        res = self.run_shim(INSTALL_SH, ["--mode", "app"], {"PATH": str(empty_path)})
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("python3", res.stderr)


class TestUninstallShim(ShimTestCase):
    def test_installed_local_bin_takes_precedence_and_forwards_flags(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        write_stub_cli(local_bin / "antigravity-update", "installed-local")

        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, clone_dir / "uninstall.sh")
        write_stub_cli(clone_dir / "antigravity-update", "sibling")

        flag_sets = [
            ["--app", "--user"],
            ["--ide", "--dry-run", "-y"],
            ["--both", "--self"],
            ["--agent"],
        ]
        for flags in flag_sets:
            with self.subTest(flags=flags):
                if self.record.exists():
                    self.record.unlink()
                res = self.run_shim(clone_dir / "uninstall.sh", flags)
                self.assertEqual(res.returncode, 0, res.stderr)
                recorded = json.loads(self.record.read_text(encoding="utf-8"))
                self.assertEqual(recorded["tag"], "installed-local")
                self.assertEqual(recorded["argv"], ["uninstall", *flags])

    def test_falls_back_to_local_sibling(self) -> None:
        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, clone_dir / "uninstall.sh")
        write_stub_cli(clone_dir / "antigravity-update", "sibling")

        res = self.run_shim(clone_dir / "uninstall.sh", ["--ide", "-y"])
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "sibling")
        self.assertEqual(recorded["argv"], ["uninstall", "--ide", "-y"])

    def test_falls_back_to_verified_remote_download_without_persisting(self) -> None:
        release_dir = self.root / "release"
        write_release_dir(release_dir, tag="remote-uninstall")

        standalone_dir = self.root / "standalone"
        standalone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, standalone_dir / "uninstall.sh")

        res = self.run_shim(
            standalone_dir / "uninstall.sh",
            ["--both", "-y"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": release_dir.as_uri()},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "remote-uninstall")
        self.assertEqual(recorded["argv"], ["uninstall", "--both", "-y"])
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_help_flags_exit_zero_without_invoking_cli(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        write_stub_cli(local_bin / "antigravity-update", "should-not-run")

        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                res = self.run_shim(UNINSTALL_SH, [flag])
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn("--app", res.stdout)
                self.assertIn("--self", res.stdout)
                self.assertFalse(self.record.exists())

    def test_corrupted_sha256_on_fallback_download_fails(self) -> None:
        release_dir = self.root / "bad-release"
        write_release_dir(release_dir, tag="bad", corrupt_sha=True)

        standalone_dir = self.root / "standalone"
        standalone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, standalone_dir / "uninstall.sh")

        res = self.run_shim(
            standalone_dir / "uninstall.sh",
            ["--app"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": release_dir.as_uri()},
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("SHA-256", res.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])


class TestReadme(unittest.TestCase):
    def test_readme_documents_install_and_force_reinstall(self) -> None:
        readme = README_MD.read_text(encoding="utf-8")

        self.assertIn("install.sh", readme)
        self.assertIn("antigravity-update", readme)
        self.assertIn("--force", readme)
        self.assertNotIn("RPM Build (Deprecated)", readme)
        self.assertNotIn("build.sh", readme)
        self.assertNotIn("build-ide.sh", readme)


if __name__ == "__main__":
    unittest.main()
