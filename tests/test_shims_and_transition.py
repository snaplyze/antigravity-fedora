"""Offline unit and subprocess tests for shell shims and transition scripts."""

from __future__ import annotations

import os
import re
import stat
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

if __package__:
    from .support import (
        INSTALL_SH,
        README_MD,
        README_RU_MD,
        REPO_ROOT,
        UNINSTALL_SH,
        ShimTestCase,
        render_cli_help,
        write_python_stub_cli,
        write_release_dir,
        write_stub_cli,
    )
else:
    from support import (
        INSTALL_SH,
        README_MD,
        README_RU_MD,
        REPO_ROOT,
        UNINSTALL_SH,
        ShimTestCase,
        render_cli_help,
        write_python_stub_cli,
        write_release_dir,
        write_stub_cli,
    )

HTTPS_RELEASE_BASE = "https://releases.example.test/v1.2.3"
USER_FLAG_HELP = "Only remove user-local files (skip legacy /opt and system paths)"
_HELP_OPTION_LINE_RE = re.compile(
    r"^\s{2}(-[A-Za-z]|--[a-z0-9-]+)(?:\s*,\s*(-[A-Za-z]|--[a-z0-9-]+))?"
)


def _extract_help_options(help_text: str) -> set[str]:
    options: set[str] = set()
    for line in help_text.splitlines():
        match = _HELP_OPTION_LINE_RE.match(line)
        if match:
            options.add(match.group(1))
            if match.group(2):
                options.add(match.group(2))
    return options


def _assert_strict_curl_flags(tc: unittest.TestCase, call: dict[str, object]) -> None:
    argv = call["argv"]
    urls = call["urls"]
    assert isinstance(argv, list) and isinstance(urls, list)
    tc.assertIn("-fsSL", argv)
    tc.assertIn("--globoff", argv)
    tc.assertIn("--tlsv1.2", argv)
    tc.assertIn("--", argv)
    for flag, expected in (
        ("--proto", "=https"),
        ("--proto-redir", "=https"),
        ("--connect-timeout", "15"),
        ("--max-time", "120"),
        ("--max-filesize", "10485760"),
    ):
        tc.assertIn(flag, argv)
        idx = argv.index(flag)
        tc.assertLess(idx + 1, len(argv))
        tc.assertEqual(argv[idx + 1], expected)

    sep_idx = argv.index("--")
    for idx, token in enumerate(argv):
        if token in ("-o", "--output"):
            tc.assertLess(idx, sep_idx, f"{token} must appear before '--' in {argv!r}")
    after_sep = argv[sep_idx + 1 :]
    tc.assertTrue(after_sep, f"Expected URLs strictly after '--' in {argv!r}")
    tc.assertEqual(after_sep, urls, f"All URLs must appear strictly after '--' in {argv!r}")


