"""Offline unit and subprocess tests for shell shims and transition scripts."""

from __future__ import annotations

import contextlib
import io
import json
import re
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
        cli,
        write_release_dir,
        write_stub_cli,
    )
else:
    from support import (
        INSTALL_SH,
        README_MD,
        UNINSTALL_SH,
        ShimTestCase,
        cli,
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


def _cli_subcommand_help(subcommand: str) -> str:
    parser = cli.build_parser()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            parser.parse_args([subcommand, "--help"])
        except SystemExit as exc:
            if exc.code != 0:
                raise AssertionError(f"{subcommand} --help exited with {exc.code}") from exc
        else:
            raise AssertionError(f"{subcommand} --help did not exit")
    return buf.getvalue()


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
    def _standalone_install(self) -> Path:
        standalone_dir = self.root / "standalone-install"
        standalone_dir.mkdir(exist_ok=True)
        dest = standalone_dir / "install.sh"
        shutil.copy2(INSTALL_SH, dest)
        return dest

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
        self.assertEqual(
            [p.name for p in (self.home / ".local" / "bin").iterdir()],
            ["antigravity-update"],
        )

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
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

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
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
        cli_opts = _extract_help_options(_cli_subcommand_help("install"))
        self.assertEqual(shim_opts, cli_opts)
        self.assertIn("--force", shim_opts)
        self.assertIn("--defer-if-running", shim_opts)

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
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            INSTALL_SH,
            ["--mode", "ide", "--dry-run"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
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
        standalone = self._standalone_install()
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
        standalone = self._standalone_install()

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

                recorded = json.loads(self.record.read_text(encoding="utf-8"))
                self.assertEqual(recorded["tag"], "latest-install")
                self.assertEqual(recorded["argv"], ["install", "--mode", "app", "-y"])
                self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_releases_latest_rejects_redirect_without_tag_or_traversal_tag(self) -> None:
        release_dir = self.root / "release-no-tag"
        write_release_dir(release_dir, tag="should-not-run")
        standalone = self._standalone_install()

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
        clone_dir = self.root / "clone-stage-fail"
        clone_dir.mkdir()
        shutil.copy2(INSTALL_SH, clone_dir / "install.sh")
        write_stub_cli(clone_dir / "antigravity-update", "stage-fail")

        target_bin_dir = self.home / ".local" / "bin"
        target_cli_dir = target_bin_dir / "antigravity-update"
        target_cli_dir.mkdir(parents=True)

        res = self.run_shim(clone_dir / "install.sh", ["--mode", "app", "-y"])
        self.assertNotEqual(res.returncode, 0)
        self.assertNotEqual(res.returncode, 126, res.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual([p.name for p in target_bin_dir.iterdir()], ["antigravity-update"])
        self.assertEqual(list(target_cli_dir.iterdir()), [])


class TestUninstallShim(ShimTestCase):
    def _standalone_uninstall(self) -> Path:
        standalone_dir = self.root / "standalone-uninstall"
        standalone_dir.mkdir(exist_ok=True)
        dest = standalone_dir / "uninstall.sh"
        shutil.copy2(UNINSTALL_SH, dest)
        return dest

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
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            self._standalone_uninstall(),
            ["--both", "-y"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": HTTPS_RELEASE_BASE},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = json.loads(self.record.read_text(encoding="utf-8"))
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

        clone_dir = self.root / "clone"
        clone_dir.mkdir()
        shutil.copy2(UNINSTALL_SH, clone_dir / "uninstall.sh")
        write_stub_cli(clone_dir / "antigravity-update", "sibling")

        release_dir = self.root / "release-override"
        write_release_dir(release_dir, tag="remote-override")
        self.install_mock_curl(release_dir)

        res = self.run_shim(
            clone_dir / "uninstall.sh",
            ["--app", "-y"],
            {"ANTIGRAVITY_RELEASE_BASE_URL": f"{HTTPS_RELEASE_BASE}///"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        recorded = json.loads(self.record.read_text(encoding="utf-8"))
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
        cli_help = _cli_subcommand_help("uninstall")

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
            self._standalone_uninstall(),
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
        standalone = self._standalone_uninstall()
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

        res = self.run_shim(self._standalone_uninstall(), ["--both", "-y"])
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

        recorded = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded["tag"], "latest-uninstall")
        self.assertEqual(recorded["argv"], ["uninstall", "--both", "-y"])
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_releases_latest_rejects_redirect_without_tag_or_traversal_tag(self) -> None:
        release_dir = self.root / "release-no-tag-uninstall"
        write_release_dir(release_dir, tag="should-not-run")
        standalone = self._standalone_uninstall()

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
