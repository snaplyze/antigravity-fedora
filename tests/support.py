"""Shared offline test helpers, module loaders, and isolated base classes."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shlex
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
README_RU_MD = REPO_ROOT / "README.ru.md"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
SMOKE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "upstream-smoke-test.py"
RELEASE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "auto-release.py"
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
    "stat",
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


def load_release_script_module(module_name: str = "antigravity_release_script") -> Any:
    return _load_source_module(module_name, RELEASE_SCRIPT)


cli = load_cli_module()
smoke_test = load_smoke_test_module()
release_script = load_release_script_module()
_REAL_BUILD_PARSER = cli.build_parser


@functools.lru_cache(maxsize=1)
def get_cached_parser() -> Any:
    """Return a cached read-only ArgumentParser built by the real `cli.build_parser`."""
    return _REAL_BUILD_PARSER()


def render_cli_help(argv: list[str], *, parser: Any | None = None) -> str:
    """Invoke `--help` behaviorally via `parse_args` and capture rendered stdout."""
    active_parser = get_cached_parser() if parser is None else parser
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            active_parser.parse_args(argv)
        except SystemExit as exc:
            if exc.code != 0:
                raise AssertionError(f"{argv!r} exited with {exc.code}") from exc
        else:
            raise AssertionError(f"{argv!r} did not exit")
    return buf.getvalue()


@functools.lru_cache(maxsize=1)
def _resolved_shim_commands() -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    for cmd in SHIM_SYSTEM_COMMANDS:
        resolved = shutil.which(cmd)
        if resolved is None and cmd == "python3":
            resolved = sys.executable
        if resolved is None:
            raise RuntimeError(f"Required system command not found in PATH: {cmd}")
        pairs.append((cmd, os.path.abspath(resolved)))
    return tuple(pairs)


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


@functools.lru_cache(maxsize=16)
def build_hub_tarball(
    *,
    binary_name: str = "antigravity-app",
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


@functools.lru_cache(maxsize=16)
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


def hub_routes(
    version: str = "2.36.0",
    exec_id: str = "100",
    *,
    tarball: bytes | None = None,
    include_download: bool = True,
    headers: dict[str, str] | None = None,
    arch: str = "linux-x64",
) -> tuple[dict[str, tuple[bytes, dict[str, str] | None]], str]:
    """Build offline mock routes for Antigravity (app) metadata and tarball."""
    rel_json = json.dumps({"version": version, "execution_id": exec_id}).encode("utf-8")
    dl_url = f"{cli.HUB_DOWNLOAD_BASE}/{version}-{exec_id}/{arch}/Antigravity.tar.gz"
    routes: dict[str, tuple[bytes, dict[str, str] | None]] = {
        cli.HUB_RELEASES_URL: (rel_json, None),
    }
    if include_download:
        payload = build_hub_tarball() if tarball is None else tarball
        dl_headers = {"Content-Length": str(len(payload))} if headers is None else headers
        routes[dl_url] = (payload, dl_headers)
    return routes, dl_url


def ide_routes(
    version: str = "2.9.0",
    exec_id: str | None = "200",
    *,
    tarball: bytes | None = None,
    sha256: str | None = None,
    include_api: bool = True,
    include_download: bool = True,
    headers: dict[str, str] | None = None,
    api_arch: str = "linux-x64",
    url_arch: str = "linux-x64",
) -> tuple[dict[str, tuple[bytes, dict[str, str] | None]], str]:
    """Build offline mock routes for Antigravity IDE metadata, update API, and tarball."""
    rel_payload: dict[str, str] = {"version": version}
    if exec_id is not None:
        rel_payload["execution_id"] = exec_id
    rel_json = json.dumps(rel_payload).encode("utf-8")
    dl_url = (
        f"https://storage.googleapis.com/antigravity-public/ide/{version}/"
        f"{url_arch}/Antigravity%20IDE.tar.gz"
    )
    api_url = cli.IDE_UPDATE_API_TMPL.format(api_arch=api_arch)
    routes: dict[str, tuple[bytes, dict[str, str] | None]] = {
        cli.IDE_RELEASES_URL: (rel_json, None),
    }
    payload = build_ide_tarball() if tarball is None else tarball
    if include_api:
        resolved_sha = hashlib.sha256(payload).hexdigest() if sha256 is None else sha256
        api_json = json.dumps({"sha256hash": resolved_sha, "url": dl_url}).encode("utf-8")
        routes[api_url] = (api_json, None)
    if include_download:
        dl_headers = {"Content-Length": str(len(payload))} if headers is None else headers
        routes[dl_url] = (payload, dl_headers)
    return routes, dl_url


def seed_installed_variant(
    paths: Any,
    variant_key: str,
    version: str = "2.36.0",
    *,
    with_binary: bool = True,
    with_desktop: bool = False,
) -> Path:
    """Seed an installed variant under `paths` and return its version directory."""
    variant = cli.VARIANTS[variant_key]
    ver_dir = paths.versions_dir(variant_key) / version
    ver_dir.mkdir(parents=True, exist_ok=True)
    (ver_dir / "version.txt").write_text(f"{version}\n", encoding="utf-8")
    cli.atomic_symlink(Path("versions") / version, paths.current_link(variant_key))
    if with_binary:
        bin_file = ver_dir / variant.binary_name
        bin_file.write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(bin_file, 0o755)
        cli.atomic_symlink(
            paths.current_link(variant_key) / variant.binary_name,
            paths.bin_link(variant_key),
        )
    if with_desktop:
        cli.atomic_write_bytes(paths.icon_path(variant_key), FAKE_PNG, mode=0o644)
        paths.applications_dir.mkdir(parents=True, exist_ok=True)
        paths.desktop_path(variant_key).write_text(
            f"[Desktop Entry]\nName={variant.pretty_name}\nExec={paths.bin_link(variant_key)}\n",
            encoding="utf-8",
        )
    return ver_dir


def seed_running_pid(
    proc_root: Path,
    paths: Any,
    variant_key: str,
    pid: int,
    *,
    version: str | None = None,
    deleted: bool = False,
) -> Path:
    """Create a synthetic `/proc/<pid>/exe` pointing to `versions/<ver>/<binary>`."""
    resolved_version = version
    if resolved_version is None:
        installed_ver, _ = cli.get_installed_version(variant_key, paths)
        resolved_version = installed_ver or "2.35.0"
    exe_path = (
        paths.versions_dir(variant_key)
        / resolved_version
        / cli.VARIANTS[variant_key].binary_name
    )
    target = f"{exe_path} (deleted)" if deleted else str(exe_path)
    pid_dir = proc_root / str(pid)
    pid_dir.mkdir(parents=True, exist_ok=True)
    exe_link = pid_dir / "exe"
    if exe_link.is_symlink() or exe_link.exists():
        exe_link.unlink()
    os.symlink(target, exe_link)
    return pid_dir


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
    """Write an executable POSIX sh stub antigravity-update that records invocations as JSON."""
    tag_json = shlex.quote(json.dumps(tag))
    script = (
        "#!/bin/sh\n"
        "set -eu\n"
        'BS="\\\\"\n'
        "DQ='\"'\n"
        "NL='\n'\n"
        "CR='\r'\n"
        "TAB='\t'\n"
        "_json_str() {\n"
        '    _s="$1"\n'
        '    case "$_s" in\n'
        '        *"$BS"*|*"$DQ"*|*"$NL"*|*"$CR"*|*"$TAB"*)\n'
        '            _out=""\n'
        "            while :; do\n"
        '                case "$_s" in\n'
        '                    *"$BS"*) _out="${_out}${_s%%"$BS"*}${BS}${BS}"; _s="${_s#*"$BS"}" ;;\n'
        '                    *) _out="${_out}${_s}"; break ;;\n'
        "                esac\n"
        "            done\n"
        '            _s="$_out"; _out=""\n'
        "            while :; do\n"
        '                case "$_s" in\n'
        '                    *"$DQ"*) _out="${_out}${_s%%"$DQ"*}${BS}${DQ}"; _s="${_s#*"$DQ"}" ;;\n'
        '                    *) _out="${_out}${_s}"; break ;;\n'
        "                esac\n"
        "            done\n"
        '            _s="$_out"; _out=""\n'
        "            while :; do\n"
        '                case "$_s" in\n'
        '                    *"$NL"*) _out="${_out}${_s%%"$NL"*}${BS}n"; _s="${_s#*"$NL"}" ;;\n'
        '                    *) _out="${_out}${_s}"; break ;;\n'
        "                esac\n"
        "            done\n"
        '            _s="$_out"; _out=""\n'
        "            while :; do\n"
        '                case "$_s" in\n'
        '                    *"$CR"*) _out="${_out}${_s%%"$CR"*}${BS}r"; _s="${_s#*"$CR"}" ;;\n'
        '                    *) _out="${_out}${_s}"; break ;;\n'
        "                esac\n"
        "            done\n"
        '            _s="$_out"; _out=""\n'
        "            while :; do\n"
        '                case "$_s" in\n'
        '                    *"$TAB"*) _out="${_out}${_s%%"$TAB"*}${BS}t"; _s="${_s#*"$TAB"}" ;;\n'
        '                    *) _out="${_out}${_s}"; break ;;\n'
        "                esac\n"
        "            done\n"
        "            printf '\"%s\"' \"$_out\"\n"
        "            ;;\n"
        "        *)\n"
        "            printf '\"%s\"' \"$_s\"\n"
        "            ;;\n"
        "    esac\n"
        "}\n"
        'case "$0" in\n'
        '    /*) _exe="$0" ;;\n'
        '    *) _exe="$PWD/$0" ;;\n'
        "esac\n"
        "{\n"
        f"    printf '{{\"tag\":%s,\"argv\":[' {tag_json}\n"
        '    _sep=""\n'
        '    for _arg in "$@"; do\n'
        "        printf '%s' \"$_sep\"\n"
        '        _json_str "$_arg"\n'
        '        _sep=","\n'
        "    done\n"
        "    printf '],\"executable\":'\n"
        '    _json_str "$_exe"\n'
        "    printf '}\\n'\n"
        '} > "$STUB_RECORD_PATH"\n'
    )
    path.write_text(script, encoding="utf-8", newline="\n")
    path.chmod(0o755)


def write_python_stub_cli(path: Path, tag: str, *, mode: int = 0o755) -> None:
    """Write a minimal Python stub CLI (for testing non-executable python3 fallback)."""
    script = (
        "import json, os, sys\n"
        f"payload = {{'tag': {tag!r}, 'argv': sys.argv[1:], 'executable': os.path.abspath(__file__)}}\n"
        "with open(os.environ['STUB_RECORD_PATH'], 'w', encoding='utf-8') as fh:\n"
        "    json.dump(payload, fh)\n"
    )
    path.write_text(script, encoding="utf-8", newline="\n")
    path.chmod(mode)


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
    isolate_rpm: bool = True
    isolate_desktop_caches: bool = True
    use_cached_parser: bool = True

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
        self.mock_refresh_desktop_caches: mock.MagicMock | None = None
        if self.isolate_desktop_caches:
            refresh_patch = mock.patch.object(cli, "_refresh_desktop_caches")
            self.mock_refresh_desktop_caches = refresh_patch.start()
            self.addCleanup(refresh_patch.stop)
        if self.use_cached_parser:
            parser_patch = mock.patch.object(
                cli, "build_parser", side_effect=get_cached_parser
            )
            parser_patch.start()
            self.addCleanup(parser_patch.stop)


class ShimTestCase(unittest.TestCase):
    _shared_sysbin_tmp: tempfile.TemporaryDirectory[str]
    _shared_sysbin: Path

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._shared_sysbin_tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._shared_sysbin_tmp.cleanup)
        cls._shared_sysbin = Path(cls._shared_sysbin_tmp.name) / "sysbin"
        cls._shared_sysbin.mkdir()
        for cmd, resolved in _resolved_shim_commands():
            (cls._shared_sysbin / cmd).symlink_to(resolved)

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
        self.sysbin = self._shared_sysbin

    def copy_standalone_shim(self, script: Path, dirname: str | None = None) -> Path:
        """Copy a shell shim into an isolated directory without a sibling CLI."""
        folder = dirname or f"standalone-{script.stem}"
        standalone_dir = self.root / folder
        standalone_dir.mkdir(exist_ok=True)
        dest = standalone_dir / script.name
        shutil.copy2(script, dest)
        return dest

    def make_clone_dir(self, script: Path, stub_tag: str, dirname: str = "clone") -> Path:
        """Create a directory containing a copied shim and a sibling stub CLI."""
        clone_dir = self.root / dirname
        clone_dir.mkdir(exist_ok=True)
        shutil.copy2(script, clone_dir / script.name)
        write_stub_cli(clone_dir / "antigravity-update", stub_tag)
        return clone_dir

    def make_path_without(self, *omitted: str, dirname: str = "filtered-bin") -> Path:
        """Create a PATH directory with all system shim commands except `omitted`."""
        excluded = set(omitted)
        bin_dir = self.root / dirname
        if bin_dir.exists():
            shutil.rmtree(bin_dir)
        bin_dir.mkdir()
        for cmd, resolved in _resolved_shim_commands():
            if cmd not in excluded:
                (bin_dir / cmd).symlink_to(resolved)
        return bin_dir

    def read_stub_record(self) -> dict[str, Any]:
        return json.loads(self.record.read_text(encoding="utf-8"))

    def install_mock_curl(
        self,
        release_dir: Path | None,
        *,
        latest_url: str = "https://github.com/snaplyze/antigravity-fedora/releases/tag/v1.2.3",
        fail_latest: bool = False,
    ) -> Path:
        """Install a fast offline bash mock `curl` into `self.mock_bin` (prepended to PATH)."""
        self.mock_bin.mkdir(exist_ok=True)
        if self.curl_log.exists():
            self.curl_log.unlink()

        release_dir_str = "" if release_dir is None else str(release_dir.resolve())
        has_release_dir = 0 if release_dir is None else 1
        fail_latest_flag = 1 if fail_latest else 0
        mock_curl_path = self.mock_bin / "curl"
        script = f"""#!{BASH_BIN}
