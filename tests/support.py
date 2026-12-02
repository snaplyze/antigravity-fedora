"""Shared offline test helpers, module loaders, and isolated base classes."""

from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "antigravity-update"
INSTALL_SH = REPO_ROOT / "install.sh"
UNINSTALL_SH = REPO_ROOT / "uninstall.sh"
README_MD = REPO_ROOT / "README.md"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
SMOKE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "upstream-smoke-test.py"
BASH_BIN = shutil.which("bash") or "/bin/bash"

FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDRfake-png-payload"
DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])

SHIM_SYSTEM_COMMANDS = (
    "bash",
    "sh",
    "cat",
    "chmod",
    "cp",
    "curl",
    "dirname",
    "env",
    "grep",
    "head",
    "mkdir",
    "mktemp",
    "mv",
    "python3",
    "rm",
    "sha256sum",
)


def _load_source_module(module_name: str, path: Path) -> Any:
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    loader = importlib.machinery.SourceFileLoader(module_name, str(path))
    spec = importlib.util.spec_from_loader(module_name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    return module


def load_cli_module(module_name: str = "antigravity_update") -> Any:
    return _load_source_module(module_name, SCRIPT_PATH)


def load_smoke_test_module(module_name: str = "upstream_smoke_test") -> Any:
    return _load_source_module(module_name, SMOKE_SCRIPT)


cli = load_cli_module()
smoke_test = load_smoke_test_module()


class FakeResponse:
    def __init__(
        self,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        *,
        status: int = 200,
    ) -> None:
        self._buf = io.BytesIO(body)
        self.status = status
        self.headers = {} if headers is None else dict(headers)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self._buf.close()


def fake_completed(
    cmd: list[str],
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)


def build_asar(files_tree: dict[str, Any], payloads: bytes) -> bytes:
    """Build a Chromium Pickle ASAR binary matching Electron's layout."""
    json_bytes = json.dumps({"files": files_tree}).encode("utf-8")
    pad = (4 - (len(json_bytes) % 4)) % 4
    padded_json = json_bytes + (b"\x00" * pad)
    header_payload_size = 4 + len(padded_json)
    header_size = 4 + header_payload_size
    prefix = struct.pack("<IIII", 4, header_size, header_payload_size, len(json_bytes))
    return prefix + padded_json + payloads


def build_hub_tarball(
    *,
    binary_name: str = "antigravity",
    icon_bytes: bytes = FAKE_PNG,
    nested_icon: bool = False,
) -> bytes:
    if nested_icon:
        tree: dict[str, Any] = {
            "assets": {
                "files": {
                    "icon.png": {"size": len(icon_bytes), "offset": "0"},
                }
            }
        }
    else:
        tree = {"icon.png": {"size": len(icon_bytes), "offset": "0"}}
    asar_bytes = build_asar(tree, icon_bytes)

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        bin_data = b"#!/bin/sh\necho hub\n"
        info = tarfile.TarInfo(f"Antigravity/{binary_name}")
        info.size = len(bin_data)
        info.mode = 0o644
        tf.addfile(info, io.BytesIO(bin_data))

        asar_info = tarfile.TarInfo("Antigravity/resources/app.asar")
        asar_info.size = len(asar_bytes)
        asar_info.mode = 0o644
        tf.addfile(asar_info, io.BytesIO(asar_bytes))
    return buf.getvalue()


def build_ide_tarball(
    *,
    binary_name: str = "antigravity-ide",
    icon_bytes: bytes = FAKE_PNG,
) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        bin_data = b"#!/bin/sh\necho ide\n"
        info = tarfile.TarInfo(f"Antigravity IDE/{binary_name}")
        info.size = len(bin_data)
        info.mode = 0o644
        tf.addfile(info, io.BytesIO(bin_data))

        icon_info = tarfile.TarInfo("Antigravity IDE/resources/app/resources/linux/code.png")
        icon_info.size = len(icon_bytes)
        icon_info.mode = 0o644
        tf.addfile(icon_info, io.BytesIO(icon_bytes))
    return buf.getvalue()


def make_router(routes: dict[str, tuple[bytes, dict[str, str] | None]]):
    seen_urls: list[str] = []

    def fake_urlopen(req: Any, timeout: int = 30, context: Any = None) -> FakeResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        seen_urls.append(url)
        if url not in routes:
            raise AssertionError(f"Unexpected URL requested: {url}")
        body, headers = routes[url]
        return FakeResponse(body, headers)

    return fake_urlopen, seen_urls


def write_stub_cli(path: Path, tag: str) -> None:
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


def write_release_dir(
    release_dir: Path,
    tag: str = "remote",
    corrupt_sha: bool = False,
    omit_entry: bool = False,
) -> Path:
    """Create a local release directory with stub antigravity-update and SHA256SUMS."""
    release_dir.mkdir(parents=True, exist_ok=True)
    cli_path = release_dir / "antigravity-update"
    write_stub_cli(cli_path, tag)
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


class BaseUpdaterTestCase(unittest.TestCase):
    isolate_rpm = True

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.proc_root = self.root / "proc"
        self.proc_root.mkdir()
        self.sys_apps = self.root / "sys_apps"
        self.sys_apps.mkdir()
        self.opt_dir = self.root / "opt"
        self.opt_dir.mkdir()
        self.sys_bin = self.root / "sys_bin"
        self.sys_bin.mkdir()
        self.sys_pixmaps = self.root / "sys_pixmaps"
        self.sys_pixmaps.mkdir()
        self.legacy_v1_dir = self.root / "legacy_v1"
        self.ostree_booted = self.root / "ostree-booted"
        self.nm_online = self.root / "nm-online"
        self.paths = cli.Paths(
            home=self.home,
            xdg_data_home=self.home / ".local" / "share",
            xdg_state_home=self.home / ".local" / "state",
            xdg_config_home=self.home / ".config",
            proc_root=self.proc_root,
            system_applications_dir=self.sys_apps,
            opt_dir=self.opt_dir,
            system_bin_dir=self.sys_bin,
            system_pixmaps_dir=self.sys_pixmaps,
            legacy_v1_dir=self.legacy_v1_dir,
            ostree_booted_path=self.ostree_booted,
            nm_online_path=self.nm_online,
        )
        self.ok_disk = lambda _p: DiskUsage(10**10, 10**9, 2 * 10**9)
        if self.isolate_rpm:
            rpm_patch = mock.patch.object(cli, "detect_installed_rpm", return_value=None)
            rpm_patch.start()
            self.addCleanup(rpm_patch.stop)


class ShimTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.tmpdir = self.root / "tmp"
        self.tmpdir.mkdir()
        self.record = self.root / "record.json"
        self.mock_bin = self.root / "mock-bin"
        self.curl_log = self.root / "curl-calls.jsonl"
        self.sysbin = self.root / "sysbin"
        self.sysbin.mkdir()
        for cmd in SHIM_SYSTEM_COMMANDS:
            resolved = shutil.which(cmd)
            if resolved is None and cmd == "python3":
                resolved = sys.executable
            if resolved is None:
                raise RuntimeError(f"Required system command not found in PATH: {cmd}")
            (self.sysbin / cmd).symlink_to(os.path.abspath(resolved))

    def install_mock_curl(
        self,
        release_dir: Path | None,
        *,
        latest_url: str = "https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
        fail_latest: bool = False,
    ) -> Path:
        """Install an offline mock `curl` into `self.mock_bin` (prepended to PATH)."""
        self.mock_bin.mkdir(exist_ok=True)
        if self.curl_log.exists():
            self.curl_log.unlink()

        release_dir_str = None if release_dir is None else str(release_dir.resolve())
        mock_curl_path = self.mock_bin / "curl"
        script = f"""#!{sys.executable}
import json
import sys
import urllib.parse
from pathlib import Path

LOG_PATH = Path({str(self.curl_log)!r})
RELEASE_DIR = {release_dir_str!r}
LATEST_URL = {latest_url!r}
FAIL_LATEST = {fail_latest!r}

argv = sys.argv[1:]
outputs = []
urls = []
write_out = None
after_sep = False
i = 0
while i < len(argv):
    tok = argv[i]
    if after_sep:
        urls.append(tok)
    elif tok == "--":
        after_sep = True
    elif tok in ("-o", "--output"):
        i += 1
        if i >= len(argv):
            sys.stderr.write("mock curl: missing argument for -o\\n")
            sys.exit(2)
        outputs.append(argv[i])
    elif tok.startswith("--output="):
        outputs.append(tok.split("=", 1)[1])
    elif tok in ("-w", "--write-out"):
        i += 1
        if i >= len(argv):
            sys.stderr.write("mock curl: missing argument for -w\\n")
            sys.exit(2)
        write_out = argv[i]
    elif tok.startswith("--write-out="):
        write_out = tok.split("=", 1)[1]
    elif tok in ("--proto", "--proto-redir", "--connect-timeout", "--max-time", "--max-filesize"):
        i += 1
        if i >= len(argv):
            sys.stderr.write(f"mock curl: missing argument for {{tok}}\\n")
            sys.exit(2)
    elif tok.startswith("-"):
        pass
    else:
        sys.stderr.write(f"mock curl: positional URL before '--' rejected: {{tok}}\\n")
        sys.exit(2)
    i += 1

with LOG_PATH.open("a", encoding="utf-8") as fh:
    fh.write(
        json.dumps(
            {{"argv": argv, "outputs": outputs, "urls": urls, "write_out": write_out}}
        )
        + "\\n"
    )

if not urls:
    sys.stderr.write("mock curl: no URLs provided\\n")
    sys.exit(2)

for url in urls:
    if not url.startswith("https://") or any(ch.isspace() for ch in url):
        sys.stderr.write(f"mock curl: non-https URL rejected: {{url}}\\n")
        sys.exit(1)

if write_out == "%{{url_effective}}":
    if FAIL_LATEST:
        sys.stderr.write("mock curl: simulated latest resolution failure\\n")
        sys.exit(22)
    if len(urls) != 1 or outputs != ["/dev/null"]:
        sys.stderr.write(
            f"mock curl: unexpected resolve invocation: urls={{urls!r}} outputs={{outputs!r}}\\n"
        )
        sys.exit(2)
    sys.stdout.write(LATEST_URL)
    sys.exit(0)

if len(outputs) != len(urls):
    sys.stderr.write(
        f"mock curl: output/url count mismatch: {{len(outputs)}} vs {{len(urls)}}\\n"
    )
    sys.exit(2)

if RELEASE_DIR is None:
    sys.stderr.write("mock curl: no release_dir configured\\n")
    sys.exit(22)

release_root = Path(RELEASE_DIR)
for url, out_path in zip(urls, outputs):
    name = Path(urllib.parse.urlsplit(url).path).name
    src = release_root / name
    if not src.is_file():
        sys.stderr.write(f"mock curl: missing release asset {{name!r}} for {{url}}\\n")
        sys.exit(22)
    if out_path != "/dev/null":
        Path(out_path).write_bytes(src.read_bytes())
"""
        mock_curl_path.write_text(script, encoding="utf-8")
        mock_curl_path.chmod(0o755)
        return mock_curl_path

    def read_curl_calls(self) -> list[dict[str, Any]]:
        if not self.curl_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.curl_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def run_shim(
        self,
        script: Path,
        args: list[str],
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        path_entries = [str(self.sysbin)]
        if self.mock_bin.is_dir():
            path_entries.insert(0, str(self.mock_bin))
        env = {
            "HOME": str(self.home),
            "TMPDIR": str(self.tmpdir),
            "PATH": os.pathsep.join(path_entries),
            "STUB_RECORD_PATH": str(self.record),
        }
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [BASH_BIN, str(script), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