class TestInstallShim(ShimTestCase):
    def test_local_sibling_bootstrap_and_flag_forwarding(self) -> None:
        clone_dir = self.make_clone_dir(INSTALL_SH, "local-sibling")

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
        self.assertEqual(
            [p.name for p in (self.home / ".local" / "bin").iterdir()],
            ["antigravity-update"],
        )

        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "local-sibling")
        self.assertEqual(recorded["argv"], ["install", *args])
        self.assertEqual(Path(recorded["executable"]).resolve(), installed.resolve())

    def test_remote_download_verifies_sha256_and_installs(self) -> None:
        release_dir = self.root / "release"
        write_release_dir(release_dir, tag="remote-release")
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "ide", "-y"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": f"{HTTPS_RELEASE_BASE}/"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)

        installed = self.home / ".local" / "bin" / "antigravity-update"
        self.assertTrue(installed.is_file())
        self.assertEqual(stat.S_IMODE(installed.stat().st_mode), 0o755)
        self.assertEqual(
            [p.name for p in (self.home / ".local" / "bin").iterdir()],
            ["antigravity-update"],
        )

        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "remote-release")
        self.assertEqual(recorded["argv"], ["install", "--mode", "ide", "-y"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

        calls = self.read_curl_calls()
        self.assertEqual(len(calls), 1)
        _assert_strict_curl_flags(self, calls[0])
        self.assertIn("--fail-early", calls[0]["argv"])
        self.assertEqual(
            calls[0]["urls"],
            [
                f"{HTTPS_RELEASE_BASE}/antigravity-update",
                f"{HTTPS_RELEASE_BASE}/SHA256SUMS",
            ],
        )

    def test_help_flags_exit_zero_without_writing_or_downloading(self) -> None:
        self.install_mock_curl(None)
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
                self.assertIn("--force", res.stdout)
                self.assertIn("--defer-if-running", res.stdout)
                self.assertIn("--no-timer", res.stdout)
                self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
                self.assertFalse(self.record.exists())
                self.assertEqual(self.read_curl_calls(), [])

    def test_help_parity_with_cli_install(self) -> None:
        res = self.run_shim(INSTALL_SH, ["--help"])
        self.assertEqual(res.returncode, 0, res.stderr)

        shim_opts = _extract_help_options(res.stdout)
        cli_opts = _extract_help_options(render_cli_help(["install", "--help"]))
        self.assertEqual(shim_opts, cli_opts)
        self.assertIn("--force", shim_opts)
        self.assertIn("--defer-if-running", shim_opts)

    def test_dry_run_local_sibling_does_not_write_local_bin(self) -> None:
        clone_dir = self.make_clone_dir(INSTALL_SH, "local-dry-run")

        res = self.run_shim(clone_dir / "install.sh", ["--dry-run", "--mode", "app"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())

        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "local-dry-run")
        self.assertEqual(recorded["argv"], ["install", "--dry-run", "--mode", "app"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_dry_run_remote_download_does_not_write_local_bin_and_cleans_tmp(self) -> None:
        release_dir = self.root / "release"
        write_release_dir(release_dir, tag="remote-dry-run")
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "ide", "--dry-run"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())

        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "remote-dry-run")
        self.assertEqual(recorded["argv"], ["install", "--mode", "ide", "--dry-run"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_install_defaults_to_project_repo(self) -> None:
        release_dir = self.root / "release-default-repo"
        write_release_dir(release_dir, tag="default-repo")
        standalone = self.copy_standalone_shim(INSTALL_SH)
        self.install_mock_curl(
            release_dir,
            latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
        )

        res = self.run_shim(standalone, ["--mode", "app", "--dry-run"])
        self.assertEqual(res.returncode, 0, res.stderr)

        calls = self.read_curl_calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            calls[0]["urls"],
            ["https://github.com/snaplyze/antigravity-fedora/releases/latest"],
        )
        self.assertEqual(
            calls[1]["urls"],
            [
                "https://github.com/snaplyze/antigravity-fedora/releases/download/v1.2.3/antigravity-update",
                "https://github.com/snaplyze/antigravity-fedora/releases/download/v1.2.3/SHA256SUMS",
            ],
        )
        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "default-repo")

    def test_mismatched_sha256_fails_without_executing_or_installing(self) -> None:
        release_dir = self.root / "bad-sha"
        write_release_dir(release_dir, tag="bad", corrupt_sha=True)
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "app"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("SHA-256", res.stderr)
        self.assertFalse(self.record.exists())
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_missing_sha256_entry_fails(self) -> None:
        release_dir = self.root / "missing-entry"
        write_release_dir(release_dir, tag="missing", omit_entry=True)
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "app"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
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

    def test_rejects_non_https_or_malformed_base_url_without_calling_curl(self) -> None:
        bad_urls = (
            "http://releases.example.test/v1.2.3",
            "file:///tmp/release",
            "https://",
            "https:///path",
            "https://?",
            "https://#",
            "https://:443",
            "https://@",
            "https://releases.example.test/v1?q=1",
            "https://releases.example.test/v1#frag",
            "https://releases.example.test/v1 2",
            "https://releases.example.test/v1\x07",
            "https://releases.example.test/v1\n",
            "-o/tmp/pwn",
            "///",
        )
        for bad_url in bad_urls:
            with self.subTest(base_url=bad_url):
                self.install_mock_curl(None)
                res = self.run_shim(
                    INSTALL_SH,
                    ["--mode", "app"],
                    {"ANTIGRAVITY_RELEASE_BASE_URL": bad_url},
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("ANTIGRAVITY_RELEASE_BASE_URL", res.stderr)
                self.assertEqual(self.read_curl_calls(), [])
                self.assertFalse(self.record.exists())

    def test_rejects_invalid_release_repo_without_calling_curl(self) -> None:
        standalone = self.copy_standalone_shim(INSTALL_SH)
        bad_repos = ("../x", "./x", "x/..", "x/.", "a/b/c", "bad repo")
        for bad_repo in bad_repos:
            with self.subTest(repo=bad_repo):
                self.install_mock_curl(None)
                res = self.run_shim(
                    standalone,
                    ["--mode", "app"],
                    {"ANTIGRAVITY_RELEASE_REPO": bad_repo},
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("ANTIGRAVITY_RELEASE_REPO", res.stderr)
                self.assertEqual(self.read_curl_calls(), [])
                self.assertFalse(self.record.exists())

    def test_releases_latest_resolves_tag_and_downloads_in_single_curl_call(self) -> None:
        release_dir = self.root / "release-latest"
        write_release_dir(release_dir, tag="latest-install")
        standalone = self.copy_standalone_shim(INSTALL_SH)

        cases = (
            (
                None,
                "https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
                "https://github.com/snaplyze/antigravity-fedora/releases/latest",
                "https://github.com/snaplyze/antigravity-fedora/releases/download/v1.2.3",
            ),
            (
                "custom-org/custom.repo",
                "https://github.com/Custom-Org/Custom.Repo/releases/tag/v2.0.0/?tab=readme#top",
                "https://github.com/custom-org/custom.repo/releases/latest",
                "https://github.com/Custom-Org/Custom.Repo/releases/download/v2.0.0",
            ),
        )
        for repo, latest_url, expected_latest, expected_base in cases:
            with self.subTest(repo=repo, latest_url=latest_url):
                if self.record.exists():
                    self.record.unlink()
                installed = self.home / ".local" / "bin" / "antigravity-update"
                if installed.exists():
                    installed.unlink()

                self.install_mock_curl(release_dir, latest_url=latest_url)
                extra_env = {"ANTIGRAVITY_RELEASE_REPO": repo} if repo is not None else None
                res = self.run_shim(standalone, ["--mode", "app", "-y"], extra_env)
                self.assertEqual(res.returncode, 0, res.stderr)

                calls = self.read_curl_calls()
                self.assertEqual(len(calls), 2)

                resolve_call, download_call = calls
                _assert_strict_curl_flags(self, resolve_call)
                self.assertEqual(resolve_call["write_out"], "%{url_effective}")
                self.assertEqual(resolve_call["outputs"], ["/dev/null"])
                self.assertEqual(resolve_call["urls"], [expected_latest])

                _assert_strict_curl_flags(self, download_call)
                self.assertIn("--fail-early", download_call["argv"])
                self.assertEqual(
                    download_call["urls"],
                    [
                        f"{expected_base}/antigravity-update",
                        f"{expected_base}/SHA256SUMS",
                    ],
                )

                recorded = self.read_stub_record()
                self.assertEqual(recorded["tag"], "latest-install")
                self.assertEqual(recorded["argv"], ["install", "--mode", "app", "-y"])
                self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_releases_latest_rejects_redirect_without_tag_or_traversal_tag(self) -> None:
        release_dir = self.root / "release-no-tag"
        write_release_dir(release_dir, tag="should-not-run")
        standalone = self.copy_standalone_shim(INSTALL_SH)

        cases = (
            ("https://github.com/snaplyze/antigravity-fedora/releases", False),
            ("https://github.com/snaplyze/antigravity-fedora/releases/tag/..", False),
            ("https://github.com/snaplyze/antigravity-fedora/releases/tag/.", False),
            ("https://evil.example/snaplyze/antigravity-fedora/releases/tag/v1.0.0", False),
            ("https://github.com@evil.example/snaplyze/antigravity-fedora/releases/tag/v1.0.0", False),
            ("https://github.com/../evil/releases/tag/v1.0.0", False),
            ("https://github.com/other/repo/releases/tag/v1.0.0", False),
            ("https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.0.0", True),
        )
        for latest_url, fail_latest in cases:
            with self.subTest(latest_url=latest_url, fail_latest=fail_latest):
                self.install_mock_curl(
                    release_dir, latest_url=latest_url, fail_latest=fail_latest
                )
                res = self.run_shim(standalone, ["--mode", "app", "-y"])
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(len(self.read_curl_calls()), 1)
                self.assertFalse(self.record.exists())
                self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_staging_cleanup_removes_temp_file_on_move_failure(self) -> None:
        clone_dir = self.make_clone_dir(INSTALL_SH, "stage-fail", dirname="clone-stage-fail")

        target_bin_dir = self.home / ".local" / "bin"
        target_cli_dir = target_bin_dir / "antigravity-update"
        target_cli_dir.mkdir(parents=True)

        res = self.run_shim(clone_dir / "install.sh", ["--mode", "app", "-y"])
        self.assertNotEqual(res.returncode, 0)
        self.assertNotEqual(res.returncode, 126, res.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual([p.name for p in target_bin_dir.iterdir()], ["antigravity-update"])
        self.assertEqual(list(target_cli_dir.iterdir()), [])

    def test_url_arg_not_misinterpreted_and_force_forwarded(self) -> None:
        clone_dir = self.make_clone_dir(INSTALL_SH, "arg-parse", dirname="clone-arg-parse")
        cases = (
            (["--mode", "app", "--url", "-h", "--force"], "url-help-and-force"),
            (["--mode", "app", "--url", "--dry-run"], "url-dry-run"),
            (["--mode", "app", "--", "--help"], "after-double-dash"),
        )
        for args, label in cases:
            with self.subTest(case=label, args=args):
                if self.record.exists():
                    self.record.unlink()
                installed = self.home / ".local" / "bin" / "antigravity-update"
                if installed.exists():
                    installed.unlink()
                res = self.run_shim(clone_dir / "install.sh", args)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertTrue(installed.is_file(), f"install.sh must install CLI for {args!r}")
                recorded = self.read_stub_record()
                self.assertEqual(recorded["tag"], "arg-parse")
                self.assertEqual(recorded["argv"], ["install", *args])

    def test_missing_curl_or_sha256sum_fails_clearly(self) -> None:
        for tool in ("curl", "sha256sum"):
            with self.subTest(missing=tool):
                filtered_bin = self.make_path_without(tool, dirname=f"no-{tool}")
                res = self.run_shim(
                    INSTALL_SH,
                    ["--mode", "app"],
                    {
                        "PATH": str(filtered_bin),
                        "ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE,
                    },
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(tool, res.stderr)
                self.assertFalse(self.record.exists())

    def test_non_executable_dry_run_and_same_inode_target_skip_copy(self) -> None:
        # 1. Non-executable sibling CLI under --dry-run falls back to python3
        clone_nonexec = self.root / "clone-nonexec"
        clone_nonexec.mkdir()
        (clone_nonexec / "install.sh").write_text(
            INSTALL_SH.read_text(encoding="utf-8"), encoding="utf-8"
        )
        write_python_stub_cli(clone_nonexec / "antigravity-update", "nonexec-dry", mode=0o644)

        res_dry = self.run_shim(clone_nonexec / "install.sh", ["--dry-run", "--mode", "app"])
        self.assertEqual(res_dry.returncode, 0, res_dry.stderr)
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        recorded_dry = self.read_stub_record()
        self.assertEqual(recorded_dry["tag"], "nonexec-dry")
        self.assertEqual(recorded_dry["argv"], ["install", "--dry-run", "--mode", "app"])

        # 2. SOURCE_CLI -ef TARGET_CLI (hardlink to same inode) skips staging/copy and preserves inode
        self.record.unlink()
        self.install_mock_curl(None)
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        target_cli = local_bin / "antigravity-update"
        write_stub_cli(target_cli, "same-inode")
        orig_ino = target_cli.stat().st_ino

        same_dir = self.root / "same-inode-dir"
        same_dir.mkdir()
        (same_dir / "install.sh").write_text(
            INSTALL_SH.read_text(encoding="utf-8"), encoding="utf-8"
        )
        os.link(target_cli, same_dir / "antigravity-update")

        res_same = self.run_shim(same_dir / "install.sh", ["--mode", "app", "--force"])
        self.assertEqual(res_same.returncode, 0, res_same.stderr)
        self.assertEqual(target_cli.stat().st_ino, orig_ino)
        self.assertEqual(self.read_curl_calls(), [])
        recorded_same = self.read_stub_record()
        self.assertEqual(recorded_same["tag"], "same-inode")
        self.assertEqual(recorded_same["argv"], ["install", "--mode", "app", "--force"])

    def test_untrusted_local_sibling_falls_back_to_verified_download_and_safe_modes_work(self) -> None:
        release_dir = self.root / "release-trusted-fallback"
        write_release_dir(release_dir, tag="verified-remote")

        # 1. World-writable directory (0o1777 and 0o777) rejects planted sibling and downloads verified CLI
        for mode_label, dir_mode in (("sticky_1777", 0o1777), ("world_0777", 0o777)):
            with self.subTest(dir_mode=mode_label):
                if self.record.exists():
                    self.record.unlink()
                untrusted_dir = self.make_clone_dir(
                    INSTALL_SH, "planted-sibling", dirname=f"untrusted-{mode_label}"
                )
                os.chmod(untrusted_dir, dir_mode)
                self.assertTrue(stat.S_IMODE(untrusted_dir.stat().st_mode) & stat.S_IWOTH)
                self.install_mock_curl(
                    release_dir,
                    latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
                )
                res = self.run_shim(untrusted_dir / "install.sh", ["--mode", "app", "--dry-run"])
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(self.read_stub_record()["tag"], "verified-remote")
                self.assertEqual(len(self.read_curl_calls()), 2)

        # 2. Symlinked sibling CLI is rejected and falls back to verified download
        if self.record.exists():
            self.record.unlink()
        sym_dir = self.root / "sym-sibling-install"
        sym_dir.mkdir()
        (sym_dir / "install.sh").write_text(INSTALL_SH.read_text(encoding="utf-8"), encoding="utf-8")
        planted = self.root / "planted-real-cli"
        write_stub_cli(planted, "planted-symlink")
        (sym_dir / "antigravity-update").symlink_to(planted)
        self.install_mock_curl(
            release_dir,
            latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
        )
        res_sym = self.run_shim(sym_dir / "install.sh", ["--mode", "app", "--dry-run"])
        self.assertEqual(res_sym.returncode, 0, res_sym.stderr)
        self.assertEqual(self.read_stub_record()["tag"], "verified-remote")
        self.assertEqual(len(self.read_curl_calls()), 2)

        # 3. World-writable sibling CLI (0o777 / 0o666) inside a 0o755 dir is rejected
        for mode_label, cli_mode in (("cli_0777", 0o777), ("cli_0666", 0o666)):
            with self.subTest(cli_mode=mode_label):
                if self.record.exists():
                    self.record.unlink()
                ww_cli_dir = self.make_clone_dir(
                    INSTALL_SH, "planted-ww-cli", dirname=f"ww-cli-{mode_label}"
                )
                os.chmod(ww_cli_dir, 0o755)
                os.chmod(ww_cli_dir / "antigravity-update", cli_mode)
                self.install_mock_curl(
                    release_dir,
                    latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
                )
                res_ww = self.run_shim(ww_cli_dir / "install.sh", ["--mode", "app", "--dry-run"])
                self.assertEqual(res_ww.returncode, 0, res_ww.stderr)
                self.assertEqual(self.read_stub_record()["tag"], "verified-remote")
                self.assertEqual(len(self.read_curl_calls()), 2)

        # 4. Missing stat on PATH fails closed and falls back to verified download
        if self.record.exists():
            self.record.unlink()
        no_stat_dir = self.make_clone_dir(INSTALL_SH, "planted-no-stat", dirname="no-stat-install")
        os.chmod(no_stat_dir, 0o755)
        self.install_mock_curl(
            release_dir,
            latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
        )
        res_nostat = self.run_shim(
            no_stat_dir / "install.sh",
            ["--mode", "app", "--dry-run"],
            extra_env={"PATH": f"{self.mock_bin}:{self.make_path_without('stat', 'curl')}"},
        )
        self.assertEqual(res_nostat.returncode, 0, res_nostat.stderr)
        self.assertEqual(self.read_stub_record()["tag"], "verified-remote")
        self.assertEqual(len(self.read_curl_calls()), 2)

        # 5. Clean user-owned 0o755 and Fedora UPG 0o775 clone dirs still use local sibling
        for mode_label, dir_mode in (("mode_0755", 0o755), ("mode_0775", 0o775)):
            with self.subTest(trusted_mode=mode_label):
                if self.record.exists():
                    self.record.unlink()
                trusted_dir = self.make_clone_dir(
                    INSTALL_SH, f"trusted-{mode_label}", dirname=f"trusted-{mode_label}"
                )
                os.chmod(trusted_dir, dir_mode)
                self.install_mock_curl(None)
                res_ok = self.run_shim(trusted_dir / "install.sh", ["--mode", "app", "--dry-run"])
                self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
                self.assertEqual(self.read_stub_record()["tag"], f"trusted-{mode_label}")
                self.assertEqual(self.read_curl_calls(), [])


class TestUninstallShim(ShimTestCase):
    def test_installed_local_bin_takes_precedence_and_forwards_flags(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        write_stub_cli(local_bin / "antigravity-update", "installed-local")
        clone_dir = self.make_clone_dir(UNINSTALL_SH, "sibling")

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
                recorded = self.read_stub_record()
                self.assertEqual(recorded["tag"], "installed-local")
                self.assertEqual(recorded["argv"], ["uninstall", *flags])

    def test_falls_back_to_local_sibling(self) -> None:
        clone_dir = self.make_clone_dir(UNINSTALL_SH, "sibling")

        res = self.run_shim(clone_dir / "uninstall.sh", ["--ide", "-y"])
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "sibling")
        self.assertEqual(recorded["argv"], ["uninstall", "--ide", "-y"])

    def test_falls_back_to_verified_remote_download_without_persisting(self) -> None:
        release_dir = self.root / "release"
        write_release_dir(release_dir, tag="remote-uninstall")
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            self.copy_standalone_shim(UNINSTALL_SH),
            ["--both", "-y"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "remote-uninstall")
        self.assertEqual(recorded["argv"], ["uninstall", "--both", "-y"])
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

        calls = self.read_curl_calls()
        self.assertEqual(len(calls), 1)
        _assert_strict_curl_flags(self, calls[0])
        self.assertIn("--fail-early", calls[0]["argv"])

    def test_base_url_override_takes_precedence_over_installed_local_bin_and_sibling(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        write_stub_cli(local_bin / "antigravity-update", "installed-local")
        clone_dir = self.make_clone_dir(UNINSTALL_SH, "sibling")

        release_dir = self.root / "release-override"
        write_release_dir(release_dir, tag="remote-override")
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            clone_dir / "uninstall.sh",
            ["--app", "-y"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": f"{HTTPS_RELEASE_BASE}///"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "remote-override")
        self.assertEqual(recorded["argv"], ["uninstall", "--app", "-y"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

        calls = self.read_curl_calls()
        self.assertEqual(len(calls), 1)
        _assert_strict_curl_flags(self, calls[0])
        self.assertIn("--fail-early", calls[0]["argv"])
        self.assertEqual(
            calls[0]["urls"],
            [
                f"{HTTPS_RELEASE_BASE}/antigravity-update",
                f"{HTTPS_RELEASE_BASE}/SHA256SUMS",
            ],
        )

    def test_help_flags_exit_zero_without_invoking_cli(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        write_stub_cli(local_bin / "antigravity-update", "should-not-run")
        self.install_mock_curl(None)

        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                res = self.run_shim(
                    UNINSTALL_SH,
                    [flag],
                    {"ANTIGRAVITY_RELEASE_BASE_URL": "file:///nonexistent/release"},
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn("--app", res.stdout)
                self.assertIn("--self", res.stdout)
                self.assertIn(USER_FLAG_HELP, res.stdout)
                self.assertFalse(self.record.exists())
                self.assertEqual(self.read_curl_calls(), [])

    def test_help_parity_and_user_flag_text_with_cli_uninstall(self) -> None:
        res = self.run_shim(UNINSTALL_SH, ["--help"])
        self.assertEqual(res.returncode, 0, res.stderr)
        cli_help = render_cli_help(["uninstall", "--help"])

        self.assertEqual(_extract_help_options(res.stdout), _extract_help_options(cli_help))
        for help_text in (res.stdout, cli_help):
            normalized = " ".join(help_text.split())
            self.assertIn(USER_FLAG_HELP, normalized)
            self.assertNotIn("Only remove files under ~/.local", normalized)

    def test_corrupted_sha256_on_fallback_download_fails(self) -> None:
        release_dir = self.root / "bad-release"
        write_release_dir(release_dir, tag="bad", corrupt_sha=True)
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            self.copy_standalone_shim(UNINSTALL_SH),
            ["--app"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("SHA-256", res.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_rejects_non_https_or_malformed_base_url_without_calling_curl(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        write_stub_cli(local_bin / "antigravity-update", "should-not-run")

        bad_urls = (
            "http://releases.example.test/v1.2.3",
            "file:///tmp/release",
            "https://",
            "https:///path",
            "https://?",
            "https://#",
            "https://:443",
            "https://@",
            "https://releases.example.test/v1?q=1",
            "https://releases.example.test/v1#frag",
            "https://releases.example.test/v1 2",
            "https://releases.example.test/v1\x07",
            "https://releases.example.test/v1\n",
            "-o/tmp/pwn",
        )
        for bad_url in bad_urls:
            with self.subTest(base_url=bad_url):
                self.install_mock_curl(None)
                res = self.run_shim(
                    UNINSTALL_SH,
                    ["--app"],
                    {"ANTIGRAVITY_RELEASE_BASE_URL": bad_url},
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("ANTIGRAVITY_RELEASE_BASE_URL", res.stderr)
                self.assertEqual(self.read_curl_calls(), [])
                self.assertFalse(self.record.exists())

    def test_rejects_invalid_release_repo_without_calling_curl(self) -> None:
        standalone = self.copy_standalone_shim(UNINSTALL_SH)
        bad_repos = ("../x", "./x", "x/..", "x/.", "a/b/c", "bad repo")
        for bad_repo in bad_repos:
            with self.subTest(repo=bad_repo):
                self.install_mock_curl(None)
                res = self.run_shim(
                    standalone,
                    ["--app"],
                    {"ANTIGRAVITY_RELEASE_REPO": bad_repo},
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("ANTIGRAVITY_RELEASE_REPO", res.stderr)
                self.assertEqual(self.read_curl_calls(), [])
                self.assertFalse(self.record.exists())

    def test_releases_latest_resolves_tag_and_downloads_in_single_curl_call(self) -> None:
        release_dir = self.root / "release-latest-uninstall"
        write_release_dir(release_dir, tag="latest-uninstall")
        self.install_mock_curl(
            release_dir,
            latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3?foo=1#bar",
        )

        res = self.run_shim(self.copy_standalone_shim(UNINSTALL_SH), ["--both", "-y"])
        self.assertEqual(res.returncode, 0, res.stderr)

        calls = self.read_curl_calls()
        self.assertEqual(len(calls), 2)

        resolve_call, download_call = calls
        _assert_strict_curl_flags(self, resolve_call)
        self.assertEqual(resolve_call["write_out"], "%{url_effective}")
        self.assertEqual(resolve_call["outputs"], ["/dev/null"])
        self.assertEqual(
            resolve_call["urls"],
            ["https://github.com/snaplyze/antigravity-fedora/releases/latest"],
        )

        _assert_strict_curl_flags(self, download_call)
        self.assertIn("--fail-early", download_call["argv"])
        self.assertEqual(
            download_call["urls"],
            [
                "https://github.com/snaplyze/antigravity-fedora/releases/download/v1.2.3/antigravity-update",
                "https://github.com/snaplyze/antigravity-fedora/releases/download/v1.2.3/SHA256SUMS",
            ],
        )

        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "latest-uninstall")
        self.assertEqual(recorded["argv"], ["uninstall", "--both", "-y"])
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_releases_latest_rejects_redirect_without_tag_or_traversal_tag(self) -> None:
        release_dir = self.root / "release-no-tag-uninstall"
        write_release_dir(release_dir, tag="should-not-run")
        standalone = self.copy_standalone_shim(UNINSTALL_SH)

        cases = (
            ("https://github.com/snaplyze/antigravity-fedora/releases", False),
            ("https://github.com/snaplyze/antigravity-fedora/releases/tag/..", False),
            ("https://github.com/snaplyze/antigravity-fedora/releases/tag/.", False),
            ("https://evil.example/snaplyze/antigravity-fedora/releases/tag/v1.0.0", False),
            ("https://github.com@evil.example/snaplyze/antigravity-fedora/releases/tag/v1.0.0", False),
            ("https://github.com/../evil/releases/tag/v1.0.0", False),
            ("https://github.com/other/repo/releases/tag/v1.0.0", False),
            ("https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.0.0", True),
        )
        for latest_url, fail_latest in cases:
            with self.subTest(latest_url=latest_url, fail_latest=fail_latest):
                self.install_mock_curl(
                    release_dir, latest_url=latest_url, fail_latest=fail_latest
                )
                res = self.run_shim(standalone, ["--app", "-y"])
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(len(self.read_curl_calls()), 1)
                self.assertFalse(self.record.exists())
                self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_custom_release_repo_resolves_and_downloads(self) -> None:
        release_dir = self.root / "release-custom-repo"
        write_release_dir(release_dir, tag="custom-repo-uninstall")
        self.install_mock_curl(
            release_dir,
            latest_url="https://github.com/owner/custom-repo/releases/tag/v3.4.5",
        )

        res = self.run_shim(
            self.copy_standalone_shim(UNINSTALL_SH),
            ["--app", "-y"],
            {"ANTIGRAVITY_RELEASE_REPO": "owner/custom-repo"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.read_curl_calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            calls[0]["urls"],
            ["https://github.com/owner/custom-repo/releases/latest"],
        )
        self.assertEqual(
            calls[1]["urls"],
            [
                "https://github.com/owner/custom-repo/releases/download/v3.4.5/antigravity-update",
                "https://github.com/owner/custom-repo/releases/download/v3.4.5/SHA256SUMS",
            ],
        )
        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "custom-repo-uninstall")
        self.assertEqual(recorded["argv"], ["uninstall", "--app", "-y"])

    def test_falls_back_to_cli_on_path_via_command_v(self) -> None:
        extra_bin = self.root / "extra-bin"
        extra_bin.mkdir()
        write_stub_cli(extra_bin / "antigravity-update", "from-path")
        self.install_mock_curl(None)

        res = self.run_shim(
            self.copy_standalone_shim(UNINSTALL_SH),
            ["--ide", "--dry-run"],
            {"PATH": f"{extra_bin}:{self.sysbin}"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.read_curl_calls(), [])
        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "from-path")
        self.assertEqual(recorded["argv"], ["uninstall", "--ide", "--dry-run"])

    def test_missing_required_tools_and_missing_sha256_entry_fail(self) -> None:
        standalone = self.copy_standalone_shim(UNINSTALL_SH)

        for tool in ("python3", "curl", "sha256sum"):
            with self.subTest(missing=tool):
                filtered_bin = self.make_path_without(tool, dirname=f"uninst-no-{tool}")
                res = self.run_shim(
                    standalone,
                    ["--app"],
                    {
                        "PATH": str(filtered_bin),
                        "ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE,
                    },
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(tool, res.stderr)
                self.assertFalse(self.record.exists())

        release_dir = self.root / "uninst-missing-entry"
        write_release_dir(release_dir, tag="missing", omit_entry=True)
        self.install_mock_curl(release_dir)
        res_missing = self.run_shim(
            standalone,
            ["--app"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
        )
        self.assertNotEqual(res_missing.returncode, 0)
        self.assertIn("SHA256SUMS", res_missing.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_non_executable_cli_falls_back_to_python3(self) -> None:
        local_bin = self.home / ".local" / "bin"
        local_bin.mkdir(parents=True)
        write_python_stub_cli(local_bin / "antigravity-update", "nonexec-uninstall", mode=0o644)

        res = self.run_shim(self.copy_standalone_shim(UNINSTALL_SH), ["--both", "--dry-run"])
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = self.read_stub_record()
        self.assertEqual(recorded["tag"], "nonexec-uninstall")
        self.assertEqual(recorded["argv"], ["uninstall", "--both", "--dry-run"])

    def test_untrusted_local_sibling_falls_back_to_verified_download_and_safe_modes_work(self) -> None:
        release_dir = self.root / "release-uninstall-fallback"
        write_release_dir(release_dir, tag="verified-remote-uninstall")

        # 1. World-writable directory (0o1777 and 0o777) ignores planted sibling and downloads verified CLI
        for mode_label, dir_mode in (("sticky_1777", 0o1777), ("world_0777", 0o777)):
            with self.subTest(dir_mode=mode_label):
                if self.record.exists():
                    self.record.unlink()
                untrusted_dir = self.make_clone_dir(
                    UNINSTALL_SH, "planted-sibling", dirname=f"uninst-untrusted-{mode_label}"
                )
                os.chmod(untrusted_dir, dir_mode)
                self.assertTrue(stat.S_IMODE(untrusted_dir.stat().st_mode) & stat.S_IWOTH)
                self.install_mock_curl(
                    release_dir,
                    latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
                )
                res = self.run_shim(untrusted_dir / "uninstall.sh", ["--app", "--dry-run"])
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(self.read_stub_record()["tag"], "verified-remote-uninstall")
                self.assertEqual(len(self.read_curl_calls()), 2)

        # 2. Symlinked sibling CLI is rejected and falls back to verified download
        if self.record.exists():
            self.record.unlink()
        sym_dir = self.root / "sym-sibling-uninstall"
        sym_dir.mkdir()
        (sym_dir / "uninstall.sh").write_text(
            UNINSTALL_SH.read_text(encoding="utf-8"), encoding="utf-8"
        )
        planted = self.root / "planted-uninstall-cli"
        write_stub_cli(planted, "planted-symlink")
        (sym_dir / "antigravity-update").symlink_to(planted)
        self.install_mock_curl(
            release_dir,
            latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
        )
        res_sym = self.run_shim(sym_dir / "uninstall.sh", ["--app", "--dry-run"])
        self.assertEqual(res_sym.returncode, 0, res_sym.stderr)
        self.assertEqual(self.read_stub_record()["tag"], "verified-remote-uninstall")
        self.assertEqual(len(self.read_curl_calls()), 2)

        # 3. World-writable sibling CLI (0o777 / 0o666) inside a 0o755 dir is rejected
        for mode_label, cli_mode in (("cli_0777", 0o777), ("cli_0666", 0o666)):
            with self.subTest(cli_mode=mode_label):
                if self.record.exists():
                    self.record.unlink()
                ww_cli_dir = self.make_clone_dir(
                    UNINSTALL_SH, "planted-ww-cli", dirname=f"uninst-ww-cli-{mode_label}"
                )
                os.chmod(ww_cli_dir, 0o755)
                os.chmod(ww_cli_dir / "antigravity-update", cli_mode)
                self.install_mock_curl(
                    release_dir,
                    latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
                )
                res_ww = self.run_shim(ww_cli_dir / "uninstall.sh", ["--app", "--dry-run"])
                self.assertEqual(res_ww.returncode, 0, res_ww.stderr)
                self.assertEqual(self.read_stub_record()["tag"], "verified-remote-uninstall")
                self.assertEqual(len(self.read_curl_calls()), 2)

        # 4. Missing stat on PATH fails closed and falls back to verified download
        if self.record.exists():
            self.record.unlink()
        no_stat_dir = self.make_clone_dir(
            UNINSTALL_SH, "planted-no-stat", dirname="uninst-no-stat"
        )
        os.chmod(no_stat_dir, 0o755)
        self.install_mock_curl(
            release_dir,
            latest_url="https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
        )
        res_nostat = self.run_shim(
            no_stat_dir / "uninstall.sh",
            ["--app", "--dry-run"],
            extra_env={"PATH": f"{self.mock_bin}:{self.make_path_without('stat', 'curl')}"},
        )
        self.assertEqual(res_nostat.returncode, 0, res_nostat.stderr)
        self.assertEqual(self.read_stub_record()["tag"], "verified-remote-uninstall")
        self.assertEqual(len(self.read_curl_calls()), 2)

        # 5. Clean user-owned 0o755 and 0o775 clone dirs still use local sibling
        for mode_label, dir_mode in (("mode_0755", 0o755), ("mode_0775", 0o775)):
            with self.subTest(trusted_mode=mode_label):
                if self.record.exists():
                    self.record.unlink()
                trusted_dir = self.make_clone_dir(
                    UNINSTALL_SH, f"trusted-{mode_label}", dirname=f"uninst-trusted-{mode_label}"
                )
                os.chmod(trusted_dir, dir_mode)
                self.install_mock_curl(None)
                res_ok = self.run_shim(trusted_dir / "uninstall.sh", ["--app", "--dry-run"])
                self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
                self.assertEqual(self.read_stub_record()["tag"], f"trusted-{mode_label}")
                self.assertEqual(self.read_curl_calls(), [])


_FENCED_CODE_BLOCK_RE = re.compile(r"(?ms)^```[^\n]*\n.*?^```[ \t]*$")
_MARKDOWN_LINK_RE = re.compile(
    r"\[!\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)\]\(([^)\s]+)(?:\s+[^)]*)?\)"
    r"|!?\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)"
)
_HTML_TARGET_RE = re.compile(r'\b(?:href|src|srcset)="([^"]+)"')
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.MULTILINE)


def _strip_fenced_code_blocks(markdown: str) -> str:
    return _FENCED_CODE_BLOCK_RE.sub("", markdown)


def _extract_markdown_targets(markdown: str) -> list[str]:
    targets: list[str] = []
    for match in _MARKDOWN_LINK_RE.finditer(markdown):
        targets.extend(group for group in match.groups() if group)
    targets.extend(_HTML_TARGET_RE.findall(markdown))
    return targets


def _github_heading_slugs(markdown: str) -> set[str]:
    slugs: set[str] = set()
    for match in _HEADING_RE.finditer(markdown):
        heading = match.group(1).strip().lower()
        slug = re.sub(r"[^\w\s-]", "", heading).replace(" ", "-")
        slugs.add(slug)
    return slugs


class TestReadme(unittest.TestCase):
    def test_readme_documents_install_and_force_reinstall(self) -> None:
        for path in (README_MD, README_RU_MD):
            readme = path.read_text(encoding="utf-8")
            with self.subTest(doc=path.name):
                self.assertIn("install.sh", readme)
                self.assertIn("antigravity-update", readme)
                self.assertIn("--force", readme)
                self.assertNotIn("RPM Build (Deprecated)", readme)
                self.assertNotIn("build.sh", readme)
                self.assertNotIn("build-ide.sh", readme)

    def test_readmes_link_mutually_and_reference_existing_local_targets(self) -> None:
        expected_counterpart = {
            README_MD: "README.ru.md",
            README_RU_MD: "README.md",
        }

        for path, counterpart in expected_counterpart.items():
            stripped = _strip_fenced_code_blocks(path.read_text(encoding="utf-8"))
            slugs = _github_heading_slugs(stripped)
            targets = _extract_markdown_targets(stripped)
            self.assertTrue(targets, f"{path.name} should contain links and asset references")
            self.assertIn(
                counterpart,
                targets,
                f"{path.name} must link directly to {counterpart}",
            )
            for target in targets:
                if target.startswith(("https://", "http://", "mailto:")):
                    continue
                if target.startswith("#"):
                    self.assertIn(
                        target[1:],
                        slugs,
                        f"{path.name} has broken in-page anchor {target!r}",
                    )
                    continue
                rel_path = target.split("#", 1)[0]
                resolved = (path.parent / rel_path).resolve()
                self.assertTrue(
                    resolved.is_relative_to(REPO_ROOT),
                    f"{path.name} local target {target!r} escapes repository root",
                )
                self.assertTrue(
                    resolved.exists(),
                    f"{path.name} references missing local target {target!r}",
                )

    def test_readme_svg_banners_are_valid_and_github_safe(self) -> None:
        banners = {
            README_MD: ("docs/assets/banner-dark.svg", "docs/assets/banner-light.svg"),
            README_RU_MD: ("docs/assets/banner-ru-dark.svg", "docs/assets/banner-ru-light.svg"),
        }
        forbidden_tags = {
            "script",
            "foreignobject",
            "style",
            "image",
            "iframe",
            "object",
            "embed",
        }
        forbidden_uri_tokens = ("http://", "https://", "javascript:", "data:", "//")

        for readme_path, rel_banners in banners.items():
            readme_targets = _extract_markdown_targets(
                _strip_fenced_code_blocks(readme_path.read_text(encoding="utf-8"))
            )
            for rel_banner in rel_banners:
                with self.subTest(banner=rel_banner):
                    self.assertIn(rel_banner, readme_targets)
                    svg_path = REPO_ROOT / rel_banner
                    self.assertTrue(svg_path.is_file(), f"Missing SVG banner: {rel_banner}")
                    root = ET.parse(svg_path).getroot()
                    self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
                    self.assertTrue(root.attrib.get("width"))
                    self.assertTrue(root.attrib.get("height"))
                    self.assertTrue(root.attrib.get("viewBox"))
                    for elem in root.iter():
                        local_tag = elem.tag.rsplit("}", 1)[-1].lower()
                        self.assertNotIn(
                            local_tag,
                            forbidden_tags,
                            f"{rel_banner} contains disallowed SVG tag <{local_tag}>",
                        )
                        if elem.text:
                            text_lower = elem.text.lower()
                            for token in ("http://", "https://", "javascript:", "data:"):
                                self.assertNotIn(
                                    token,
                                    text_lower,
                                    f"{rel_banner} contains forbidden URI token {token!r} in text",
                                )
                        for attr, value in elem.attrib.items():
                            local_attr = attr.rsplit("}", 1)[-1].lower()
                            self.assertFalse(
                                local_attr.startswith("on"),
                                f"{rel_banner} contains inline event handler {attr!r}",
                            )
                            val_lower = value.lower()
                            for token in forbidden_uri_tokens:
                                self.assertNotIn(
                                    token,
                                    val_lower,
                                    f"{rel_banner} contains disallowed URI token {token!r} in {attr!r}",
                                )


if __name__ == "__main__":
    unittest.main()