set -euo pipefail

LOG_PATH={shlex.quote(str(self.curl_log))}
RELEASE_DIR={shlex.quote(release_dir_str)}
HAS_RELEASE_DIR={has_release_dir}
LATEST_URL={shlex.quote(latest_url)}
FAIL_LATEST={fail_latest_flag}

_json_str() {{
    local s="$1"
    s="${{s//\\\\/\\\\\\\\}}"
    s="${{s//\\"/\\\\\\"}}"
    s="${{s//$'\x5cn'/\\\\n}}"
    s="${{s//$'\x5cr'/\\\\r}}"
    s="${{s//$'\x5ct'/\\\\t}}"
    printf '"%s"' "$s"
}}

_json_array() {{
    local sep="" item
    printf '['
    for item in "$@"; do
        printf '%s' "$sep"
        _json_str "$item"
        sep=","
    done
    printf ']'
}}

orig_argv=("$@")
outputs=()
urls=()
has_write_out=0
write_out=""
after_sep=0

while [[ "$#" -gt 0 ]]; do
    tok="$1"
    shift
    if [[ "$after_sep" -eq 1 ]]; then
        urls+=("$tok")
    elif [[ "$tok" == "--" ]]; then
        after_sep=1
    elif [[ "$tok" == "-o" || "$tok" == "--output" ]]; then
        if [[ "$#" -eq 0 ]]; then
            printf 'mock curl: missing argument for -o\\n' >&2
            exit 2
        fi
        outputs+=("$1")
        shift
    elif [[ "$tok" == --output=* ]]; then
        outputs+=("${{tok#--output=}}")
    elif [[ "$tok" == "-w" || "$tok" == "--write-out" ]]; then
        if [[ "$#" -eq 0 ]]; then
            printf 'mock curl: missing argument for -w\\n' >&2
            exit 2
        fi
        has_write_out=1
        write_out="$1"
        shift
    elif [[ "$tok" == --write-out=* ]]; then
        has_write_out=1
        write_out="${{tok#--write-out=}}"
    elif [[ "$tok" == "--proto" || "$tok" == "--proto-redir" || "$tok" == "--connect-timeout" || "$tok" == "--max-time" || "$tok" == "--max-filesize" ]]; then
        if [[ "$#" -eq 0 ]]; then
            printf 'mock curl: missing argument for %s\\n' "$tok" >&2
            exit 2
        fi
        shift
    elif [[ "$tok" == -* ]]; then
        :
    else
        printf 'mock curl: positional URL before -- rejected: %s\\n' "$tok" >&2
        exit 2
    fi
