"""Offline unit and subprocess tests for shell shims and transition scripts."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "install.sh"
UNINSTALL_SH = REPO_ROOT / "uninstall.sh"
README_MD = REPO_ROOT / "README.md"
BASH_BIN = shutil.which("bash") or "/bin/bash"


def _write_stub_cli(path: Path, tag: str) -> None:
    """Write an executable stub antigravity-update that records invocations as JSON."""
    script = f"""#!{sys.executable}
import json
import os
import sys

record_path = os.environ["STUB_RECORD_PATH"]
payload = {{"tag": {tag!r}, "argv": sys.argv[1:], "executable": os.path.abspath(__file__)}}
with open(record_path, "w", encoding="utf-8") as fh:
    json.dump(payload, fh)
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def _write_release_dir(release_dir: Path, tag: str = "remote", corrupt_sha: bool = False, omit_entry: bool = False) -> Path:
    """Create a local release directory with stub antigravity-update and SHA256SUMS."""
    release_dir.mkdir(parents=True, exist_ok=True)
    cli_path = release_dir / "antigravity-update"
    _write_stub_cli(cli_path, tag)
    digest = hashlib.sha256(cli_path.read_bytes()).hexdigest()
    if corrupt_sha:
        digest = "0" * 64

    lines = [
        f"{'a' * 64}  README.md",
        f"{'b' * 64}  LICENSE",
    ]
    if not omit_entry:
        lines.append(f"{digest}  antigravity-update")
    (release_dir / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cli_path


class _ShimTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.tmpdir = self.root / "tmp"
        self.tmpdir.mkdir()
        self.record = self.root / "record.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_shim(
        self,
        script: Path,
        args: list[str],
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        clean_path = os.pathsep.join(
            entry
            for entry in os.environ.get("PATH", "/usr/bin:/bin").split(os.pathsep)
            if entry and not (Path(entry) / "antigravity-update").exists()
        )
        env = {
            "HOME": str(self.home),
            "TMPDIR": str(self.tmpdir),
            "PATH": clean_path,
            "STUB_RECORD_PATH": str(self.record),
        }
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [BASH_BIN, str(script), *args],
            env=env,
            capture_output=True,
            text=True,
        )


class TestInstallShim(_ShimTestCase):
    def test_local_sibling_bootstrap_and_flag_forwarding(self) -> None:
        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(INSTALL_SH, clone_dir / "install.sh")
        _write_stub_cli(clone_dir / "antigravity-update", "local-sibling")

        args = [
            "--mode",
            "app",
            "--user",
            "-y",
            "--url",
            "https://example.com/Antigravity IDE.tar.gz",
            "--no-timer",
        ]
        res = self._run_shim(clone_dir / "install.sh", args)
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
        _write_release_dir(release_dir, tag="remote-release")

        res = self._run_shim(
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
                res = self._run_shim(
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
        _write_stub_cli(clone_dir / "antigravity-update", "local-dry-run")

        res = self._run_shim(clone_dir / "install.sh", ["--dry-run", "--mode", "app"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "local-dry-run")
        self.assertEqual(recorded["argv"], ["install", "--dry-run", "--mode", "app"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_dry_run_remote_download_does_not_write_local_bin_and_cleans_tmp(self) -> None:
        release_dir = self.root / "release"
        _write_release_dir(release_dir, tag="remote-dry-run")

        res = self._run_shim(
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
        _write_release_dir(release_dir, tag="bad", corrupt_sha=True)

        res = self._run_shim(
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
        _write_release_dir(release_dir, tag="missing", omit_entry=True)

        res = self._run_shim(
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

        res = self._run_shim(INSTALL_SH, ["--mode", "app"], {"PATH": str(empty_path)})
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("python3", res.stderr)


class TestUninstallShim(_ShimTestCase):
    def test_installed_local_bin_takes_precedence_and_forwards_flags(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        _write_stub_cli(local_bin / "antigravity-update", "installed-local")

        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, clone_dir / "uninstall.sh")
        _write_stub_cli(clone_dir / "antigravity-update", "sibling")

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
                res = self._run_shim(clone_dir / "uninstall.sh", flags)
                self.assertEqual(res.returncode, 0, res.stderr)
                recorded = json.loads(self.record.read_text(encoding="utf-8"))
                self.assertEqual(recorded["tag"], "installed-local")
                self.assertEqual(recorded["argv"], ["uninstall", *flags])

    def test_falls_back_to_local_sibling(self) -> None:
        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, clone_dir / "uninstall.sh")
        _write_stub_cli(clone_dir / "antigravity-update", "sibling")

        res = self._run_shim(clone_dir / "uninstall.sh", ["--ide", "-y"])
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "sibling")
        self.assertEqual(recorded["argv"], ["uninstall", "--ide", "-y"])

    def test_falls_back_to_verified_remote_download_without_persisting(self) -> None:
        release_dir = self.root / "release"
        _write_release_dir(release_dir, tag="remote-uninstall")

        standalone_dir = self.root / "standalone"
        standalone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, standalone_dir / "uninstall.sh")

        res = self._run_shim(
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
        _write_stub_cli(local_bin / "antigravity-update", "should-not-run")

        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                res = self._run_shim(UNINSTALL_SH, [flag])
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn("--app", res.stdout)
                self.assertIn("--self", res.stdout)
                self.assertFalse(self.record.exists())

    def test_corrupted_sha256_on_fallback_download_fails(self) -> None:
        release_dir = self.root / "bad-release"
        _write_release_dir(release_dir, tag="bad", corrupt_sha=True)

        standalone_dir = self.root / "standalone"
        standalone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, standalone_dir / "uninstall.sh")

        res = self._run_shim(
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