done

{{
    printf '{{"argv":'
    if [[ "${{#orig_argv[@]}}" -gt 0 ]]; then
        _json_array "${{orig_argv[@]}}"
    else
        printf '[]'
    fi
    printf ',"outputs":'
    if [[ "${{#outputs[@]}}" -gt 0 ]]; then
        _json_array "${{outputs[@]}}"
    else
        printf '[]'
    fi
    printf ',"urls":'
    if [[ "${{#urls[@]}}" -gt 0 ]]; then
        _json_array "${{urls[@]}}"
    else
        printf '[]'
    fi
    printf ',"write_out":'
    if [[ "$has_write_out" -eq 1 ]]; then
        _json_str "$write_out"
    else
        printf 'null'
    fi
    printf '}}\\n'
}} >> "$LOG_PATH"

if [[ "${{#urls[@]}}" -eq 0 ]]; then
    printf 'mock curl: no URLs provided\\n' >&2
    exit 2
fi

for url in "${{urls[@]}}"; do
    if [[ "$url" != https://* || "$url" =~ [[:space:]] ]]; then
        printf 'mock curl: non-https URL rejected: %s\\n' "$url" >&2
        exit 1
    fi
done

if [[ "$has_write_out" -eq 1 && "$write_out" == '%{{url_effective}}' ]]; then
    if [[ "$FAIL_LATEST" -eq 1 ]]; then
        printf 'mock curl: simulated latest resolution failure\\n' >&2
        exit 22
    fi
    if [[ "${{#urls[@]}}" -ne 1 || "${{#outputs[@]}}" -ne 1 || "${{outputs[0]}}" != "/dev/null" ]]; then
        printf 'mock curl: unexpected resolve invocation\\n' >&2
        exit 2
    fi
    printf '%s' "$LATEST_URL"
    exit 0
fi

if [[ "${{#outputs[@]}}" -ne "${{#urls[@]}}" ]]; then
    printf 'mock curl: output/url count mismatch: %d vs %d\\n' "${{#outputs[@]}}" "${{#urls[@]}}" >&2
    exit 2
fi

if [[ "$HAS_RELEASE_DIR" -eq 0 ]]; then
    printf 'mock curl: no release_dir configured\\n' >&2
    exit 22
fi

for ((idx = 0; idx < ${{#urls[@]}}; idx++)); do
    url="${{urls[$idx]}}"
    out_path="${{outputs[$idx]}}"
    url_path="${{url#https://}}"
    url_path="${{url_path%%#*}}"
    url_path="${{url_path%%\\?*}}"
    if [[ "$url_path" == */* ]]; then
        url_path="/${{url_path#*/}}"
    else
        url_path=""
    fi
    name="${{url_path##*/}}"
    src="$RELEASE_DIR/$name"
    if [[ -z "$name" || ! -f "$src" ]]; then
        printf 'mock curl: missing release asset %s for %s\\n' "$name" "$url" >&2
        exit 22
    fi
    if [[ "$out_path" != "/dev/null" ]]; then
        cp -- "$src" "$out_path"
    fi
done
"""
        mock_curl_path.write_text(script, encoding="utf-8", newline="\n")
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
