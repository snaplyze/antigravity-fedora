"""Offline unit tests for release/smoke-test workflows and upstream-smoke-test.py."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import Any

import yaml

if __package__:
    from .support import (
        INSTALL_SH,
        REPO_ROOT,
        SCRIPT_PATH,
        SMOKE_SCRIPT,
        UNINSTALL_SH,
        WORKFLOWS_DIR,
        FakeResponse,
        ShimTestCase,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        release_script,
        smoke_test,
        write_stub_cli,
    )
else:
    from support import (
        INSTALL_SH,
        REPO_ROOT,
        SCRIPT_PATH,
        SMOKE_SCRIPT,
        UNINSTALL_SH,
        WORKFLOWS_DIR,
        FakeResponse,
        ShimTestCase,
        build_hub_tarball,
        build_ide_tarball,
        cli,
        release_script,
        smoke_test,
        write_stub_cli,
    )

RELEASE_WORKFLOW = WORKFLOWS_DIR / "release.yml"
SMOKE_WORKFLOW = WORKFLOWS_DIR / "upstream-smoke-test.yml"
CI_WORKFLOW = WORKFLOWS_DIR / "ci.yml"
CODEQL_WORKFLOW = WORKFLOWS_DIR / "codeql.yml"
PAGES_WORKFLOW = WORKFLOWS_DIR / "pages.yml"
ALL_WORKFLOWS = (
    CI_WORKFLOW,
    CODEQL_WORKFLOW,
    PAGES_WORKFLOW,
    RELEASE_WORKFLOW,
    SMOKE_WORKFLOW,
)
SITE_DIR = REPO_ROOT / "site"
BUILD_SITE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "build-site.py"
DEPENDABOT_CONFIG = REPO_ROOT / ".github" / "dependabot.yml"
REQUIREMENTS_DEV = REPO_ROOT / "requirements-dev.txt"
REQUIREMENTS_TEST = REPO_ROOT / "requirements-test.txt"
REQUIREMENTS_LINT = REPO_ROOT / "requirements-lint.txt"

_SHA_REF_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA256_HASH_RE = re.compile(r"^--hash=sha256:([0-9a-f]{64})$")
_CONVENTIONAL_PREFIXES = frozenset({"feat", "fix", "docs", "test", "ci", "refactor", "chore"})
_SNAPSHOT_SKIP_DIRS = frozenset({".git", "__pycache__", ".venv", ".ruff_cache"})


def _load_yaml_mapping(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    assert isinstance(data, dict), f"{path} did not parse to a YAML mapping"
    return data


def _load_workflow(path: Path) -> dict[str, Any]:
    return _load_yaml_mapping(path)


def _workflow_triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    # PyYAML 1.1 parses bare `on:` as boolean True.
    triggers = workflow.get("on")
    if triggers is None:
        triggers = workflow.get(True)
    assert isinstance(triggers, dict)
    return triggers


def _steps_using_action(steps: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    marker = f"{prefix}@"
    matched: list[dict[str, Any]] = []
    for step in steps:
        uses = step.get("uses")
        if isinstance(uses, str) and uses.startswith(marker):
            ref = uses[len(marker) :]
            if _SHA_REF_RE.fullmatch(ref):
                matched.append(step)
    return matched


def _uses_action(steps: list[dict[str, Any]], prefix: str) -> bool:
    return bool(_steps_using_action(steps, prefix))


def _parse_requirements_file(path: Path) -> tuple[list[str], dict[str, tuple[str, list[str]]]]:
    """Parse pip requirements with backslash continuations and --hash=sha256:... entries."""
    logical_lines: list[str] = []
    buf = ""
    for lineno, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if buf:
            chunk = raw_line
        else:
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            chunk = stripped
        if "\\" in chunk:
            after_backslash = chunk.rsplit("\\", 1)[1]
            if after_backslash != "":
                raise AssertionError(
                    f"{path.name}:{lineno}: trailing characters after line continuation '\\': {raw_line!r}"
                )
            buf += chunk[:-1] + " "
        else:
            logical_lines.append((buf + chunk).strip())
            buf = ""
    if buf:
        raise AssertionError(f"{path.name}: dangling trailing backslash")

    includes: list[str] = []
    packages: dict[str, tuple[str, list[str]]] = {}
    for entry in logical_lines:
        tokens = entry.split()
        if not tokens:
            continue
        if tokens[0] in ("-r", "--requirement"):
            if len(tokens) != 2:
                raise AssertionError(f"{path.name}: malformed include directive: {entry!r}")
            includes.append(tokens[1])
            continue
        pkg_spec = tokens[0]
        if "==" not in pkg_spec:
            raise AssertionError(f"{path.name}: requirement must use exact '==' pin: {entry!r}")
        name, version = pkg_spec.split("==", 1)
        if not name or not version:
            raise AssertionError(f"{path.name}: invalid package pin: {entry!r}")
        hashes: list[str] = []
        for tok in tokens[1:]:
            match = _SHA256_HASH_RE.fullmatch(tok)
            if not match:
                raise AssertionError(f"{path.name}: unexpected token {tok!r} in {entry!r}")
            hashes.append(match.group(1))
        if not hashes:
            raise AssertionError(f"{path.name}: missing --hash=sha256:... for {pkg_spec!r}")
        packages[name] = (version, hashes)
    return includes, packages


def _effective_job_permissions(
    workflow: dict[str, Any],
    job: dict[str, Any],
) -> dict[str, str] | None:
    if "permissions" in job:
        raw = job["permissions"]
    elif "permissions" in workflow:
        raw = workflow["permissions"]
    else:
        return None
    if not isinstance(raw, dict):
        return None
    return {str(k): str(v) for k, v in raw.items()}


def _effective_step_env(
    workflow: dict[str, Any],
    job: dict[str, Any],
    step: dict[str, Any],
) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for scope in (workflow, job, step):
        env = scope.get("env")
        if isinstance(env, dict):
            merged.update(env)
    return merged


def _non_comment_lines(scripts: str) -> str:
    return "\n".join(
        line for line in scripts.splitlines() if not line.lstrip().startswith("#")
    )


def _runs_tool_on_shims(scripts: str, tool_pattern: str) -> bool:
    covered: set[str] = set()
    for line in _non_comment_lines(scripts).splitlines():
        if re.search(tool_pattern, line):
            for shim in ("install.sh", "uninstall.sh"):
                if shim in line:
                    covered.add(shim)
    return covered == {"install.sh", "uninstall.sh"}


def _has_py_compile(scripts: str) -> bool:
    expected = {
        "antigravity-update",
        ".github/scripts/upstream-smoke-test.py",
        ".github/scripts/auto-release.py",
        ".github/scripts/build-site.py",
    }
    covered: set[str] = set()
    for line in _non_comment_lines(scripts).splitlines():
        if re.search(r"\bpython3?\s+-m\s+py_compile\b", line):
            for target in expected:
                if target in line:
                    covered.add(target)
    return covered == expected


def _has_unittest_discover(scripts: str) -> bool:
    for line in _non_comment_lines(scripts).splitlines():
        if re.search(r"\bpython3?\s+-m\s+unittest\s+discover\b", line) and re.search(
            r"(?:^|\s)-s\s+tests\b", line
        ):
            return True
    return False


def _parse_makefile_targets(makefile_path: Path) -> dict[str, tuple[list[str], list[str]]]:
    targets: dict[str, tuple[list[str], list[str]]] = {}
    variables: dict[str, str] = {"PYTHON": "python3"}
    current_target: str | None = None
    for raw_line in makefile_path.read_text(encoding="utf-8").splitlines():
        if raw_line.startswith("\t") and current_target is not None:
            cmd = raw_line.lstrip("\t").strip()
            for var, val in variables.items():
                cmd = cmd.replace(f"$({var})", val).replace(f"${{{var}}}", val)
            targets[current_target][1].append(cmd)
            continue
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            current_target = None
            continue
        var_match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?:\?=|:=|=)\s*(.+)$", stripped)
        if var_match:
            variables[var_match.group(1)] = var_match.group(2).strip()
            current_target = None
            continue
        target_match = re.match(r"^([A-Za-z0-9_.-]+)\s*:(.*)$", stripped)
        if target_match and target_match.group(1) != ".PHONY":
            name = target_match.group(1)
            prereqs = target_match.group(2).split()
            targets[name] = (prereqs, [])
            current_target = name
        else:
            current_target = None
    return targets


def _expand_make_recipes(scripts: str) -> str:
    cleaned = _non_comment_lines(scripts)
    makefile = REPO_ROOT / "Makefile"
    if not makefile.is_file():
        return cleaned
    targets = _parse_makefile_targets(makefile)

    def collect(target: str, seen: set[str]) -> list[str]:
        if target in seen or target not in targets:
            return []
        seen.add(target)
        prereqs, cmds = targets[target]
        expanded: list[str] = []
        for prereq in prereqs:
            expanded.extend(collect(prereq, seen))
        expanded.extend(cmds)
        return expanded

    extra_lines: list[str] = []
    for line in cleaned.splitlines():
        for match in re.finditer(r"\bmake\b([^\n;&|]*)", line):
            tokens = match.group(1).split()
            for token in tokens:
                if token.startswith("-") or "=" in token:
                    continue
                extra_lines.extend(collect(token, set()))
    if not extra_lines:
        return cleaned
    return cleaned + "\n" + "\n".join(extra_lines)


def _has_lint_suite(scripts: str) -> bool:
    expanded = _expand_make_recipes(scripts)
    return (
        bool(re.search(r"\bruff\s+check\b", expanded))
        and _runs_tool_on_shims(expanded, r"\bbash\s+-n\b")
        and _runs_tool_on_shims(
            expanded,
            r"\bshellcheck\b(?!.*(?:-S\s*|--severity(?:\s+|=))(?:error|warning)\b)",
        )
    )


def _has_test_suite(scripts: str) -> bool:
    expanded = _expand_make_recipes(scripts)
    return _has_py_compile(expanded) and _has_unittest_discover(expanded)


def _job_transitive_needs(jobs: dict[str, Any], job_name: str) -> set[str]:
    result: set[str] = set()
    stack = [job_name]
    while stack:
        current = stack.pop()
        raw_needs = jobs.get(current, {}).get("needs", [])
        if isinstance(raw_needs, str):
            raw_needs = [raw_needs]
        for dep in raw_needs:
            if dep not in result:
                result.add(dep)
                stack.append(dep)
    result.discard(job_name)
    return result


def _snapshot_workspace(root: Path) -> dict[str, tuple[int, int, int, str | None]]:
    snapshot: dict[str, tuple[int, int, int, str | None]] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in _SNAPSHOT_SKIP_DIRS)
        current = Path(dirpath)
        for name in (*dirnames, *sorted(filenames)):
            path = current / name
            rel = path.relative_to(root).as_posix()
            st = os.lstat(path)
            link_target = os.readlink(path) if stat.S_ISLNK(st.st_mode) else None
            snapshot[rel] = (st.st_mode, st.st_size, st.st_mtime_ns, link_target)
    return snapshot


class TestRepoInvariants(unittest.TestCase):
    def test_deprecated_rpm_workflow_and_files_removed(self) -> None:
        self.assertFalse((WORKFLOWS_DIR / "check-updates.yml").exists())
        self.assertFalse((REPO_ROOT / ".github" / "scripts" / "update-checker.py").exists())
        for name in (
            "build.sh",
            "build-ide.sh",
            "antigravity2.spec",
            "antigravity2-ide.spec",
            "antigravity2.desktop",
            "antigravity2-ide.desktop",
            "antigravity.png",
        ):
            self.assertFalse((REPO_ROOT / name).exists(), name)

    def test_smoke_script_is_executable(self) -> None:
        mode = SMOKE_SCRIPT.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, f"{SMOKE_SCRIPT} must be executable")

    def test_pyproject_ruff_includes_cli_script(self) -> None:
        pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        in_ruff = False
        ruff_lines: list[str] = []
        for raw_line in pyproject_text.splitlines():
            stripped = raw_line.split("#", 1)[0].strip()
            if not stripped:
                continue
            if stripped.startswith("[") and stripped.endswith("]"):
                in_ruff = stripped == "[tool.ruff]"
                continue
            if in_ruff:
                ruff_lines.append(stripped)
        ruff_section = "\n".join(ruff_lines)
        self.assertRegex(
            ruff_section,
            r'(?m)^extend-include\s*=\s*\[[^\]]*["\']antigravity-update["\'][^\]]*\]',
            "pyproject.toml [tool.ruff] must include antigravity-update via extend-include",
        )

    def test_makefile_defines_full_check_gate_and_strict_shellcheck(self) -> None:
        makefile_path = REPO_ROOT / "Makefile"
        makefile_text = makefile_path.read_text(encoding="utf-8")
        targets = _parse_makefile_targets(makefile_path)
        for name in ("check", "compile", "lint", "test"):
            self.assertIn(name, targets, f"Makefile missing target {name!r}")
        self.assertIn("lint", targets["check"][0])
        self.assertIn("test", targets["check"][0])
        self.assertTrue(_has_py_compile(_expand_make_recipes("make compile")))
        self.assertTrue(_has_py_compile(_expand_make_recipes("make lint")))
        self.assertTrue(_has_lint_suite("make lint"))
        self.assertTrue(_has_test_suite("make test"))
        self.assertTrue(_has_lint_suite("make check"))
        self.assertTrue(_has_test_suite("make check"))
        self.assertNotRegex(makefile_text, r"shellcheck\b.*(?:-S\s*|--severity(?:\s+|=))(?:error|warning)\b")
        for wf_path in (CI_WORKFLOW, RELEASE_WORKFLOW):
            wf_text = wf_path.read_text(encoding="utf-8")
            self.assertNotRegex(
                wf_text,
                r"shellcheck\b.*(?:-S\s*|--severity(?:\s+|=))(?:error|warning)\b",
                f"{wf_path.name} must not downgrade shellcheck below info",
            )

    def test_split_requirements_are_hash_pinned_and_referenced_by_dev(self) -> None:
        test_includes, test_pkgs = _parse_requirements_file(REQUIREMENTS_TEST)
        self.assertEqual(test_includes, [])
        self.assertEqual(set(test_pkgs), {"PyYAML"})
        self.assertNotIn("ruff", test_pkgs)
        self.assertGreaterEqual(len(test_pkgs["PyYAML"][1]), 10)

        lint_includes, lint_pkgs = _parse_requirements_file(REQUIREMENTS_LINT)
        self.assertEqual(lint_includes, [])
        self.assertEqual(set(lint_pkgs), {"ruff"})
        self.assertNotIn("PyYAML", lint_pkgs)
        self.assertGreaterEqual(len(lint_pkgs["ruff"][1]), 5)

        dev_includes, dev_pkgs = _parse_requirements_file(REQUIREMENTS_DEV)
        self.assertEqual(dev_pkgs, {})
        self.assertEqual(set(dev_includes), {"requirements-test.txt", "requirements-lint.txt"})

    def test_docs_reference_release_asset_install_sh(self) -> None:
        release_install_url = (
            "https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh"
        )
        for rel_path in ("README.md", "README.ru.md", "docs/RELEASING.md"):
            text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
            with self.subTest(doc=rel_path):
                self.assertIn(release_install_url, text)
                self.assertNotIn("raw.githubusercontent.com/snaplyze/antigravity-fedora/main/install.sh", text)

    def test_app_display_name_omits_legacy_version_suffix(self) -> None:
        forbidden = " ".join(("Antigravity", "2.0"))
        for rel_path in (
            "antigravity-update",
            "install.sh",
            "uninstall.sh",
            "README.md",
            "README.ru.md",
            "site/index.html.in",
            "site/app.js",
            "site/styles.css",
            ".github/scripts/build-site.py",
            "AGENTS.md",
            ".github/scripts/auto-release.py",
            "docs/ARCHITECTURE.md",
        ):
            text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
            with self.subTest(path=rel_path):
                self.assertNotIn(forbidden, text)


class TestAutoReleaseScript(unittest.TestCase):
    def test_normalize_fingerprint_tracks_updater_install_and_ide(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli_src = (
                "#!/usr/bin/env python3\n"
                'VERSION = "2.42.0"\n'
                'print("ok")\n'
            )
            (root / "antigravity-update").write_text(cli_src, encoding="utf-8")
            (root / "install.sh").write_text(
                "#!/usr/bin/env bash\necho install\n", encoding="utf-8"
            )
            fingerprint = release_script.compute_fingerprint(root, "2.10.0")
            self.assertRegex(fingerprint, r"^[0-9a-f]{64}$")
            (root / "antigravity-update").write_text(
                cli_src.replace("2.42.0", "2.42.0.1"), encoding="utf-8"
            )
            self.assertEqual(
                release_script.compute_fingerprint(root, "2.10.0"), fingerprint
            )
            self.assertNotEqual(
                release_script.compute_fingerprint(root, "2.11.0"), fingerprint
            )
            (root / "antigravity-update").write_text(cli_src, encoding="utf-8")
            (root / "install.sh").write_text(
                "#!/usr/bin/env bash\necho changed\n", encoding="utf-8"
            )
            self.assertNotEqual(
                release_script.compute_fingerprint(root, "2.10.0"), fingerprint
            )
            (root / "antigravity-update").write_text(
                "#!/usr/bin/env python3\n", encoding="utf-8"
            )
            with self.assertRaises(release_script.ReleaseAutomationError):
                release_script.compute_fingerprint(root, "2.10.0")

    def test_choose_release_base_revision_noop_and_drafts(self) -> None:
        fingerprint = "a" * 64
        other = "b" * 64

        def rel(tag: str, body: str = "", draft: bool = False) -> dict[str, Any]:
            return {"tag_name": tag, "body": body, "draft": draft}

        plan = release_script.choose_release("2.42.0", "2.10.0", [], fingerprint)
        self.assertTrue(plan.build)
        self.assertEqual(plan.tag, "v2.42.0")
        self.assertEqual(plan.version, "2.42.0")
        self.assertEqual(plan.revision, 0)
        self.assertEqual(plan.title, "Antigravity 2.42.0 (IDE 2.10.0)")

        marker = f"\n<!-- antigravity-fedora-fingerprint: {fingerprint} -->\n"
        plan = release_script.choose_release(
            "2.42.0", "2.10.0", [rel("v2.42.0", marker)], fingerprint
        )
        self.assertFalse(plan.build)
        self.assertEqual(plan.tag, "v2.42.0")

        plan = release_script.choose_release(
            "2.42.0", "2.10.0", [rel("v2.42.0", "no marker")], fingerprint
        )
        self.assertTrue(plan.build)
        self.assertEqual(plan.tag, "v2.42.0.1")
        self.assertEqual(plan.version, "2.42.0.1")
        self.assertEqual(plan.revision, 1)
        self.assertEqual(
            plan.title, "Antigravity 2.42.0 (IDE 2.10.0) — revision 1"
        )

        plan = release_script.choose_release(
            "2.42.0",
            "2.10.0",
            [
                rel("v2.42.0", marker),
                rel("v2.42.0.1", marker),
                rel("v2.42.0.2", draft=True),
            ],
            fingerprint,
        )
        self.assertFalse(plan.build)
        self.assertEqual(plan.tag, "v2.42.0.1")

        plan = release_script.choose_release(
            "2.42.0",
            "2.10.0",
            [
                rel("v2.42.0", ""),
                rel("v2.42.0.1", marker),
                rel(
                    "v2.42.0.2",
                    f"old <!-- antigravity-fedora-fingerprint: {other} -->",
                ),
            ],
            fingerprint,
        )
        self.assertTrue(plan.build)
        self.assertEqual(plan.tag, "v2.42.0.3")
        self.assertEqual(plan.revision, 3)

        plan = release_script.choose_release(
            "2.43.0",
            "2.10.0",
            [rel("v2.42.0", marker), rel("v2.42.0.4", marker)],
            fingerprint,
        )
        self.assertTrue(plan.build)
        self.assertEqual(plan.tag, "v2.43.0")

        plan = release_script.choose_release(
            "2.42.0", "2.10.0", [rel("v2.42.0", marker, draft=True)], fingerprint
        )
        self.assertTrue(plan.build)
        self.assertEqual(plan.tag, "v2.42.0")

        with self.assertRaises(release_script.ReleaseAutomationError):
            release_script.choose_release("v2.42.0", "2.10.0", [], fingerprint)

    def test_stage_release_stamps_version_hashes_and_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            source = (
                "#!/usr/bin/env python3\n"
                'VERSION = "0.1.0"\n'
                'print("ok")\n'
            )
            (root / "antigravity-update").write_text(source, encoding="utf-8")
            (root / "install.sh").write_text(
                "#!/usr/bin/env bash\necho install\n", encoding="utf-8"
            )
            out = Path(tmp) / "dist"
            release_script.stage_release(root, "2.42.0.1", out)
            self.assertEqual(
                (root / "antigravity-update").read_text(encoding="utf-8"), source
            )
            staged_cli = out / "antigravity-update"
            staged_install = out / "install.sh"
            staged_text = staged_cli.read_text(encoding="utf-8")
            self.assertIn('VERSION = "2.42.0.1"', staged_text)
            self.assertNotIn('VERSION = "0.1.0"', staged_text)
            compile(staged_text, str(staged_cli), "exec")
            self.assertEqual(stat.S_IMODE(staged_cli.stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(staged_install.stat().st_mode), 0o755)
            sums = (out / "SHA256SUMS").read_text(encoding="utf-8")
            self.assertEqual(
                sums,
                f"{hashlib.sha256(staged_cli.read_bytes()).hexdigest()}  antigravity-update\n"
                f"{hashlib.sha256(staged_install.read_bytes()).hexdigest()}  install.sh\n",
            )
            self.assertEqual(stat.S_IMODE((out / "SHA256SUMS").stat().st_mode), 0o644)
            with self.assertRaises(release_script.ReleaseAutomationError):
                release_script.stage_release(root, "2.42", out)

    def test_render_notes_includes_versions_install_url_and_marker(self) -> None:
        fingerprint = "c" * 64
        notes = release_script.render_notes(
            app_version="2.42.0",
            ide_version="2.10.0",
            tag="v2.42.0.1",
            fingerprint=fingerprint,
            install_url="https://example.test/releases/latest/download",
        )
        self.assertIn("Antigravity 2.42.0", notes)
        self.assertIn("Antigravity IDE: 2.10.0", notes)
        self.assertIn("v2.42.0.1", notes)
        self.assertIn("https://example.test/releases/latest/download/install.sh", notes)
        self.assertIn(f"<!-- antigravity-fedora-fingerprint: {fingerprint} -->", notes)
        plan = release_script.choose_release(
            "2.42.0",
            "2.10.0",
            [{"tag_name": "v2.42.0.1", "body": notes, "draft": False}],
            fingerprint,
        )
        self.assertFalse(plan.build)
        with self.assertRaises(release_script.ReleaseAutomationError):
            release_script.render_notes(
                app_version="2.42.0",
                ide_version="2.10.0",
                tag="bad",
                fingerprint=fingerprint,
                install_url="https://example.test",
            )


class TestWorkflowDefinitions(unittest.TestCase):
    def test_all_workflows_enforce_supply_chain_hardening(self) -> None:
        actual_workflows = tuple(
            sorted((*WORKFLOWS_DIR.glob("*.yml"), *WORKFLOWS_DIR.glob("*.yaml")))
        )
        self.assertEqual(set(actual_workflows), set(ALL_WORKFLOWS))

        for wf_path in ALL_WORKFLOWS:
            wf = _load_workflow(wf_path)
            with self.subTest(workflow=wf_path.name):
                self.assertEqual(
                    wf.get("permissions"),
                    {},
                    f"{wf_path.name} must declare empty top-level permissions: {{}}",
                )
                jobs = wf.get("jobs")
                self.assertIsInstance(jobs, dict)
                self.assertTrue(jobs)
                for job_name, job in jobs.items():
                    self.assertIsInstance(
                        job.get("permissions"),
                        dict,
                        f"{wf_path.name}:{job_name} must declare explicit job-level permissions",
                    )
                    for step in job.get("steps", []):
                        uses = step.get("uses")
                        if isinstance(uses, str):
                            self.assertIn("@", uses, f"{wf_path.name}:{job_name}: {uses!r}")
                            action, ref = uses.rsplit("@", 1)
                            self.assertRegex(
                                ref,
                                _SHA_REF_RE,
                                f"{wf_path.name}:{job_name}: action {uses!r} must be pinned to a 40-hex commit SHA",
                            )
                            if action == "actions/checkout":
                                step_with = step.get("with") or {}
                                self.assertIs(
                                    step_with.get("persist-credentials"),
                                    False,
                                    f"{wf_path.name}:{job_name}: actions/checkout must set persist-credentials: false",
                                )
                        run_script = step.get("run")
                        if isinstance(run_script, str):
                            self.assertNotIn(
                                "${{",
                                run_script,
                                f"{wf_path.name}:{job_name}: pass expressions via env:, never directly in run:",
                            )

    def test_release_workflow_structure_and_permissions(self) -> None:
        wf = _load_workflow(RELEASE_WORKFLOW)
        triggers = _workflow_triggers(wf)

        schedule = triggers.get("schedule")
        self.assertIsInstance(schedule, list)
        self.assertTrue(
            any(isinstance(entry, dict) and bool(entry.get("cron")) for entry in schedule),
            "Release workflow must define a cron schedule",
        )
        self.assertIn("workflow_dispatch", triggers)
        push = triggers.get("push") or {}
        self.assertEqual(push.get("branches"), ["main"])
        push_paths = push.get("paths") or []
        for path in (
            "antigravity-update",
            "install.sh",
            ".github/scripts/auto-release.py",
            ".github/workflows/release.yml",
        ):
            self.assertIn(path, push_paths)
        self.assertNotIn("tags", push)
        self.assertEqual(wf.get("permissions"), {})

        concurrency = wf.get("concurrency")
        self.assertIsInstance(concurrency, dict)
        self.assertIn("release", str(concurrency.get("group", "")))
        self.assertIs(concurrency.get("cancel-in-progress"), False)

        jobs = wf.get("jobs")
        self.assertIsInstance(jobs, dict)
        self.assertEqual(set(jobs), {"plan", "verify", "publish"})
        for job in jobs.values():
            timeout = job.get("timeout-minutes")
            self.assertIsInstance(timeout, int)
            self.assertNotIsInstance(timeout, bool)
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, 10)

        plan_job = jobs["plan"]
        self.assertEqual(_effective_job_permissions(wf, plan_job), {"contents": "read"})
        self.assertEqual(plan_job.get("runs-on"), "ubuntu-latest")
        plan_outputs = plan_job.get("outputs") or {}
        for output in (
            "build",
            "tag",
            "version",
            "revision",
            "app-version",
            "ide-version",
            "fingerprint",
            "title",
        ):
            self.assertIn(output, plan_outputs)

        plan_steps = plan_job["steps"]
        self.assertEqual(len(_steps_using_action(plan_steps, "actions/checkout")), 1)
        self.assertEqual(len(_steps_using_action(plan_steps, "actions/setup-python")), 1)
        plan_run = _non_comment_lines(
            "\n".join(step["run"] for step in plan_steps if isinstance(step.get("run"), str))
        )
        self.assertIn("auto-release.py resolve", plan_run)
        self.assertIn("auto-release.py plan", plan_run)
        self.assertIn("gh api", plan_run)
        self.assertNotIn("gh release create", plan_run)

        verify_job = jobs["verify"]
        self.assertIn("plan", _job_transitive_needs(jobs, "verify"))
        self.assertEqual(_effective_job_permissions(wf, verify_job), {"contents": "read"})
        self.assertEqual(verify_job.get("runs-on"), "ubuntu-latest")
        self.assertIn("needs.plan.outputs.build == 'true'", str(verify_job.get("if", "")))
        python_versions = {str(v) for v in verify_job["strategy"]["matrix"]["python-version"]}
        self.assertTrue({"3.10", "3.11", "3.12", "3.13", "3.14"}.issubset(python_versions))

        verify_steps = verify_job["steps"]
        verify_checkouts = _steps_using_action(verify_steps, "actions/checkout")
        self.assertEqual(len(verify_checkouts), 1)
        verify_pythons = _steps_using_action(verify_steps, "actions/setup-python")
        self.assertEqual(len(verify_pythons), 1)
        verify_py_with = verify_pythons[0].get("with") or {}
        self.assertEqual(verify_py_with.get("cache"), "pip")
        verify_cache_paths = str(verify_py_with.get("cache-dependency-path", ""))
        self.assertIn("requirements-test.txt", verify_cache_paths)
        self.assertIn("requirements-lint.txt", verify_cache_paths)

        verify_runs = _non_comment_lines(
            "\n".join(step["run"] for step in verify_steps if isinstance(step.get("run"), str))
        )
        self.assertRegex(
            verify_runs,
            r"\bpip\s+install\b[^\n]*--require-hashes[^\n]*-r\s+requirements-dev\.txt\b",
        )
        self.assertTrue(
            _has_lint_suite(verify_runs) and _has_test_suite(verify_runs),
            "Release verify job must run pre-release lint and test checks",
        )
        self.assertIn("auto-release.py stage", verify_runs)
        self.assertIn("sha256sum -c --strict SHA256SUMS", verify_runs)
        self.assertNotIn("CHANGELOG.md", verify_runs)
        stage_steps = [
            step
            for step in verify_steps
            if isinstance(step.get("run"), str)
            and "auto-release.py stage" in step["run"]
        ]
        self.assertEqual(len(stage_steps), 1)
        self.assertEqual(
            _effective_step_env(wf, verify_job, stage_steps[0]).get("VERSION"),
            "${{ needs.plan.outputs.version }}",
        )

        pub_job = jobs["publish"]
        self.assertIn("plan", _job_transitive_needs(jobs, "publish"))
        self.assertIn("verify", _job_transitive_needs(jobs, "publish"))
        self.assertEqual(_effective_job_permissions(wf, pub_job), {"contents": "write"})
        self.assertEqual(pub_job.get("runs-on"), "ubuntu-latest")
        self.assertIn("needs.plan.outputs.build == 'true'", str(pub_job.get("if", "")))

        pub_steps = pub_job["steps"]
        self.assertTrue(_uses_action(pub_steps, "actions/checkout"))
        self.assertTrue(_uses_action(pub_steps, "actions/setup-python"))
        publish_matches = [
            (idx, step)
            for idx, step in enumerate(pub_steps)
            if "gh release create" in _non_comment_lines(step.get("run") or "")
        ]
        self.assertEqual(len(publish_matches), 1, "Expected a single gh release create step")
        pub_step_idx, publish_step = publish_matches[0]
        pub_env = _effective_step_env(wf, pub_job, publish_step)
        self.assertEqual(pub_env.get("GH_TOKEN"), "${{ secrets.GITHUB_TOKEN }}")
        self.assertEqual(pub_env.get("GH_REPO"), "${{ github.repository }}")
        self.assertEqual(pub_env.get("TAG"), "${{ needs.plan.outputs.tag }}")
        self.assertEqual(pub_env.get("TITLE"), "${{ needs.plan.outputs.title }}")
        self.assertEqual(pub_env.get("TARGET_SHA"), "${{ github.sha }}")

        pub_prior_runs = "\n".join(
            _non_comment_lines(step["run"])
            for step in pub_steps[:pub_step_idx]
            if isinstance(step.get("run"), str)
        )
        self.assertIn("auto-release.py stage", pub_prior_runs)
        self.assertIn("sha256sum -c --strict SHA256SUMS", pub_prior_runs)
        self.assertIn("auto-release.py notes", pub_prior_runs)

        pub_run = _non_comment_lines(publish_step["run"])
        self.assertIn("--draft", pub_run)
        self.assertIn("--target", pub_run)
        self.assertIn("--title", pub_run)
        self.assertIn("--notes-file", pub_run)
        self.assertNotIn("--verify-tag", pub_run)
        self.assertIn("gh release delete", pub_run)
        for asset in ("dist/antigravity-update", "dist/install.sh", "dist/SHA256SUMS"):
            self.assertIn(asset, pub_run)
        self.assertIn("gh release view", pub_run)
        self.assertRegex(pub_run, r"\bgh\s+release\s+edit\b[^\n]*--draft=false[^\n]*--latest\b")
        create_idx = pub_run.index("gh release create")
        verify_view_idx = pub_run.index("gh release view", create_idx)
        edit_idx = pub_run.index("gh release edit", verify_view_idx)
        self.assertLess(
            create_idx,
            verify_view_idx,
            "Draft release assets must be verified after gh release create",
        )
        self.assertLess(
            verify_view_idx,
            edit_idx,
            "Draft release must be promoted only after asset verification",
        )

    def test_upstream_smoke_test_workflow_structure_and_permissions(self) -> None:
        wf = _load_workflow(SMOKE_WORKFLOW)
        triggers = _workflow_triggers(wf)

        schedule = triggers.get("schedule")
        self.assertIsInstance(schedule, list)
        self.assertTrue(
            any(isinstance(entry, dict) and bool(entry.get("cron")) for entry in schedule),
            "Upstream smoke test must define a cron schedule",
        )
        dispatch_inputs = triggers["workflow_dispatch"]["inputs"]
        self.assertEqual(dispatch_inputs["resolve_only"]["type"], "boolean")
        self.assertIs(dispatch_inputs["resolve_only"]["default"], False)

        concurrency = wf.get("concurrency")
        self.assertIsInstance(concurrency, dict)
        group = str(concurrency.get("group", ""))
        self.assertIn("upstream-smoke-test", group)
        self.assertIn("github.event_name", group)
        self.assertIn("resolve_only", group)
        self.assertIs(concurrency.get("cancel-in-progress"), False)

        jobs = wf["jobs"]
        job = jobs["smoke-test"]
        self.assertEqual(_effective_job_permissions(wf, job), {"contents": "read"})
        self.assertEqual(job.get("runs-on"), "ubuntu-latest")
        timeout = job.get("timeout-minutes")
        self.assertIsInstance(timeout, int)
        self.assertNotIsInstance(timeout, bool)
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 15)

        steps = job["steps"]
        self.assertTrue(_uses_action(steps, "actions/checkout"))
        self.assertTrue(_uses_action(steps, "actions/setup-python"))
        smoke_steps = [
            step
            for step in steps
            if ".github/scripts/upstream-smoke-test.py" in _non_comment_lines(step.get("run") or "")
        ]
        self.assertEqual(len(smoke_steps), 1)
        smoke_step = smoke_steps[0]
        smoke_env = _effective_step_env(wf, job, smoke_step)
        self.assertEqual(smoke_env.get("RESOLVE_ONLY"), "${{ inputs.resolve_only }}")
        self.assertIn("--resolve-only", _non_comment_lines(smoke_step["run"]))

        summary_steps = [
            step
            for step in steps
            if "GITHUB_STEP_SUMMARY" in _non_comment_lines(step.get("run") or "")
        ]
        self.assertEqual(len(summary_steps), 1, "smoke-test job must write to GITHUB_STEP_SUMMARY")
        self.assertIn("always()", str(summary_steps[0].get("if", "")))

        alert_jobs = [
            (name, cfg)
            for name, cfg in jobs.items()
            if name != "smoke-test" and "smoke-test" in _job_transitive_needs(jobs, name)
        ]
        self.assertEqual(len(alert_jobs), 1, "Expected a scheduled failure/recovery alert job")
        alert_name, alert_job = alert_jobs[0]
        self.assertEqual(_effective_job_permissions(wf, alert_job), {"issues": "write"}, alert_name)
        self.assertEqual(alert_job.get("runs-on"), "ubuntu-latest", alert_name)
        alert_timeout = alert_job.get("timeout-minutes")
        self.assertIsInstance(alert_timeout, int, alert_name)
        self.assertNotIsInstance(alert_timeout, bool, alert_name)
        self.assertGreater(alert_timeout, 0, alert_name)
        self.assertLessEqual(alert_timeout, 15, alert_name)

        alert_if = str(alert_job.get("if", ""))
        self.assertIn("always()", alert_if)
        self.assertIn("github.event_name == 'schedule'", alert_if)
        self.assertIn("failure", alert_if)
        self.assertIn("success", alert_if)

        alert_steps = alert_job["steps"]
        self.assertTrue(alert_steps)
        alert_env = _effective_step_env(wf, alert_job, alert_steps[0])
        self.assertIn(
            alert_env.get("GH_TOKEN"),
            {"${{ github.token }}", "${{ secrets.GITHUB_TOKEN }}"},
        )
        self.assertEqual(alert_env.get("GH_REPO"), "${{ github.repository }}")
        self.assertEqual(alert_env.get("SMOKE_RESULT"), "${{ needs.smoke-test.result }}")
        alert_runs = _non_comment_lines(
            "\n".join(step["run"] for step in alert_steps if isinstance(step.get("run"), str))
        )
        self.assertIn("upstream-breakage", alert_runs)
        self.assertIn("gh issue create", alert_runs)
        self.assertIn("gh issue comment", alert_runs)
        self.assertIn("gh issue close", alert_runs)

    def test_ci_workflow_runs_tests_and_lint(self) -> None:
        wf = _load_workflow(CI_WORKFLOW)
        triggers = _workflow_triggers(wf)

        self.assertIn("push", triggers)
        self.assertIn("pull_request", triggers)

        concurrency = wf.get("concurrency")
        self.assertIsInstance(concurrency, dict)
        self.assertIn("github.ref", str(concurrency.get("group", "")))
        cancel = concurrency.get("cancel-in-progress")
        self.assertIsInstance(cancel, str, "CI must only cancel in-progress runs for pull requests")
        self.assertIn("github.event_name == 'pull_request'", cancel)

        jobs = wf["jobs"]
        for job_name, job in jobs.items():
            self.assertEqual(_effective_job_permissions(wf, job), {"contents": "read"}, job_name)
            self.assertEqual(job.get("runs-on"), "ubuntu-latest", job_name)
            timeout = job.get("timeout-minutes")
            self.assertIsInstance(timeout, int, job_name)
            self.assertNotIsInstance(timeout, bool, job_name)
            self.assertGreater(timeout, 0, job_name)
            self.assertLessEqual(timeout, 10, job_name)

        test_job = jobs["test"]
        python_versions = {str(v) for v in test_job["strategy"]["matrix"]["python-version"]}
        self.assertTrue({"3.10", "3.11", "3.12", "3.13", "3.14"}.issubset(python_versions))
        self.assertTrue(_uses_action(test_job["steps"], "actions/checkout"))
        test_pythons = _steps_using_action(test_job["steps"], "actions/setup-python")
        self.assertEqual(len(test_pythons), 1)
        test_py_with = test_pythons[0].get("with") or {}
        self.assertEqual(test_py_with.get("cache"), "pip")
        self.assertEqual(test_py_with.get("cache-dependency-path"), "requirements-test.txt")
        test_scripts = _non_comment_lines(
            "\n".join(step["run"] for step in test_job["steps"] if isinstance(step.get("run"), str))
        )
        self.assertRegex(
            test_scripts,
            r"\bpip\s+install\b[^\n]*--require-hashes[^\n]*-r\s+requirements-test\.txt\b",
        )
        self.assertNotIn("requirements-dev.txt", test_scripts)
        self.assertNotIn("requirements-lint.txt", test_scripts)
        self.assertNotIn("ruff", test_scripts)
        self.assertTrue(_has_test_suite(test_scripts), "CI test job must run test suite")

        lint_job = jobs["lint"]
        self.assertTrue(_uses_action(lint_job["steps"], "actions/checkout"))
        lint_pythons = _steps_using_action(lint_job["steps"], "actions/setup-python")
        self.assertEqual(len(lint_pythons), 1)
        lint_py_with = lint_pythons[0].get("with") or {}
        self.assertEqual(lint_py_with.get("cache"), "pip")
        self.assertEqual(lint_py_with.get("cache-dependency-path"), "requirements-lint.txt")
        lint_scripts = _non_comment_lines(
            "\n".join(step["run"] for step in lint_job["steps"] if isinstance(step.get("run"), str))
        )
        self.assertRegex(
            lint_scripts,
            r"\bpip\s+install\b[^\n]*--require-hashes[^\n]*-r\s+requirements-lint\.txt\b",
        )
        self.assertNotIn("requirements-dev.txt", lint_scripts)
        self.assertNotIn("requirements-test.txt", lint_scripts)
        self.assertNotIn("PyYAML", lint_scripts)
        self.assertTrue(_has_lint_suite(lint_scripts), "CI lint job must run lint suite")

    def test_codeql_workflow_structure_and_permissions(self) -> None:
        wf = _load_workflow(CODEQL_WORKFLOW)
        triggers = _workflow_triggers(wf)

        self.assertIn("push", triggers)
        self.assertIn("pull_request", triggers)
        schedule = triggers.get("schedule")
        self.assertIsInstance(schedule, list)
        self.assertTrue(
            any(isinstance(entry, dict) and bool(entry.get("cron")) for entry in schedule),
            "CodeQL workflow must define a cron schedule",
        )

        self.assertEqual(wf.get("permissions"), {})
        concurrency = wf.get("concurrency")
        self.assertIsInstance(concurrency, dict)
        group = str(concurrency.get("group", ""))
        self.assertIn("github.event_name", group)
        self.assertIn("github.ref", group)
        cancel = concurrency.get("cancel-in-progress")
        self.assertIsInstance(cancel, str, "CodeQL must only cancel in-progress runs for pull requests")
        self.assertIn("github.event_name == 'pull_request'", cancel)

        job = wf["jobs"]["analyze"]
        self.assertEqual(
            _effective_job_permissions(wf, job),
            {"actions": "read", "contents": "read", "security-events": "write"},
        )
        self.assertEqual(job.get("runs-on"), "ubuntu-latest")
        timeout = job.get("timeout-minutes")
        self.assertIsInstance(timeout, int)
        self.assertNotIsInstance(timeout, bool)
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 15)

        steps = job["steps"]
        self.assertTrue(_uses_action(steps, "actions/checkout"))
        init_steps = _steps_using_action(steps, "github/codeql-action/init")
        self.assertEqual(len(init_steps), 1)
        analyze_steps = _steps_using_action(steps, "github/codeql-action/analyze")
        self.assertEqual(len(analyze_steps), 1)

        matrix_langs = {
            str(lang)
            for lang in (job.get("strategy", {}).get("matrix", {}).get("language") or [])
        }
        init_langs = str((init_steps[0].get("with") or {}).get("languages", ""))
        if matrix_langs:
            self.assertTrue({"python", "actions"}.issubset(matrix_langs))
            self.assertIn("matrix.language", init_langs)
            if len(matrix_langs) > 1:
                analyze_category = str((analyze_steps[0].get("with") or {}).get("category", ""))
                self.assertIn(
                    "matrix.language",
                    analyze_category,
                    "Multi-language CodeQL matrix must set a distinct SARIF category per language",
                )
        else:
            self.assertIn("python", init_langs)
            self.assertIn("actions", init_langs)

    def test_dependabot_configuration(self) -> None:
        cfg = _load_yaml_mapping(DEPENDABOT_CONFIG)
        self.assertEqual(cfg.get("version"), 2)
        updates = cfg.get("updates")
        self.assertIsInstance(updates, list)

        by_ecosystem = {
            entry["package-ecosystem"]: entry
            for entry in updates
            if isinstance(entry, dict) and "package-ecosystem" in entry
        }
        self.assertTrue({"github-actions", "pip"}.issubset(by_ecosystem))

        for eco in ("github-actions", "pip"):
            entry = by_ecosystem[eco]
            with self.subTest(ecosystem=eco):
                commit_msg = entry.get("commit-message")
                self.assertIsInstance(commit_msg, dict)
                self.assertIn(commit_msg.get("prefix"), _CONVENTIONAL_PREFIXES)
                self.assertEqual(commit_msg.get("prefix"), "chore")
                self.assertEqual(commit_msg.get("include"), "scope")

                cooldown = entry.get("cooldown")
                self.assertIsInstance(cooldown, dict)
                default_days = cooldown.get("default-days")
                self.assertIsInstance(default_days, int)
                self.assertNotIsInstance(default_days, bool)
                self.assertGreaterEqual(default_days, 7)

                groups = entry.get("groups")
                self.assertIsInstance(groups, dict)
                self.assertTrue(groups)
                all_update_types: set[str] = set()
                for group_cfg in groups.values():
                    self.assertIsInstance(group_cfg, dict)
                    all_update_types.update(group_cfg.get("update-types") or [])
                self.assertTrue({"minor", "patch"}.issubset(all_update_types))

    def test_pages_workflow_structure_and_permissions(self) -> None:
        wf = _load_workflow(PAGES_WORKFLOW)
        triggers = _workflow_triggers(wf)
        self.assertIn("push", triggers)
        self.assertIn("workflow_dispatch", triggers)
        self.assertIn("workflow_run", triggers)
        self.assertEqual(wf.get("permissions"), {})

        concurrency = wf.get("concurrency")
        self.assertIsInstance(concurrency, dict)
        self.assertIs(concurrency.get("cancel-in-progress"), False)

        jobs = wf["jobs"]
        build_job = jobs["build"]
        deploy_job = jobs["deploy"]
        for job_name, job in (("build", build_job), ("deploy", deploy_job)):
            self.assertEqual(job.get("runs-on"), "ubuntu-latest", job_name)
            timeout = job.get("timeout-minutes")
            self.assertIsInstance(timeout, int, job_name)
            self.assertNotIsInstance(timeout, bool, job_name)
            self.assertGreater(timeout, 0, job_name)
            self.assertLessEqual(timeout, 10, job_name)
        self.assertEqual(_effective_job_permissions(wf, build_job), {"contents": "read"})
        self.assertIn("head_branch == 'main'", str(build_job.get("if", "")))
        self.assertEqual(
            _effective_job_permissions(wf, deploy_job),
            {"pages": "write", "id-token": "write"},
        )
        self.assertEqual(deploy_job.get("needs"), "build")
        self.assertEqual((deploy_job.get("environment") or {}).get("name"), "github-pages")
        self.assertTrue(_uses_action(build_job["steps"], "actions/checkout"))
        self.assertTrue(_uses_action(build_job["steps"], "actions/setup-python"))
        self.assertTrue(_uses_action(build_job["steps"], "actions/upload-pages-artifact"))
        self.assertTrue(_uses_action(deploy_job["steps"], "actions/deploy-pages"))

    def test_site_build_and_assets_are_valid(self) -> None:
        import importlib.util
        import urllib.request

        spec = importlib.util.spec_from_file_location("build_site_mod", BUILD_SITE_SCRIPT)
        assert spec is not None and spec.loader is not None
        build_site_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build_site_mod)

        # Revision tag keeps upstream app version from title rather than revision number
        self.assertEqual(
            build_site_mod.parse_release_metadata(
                {
                    "tag_name": "v2.43.1.1",
                    "name": "Antigravity 2.43.1 (IDE 2.10.0) — revision 1",
                }
            ),
            ("v2.43.1.1", "2.43.1", "2.10.0"),
        )

        # Redirect handler blocks HTTPS->HTTP downgrade and strips Authorization cross-origin
        handler = build_site_mod._HttpsOnlyRedirectHandler()
        orig_req = urllib.request.Request(
            "https://api.github.com/repos/snaplyze/antigravity-fedora/releases/latest",
            headers={"Authorization": "Bearer secret"},
        )
        with self.assertRaises(ValueError):
            handler.redirect_request(orig_req, None, 302, "Found", {}, "http://evil.example/x")
        closed = {"flag": False}

        class _DummyFP:
            def close(self) -> None:
                closed["flag"] = True

        with self.assertRaises(ValueError):
            handler.redirect_request(
                orig_req, _DummyFP(), 302, "Found", {}, "http://evil.example/x"
            )
        self.assertTrue(closed["flag"])
        cross_req = handler.redirect_request(
            orig_req, None, 302, "Found", {}, "https://other.example/x"
        )
        assert cross_req is not None
        self.assertNotIn("authorization", {k.lower() for k in cross_req.headers})
        self.assertNotIn("authorization", {k.lower() for k in cross_req.unredirected_hdrs})

        # Input validation rejects invalid repo, userinfo/control/placeholder pages URL, and symlink out_dir
        with self.assertRaises(ValueError):
            build_site_mod._validate_repo("../bad")
        for bad_url in (
            "http://snaplyze.github.io/antigravity-fedora",
            "https://user:pass@snaplyze.github.io/antigravity-fedora",
            "https://snaplyze.github.io/@APP_VERSION@",
            "https://snaplyze.github.io/antigravity-fedora\n",
        ):
            with self.subTest(bad_url=bad_url), self.assertRaises(ValueError):
                build_site_mod._validate_pages_url(bad_url)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            target_dir = tmp_path / "real"
            target_dir.mkdir()
            link_dir = tmp_path / "link"
            link_dir.symlink_to(target_dir)
            with self.assertRaises(ValueError):
                build_site_mod.build_site(
                    site_dir=SITE_DIR,
                    out_dir=link_dir,
                    repo="snaplyze/antigravity-fedora",
                    pages_url="https://snaplyze.github.io/antigravity-fedora",
                    release_tag="v2.43.1",
                    app_version="2.43.1",
                    ide_version="2.10.0",
                )

            bad_site = tmp_path / "bad_site"
            bad_site.mkdir()
            (bad_site / "index.html.in").write_text("hello @UNKNOWN@", encoding="utf-8")
            with self.assertRaises(ValueError):
                build_site_mod.build_site(
                    site_dir=bad_site,
                    out_dir=tmp_path / "bad_out",
                    repo="snaplyze/antigravity-fedora",
                    pages_url="https://snaplyze.github.io/antigravity-fedora",
                    release_tag="v2.43.1",
                    app_version="2.43.1",
                    ide_version="2.10.0",
                )

            release_json = tmp_path / "release.json"
            release_json.write_text(
                json.dumps(
                    {
                        "tag_name": "v2.43.1",
                        "name": "Antigravity 2.43.1 (IDE 2.10.0)",
                    }
                ),
                encoding="utf-8",
            )
            out_dir = tmp_path / "_site"
            proc = subprocess.run(
                [
                    "python3",
                    str(BUILD_SITE_SCRIPT),
                    "--site-dir",
                    str(SITE_DIR),
                    "--out-dir",
                    str(out_dir),
                    "--repo",
                    "snaplyze/antigravity-fedora",
                    "--release-json",
                    str(release_json),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("tag=v2.43.1", proc.stdout)
            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertNotRegex(index_html, r"@[A-Z0-9_]+@")
            self.assertIn("v2.43.1", index_html)
            self.assertIn("App 2.43.1", index_html)
            self.assertIn("IDE 2.10.0", index_html)
            self.assertNotIn("index.html.in", [p.name for p in out_dir.iterdir()])
            self.assertTrue((out_dir / "styles.css").is_file())
            self.assertTrue((out_dir / "app.js").is_file())
            import xml.etree.ElementTree as ET

            favicon_path = out_dir / "assets" / "favicon.svg"
            root = ET.parse(favicon_path).getroot()
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
            for elem in root.iter():
                local_tag = elem.tag.rsplit("}", 1)[-1].lower()
                self.assertIn(local_tag, {"svg", "image"}, f"Unexpected tag in favicon.svg: {local_tag}")
                for attr, val in elem.attrib.items():
                    local_attr = attr.rsplit("}", 1)[-1].lower()
                    self.assertFalse(local_attr.startswith("on"), f"Inline handler in favicon.svg: {attr}")
                    if local_attr == "href":
                        self.assertTrue(
                            val.startswith("data:image/png;base64,"),
                            "favicon.svg image href must be an embedded PNG data URI",
                        )


class TestReleaseChecksumRoundTrip(ShimTestCase):
    def _generate_sha256sums(self, dist: Path) -> str:
        staged_install = dist / "install.sh"
        if not staged_install.exists():
            shutil.copy2(INSTALL_SH, staged_install)
            os.chmod(staged_install, 0o755)
        gen = subprocess.run(
            ["sha256sum", "antigravity-update", "install.sh"],
            cwd=dist,
            capture_output=True,
            text=True,
            check=True,
        )
        (dist / "SHA256SUMS").write_text(gen.stdout, encoding="utf-8")
        strict_check = subprocess.run(
            ["sha256sum", "-c", "--strict", "SHA256SUMS"],
            cwd=dist,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(strict_check.returncode, 0, strict_check.stderr)
        return gen.stdout

    def _standalone_uninstall(self) -> Path:
        standalone_dir = self.root / "standalone-uninstall"
        standalone_dir.mkdir(exist_ok=True)
        dest = standalone_dir / "uninstall.sh"
        shutil.copy2(UNINSTALL_SH, dest)
        return dest

    def test_sha256sums_matches_cli_and_parser(self) -> None:
        expected_cli_digest = hashlib.sha256(SCRIPT_PATH.read_bytes()).hexdigest()
        expected_install_digest = hashlib.sha256(INSTALL_SH.read_bytes()).hexdigest()

        dist = self.root / "dist-real"
        dist.mkdir()
        staged_cli = dist / "antigravity-update"
        shutil.copy2(SCRIPT_PATH, staged_cli)
        os.chmod(staged_cli, 0o755)

        generated = self._generate_sha256sums(dist)
        self.assertEqual(cli.parse_sha256sums(generated, "antigravity-update"), expected_cli_digest)
        self.assertEqual(cli.parse_sha256sums(generated, "install.sh"), expected_install_digest)

    def test_install_and_uninstall_shims_accept_generated_sha256sums(self) -> None:
        dist = self.root / "dist-stub"
        dist.mkdir()
        write_stub_cli(dist / "antigravity-update", "release-roundtrip")
        self._generate_sha256sums(dist)
        self.install_mock_curl(dist)

        env = {"ANTIGRAVITY_RELEASE_BASE_URL": "https://releases.example.test/v1.2.3"}

        res_install = self.run_shim(INSTALL_SH, ["--mode", "app", "-y"], env)
        self.assertEqual(res_install.returncode, 0, res_install.stderr)
        installed = self.home / ".local" / "bin" / "antigravity-update"
        self.assertTrue(installed.is_file())
        self.assertEqual(stat.S_IMODE(installed.stat().st_mode), 0o755)
        recorded_install = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded_install["tag"], "release-roundtrip")
        self.assertEqual(recorded_install["argv"], ["install", "--mode", "app", "-y"])
        self.assertEqual(list(self.tmpdir.iterdir()), [])
        self.assertEqual(len(self.read_curl_calls()), 1)

        # Remove installed CLI so standalone uninstall.sh proves it does not persist a binary.
        installed.unlink()
        self.record.unlink()

        res_uninstall = self.run_shim(self._standalone_uninstall(), ["--app", "-y"], env)
        self.assertEqual(res_uninstall.returncode, 0, res_uninstall.stderr)
        recorded_uninstall = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(recorded_uninstall["tag"], "release-roundtrip")
        self.assertEqual(recorded_uninstall["argv"], ["uninstall", "--app", "-y"])
        self.assertFalse(installed.exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])
        self.assertEqual(len(self.read_curl_calls()), 2)

    def test_install_and_uninstall_shims_reject_corrupted_sha256sums(self) -> None:
        dist = self.root / "dist-corrupt"
        dist.mkdir()
        write_stub_cli(dist / "antigravity-update", "should-not-run")
        generated = self._generate_sha256sums(dist)
        corrupted_lines: list[str] = []
        for line in generated.splitlines():
            if line.endswith("  antigravity-update"):
                flipped = "1" if line[0] != "1" else "0"
                corrupted_lines.append(flipped + line[1:])
            else:
                corrupted_lines.append(line)
        (dist / "SHA256SUMS").write_text("\n".join(corrupted_lines) + "\n", encoding="utf-8")
        self.install_mock_curl(dist)

        env = {"ANTIGRAVITY_RELEASE_BASE_URL": "https://releases.example.test/v1.2.3"}

        res_install = self.run_shim(INSTALL_SH, ["--mode", "app", "-y"], env)
        self.assertNotEqual(res_install.returncode, 0)
        self.assertIn("SHA-256", res_install.stderr)
        self.assertFalse(self.record.exists())
        self.assertFalse((self.home / ".local" / "bin" / "antigravity-update").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

        res_uninstall = self.run_shim(self._standalone_uninstall(), ["--app", "-y"], env)
        self.assertNotEqual(res_uninstall.returncode, 0)
        self.assertIn("SHA-256", res_uninstall.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])


class TestUpstreamSmokeTestScript(unittest.TestCase):
    hub_tarball: bytes
    ide_tarball: bytes
    ide_sha256: str
    hub_x64_url: str
    hub_arm64_url: str
    ide_x64_url: str
    ide_arm64_url: str

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.hub_tarball = build_hub_tarball(nested_icon=True)
        cls.ide_tarball = build_ide_tarball()
        cls.ide_sha256 = hashlib.sha256(cls.ide_tarball).hexdigest()

        cls.hub_x64_url = (
            f"{cli.HUB_DOWNLOAD_BASE}/2.40.0-1001/linux-x64/Antigravity.tar.gz"
        )
        cls.hub_arm64_url = (
            f"{cli.HUB_DOWNLOAD_BASE}/2.40.0-1001/linux-arm/Antigravity.tar.gz"
        )
        cls.ide_x64_url = (
            "https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/"
            "1.25.0-2002/linux-x64/Antigravity%20IDE.tar.gz"
        )
        cls.ide_arm64_url = (
            "https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/"
            "1.25.0-2002/linux-arm/Antigravity%20IDE.tar.gz"
        )

    def _make_mock_urlopen(
        self,
        *,
        ide_sha_override: str | None = None,
        head_405_urls: set[str] | None = None,
        fail_urls: dict[str, int] | None = None,
        hub_tarball: bytes | None = None,
        ide_tarball: bytes | None = None,
        omit_content_length_urls: set[str] | None = None,
        on_request: Any | None = None,
    ):
        import threading

        head_405 = head_405_urls or set()
        failures = fail_urls or {}
        omit_cl = omit_content_length_urls or set()
        hub_bytes = self.hub_tarball if hub_tarball is None else hub_tarball
        ide_bytes = self.ide_tarball if ide_tarball is None else ide_tarball
        ide_sha = ide_sha_override or (
            self.ide_sha256 if ide_tarball is None else hashlib.sha256(ide_bytes).hexdigest()
        )
        calls: list[tuple[str, str, str | None]] = []
        calls_lock = threading.Lock()

        json_routes = {
            cli.HUB_RELEASES_URL: json.dumps(
                [{"version": "2.40.0", "execution_id": "1001"}]
            ).encode("utf-8"),
            cli.IDE_RELEASES_URL: json.dumps(
                [{"version": "1.25.0", "execution_id": "2002"}]
            ).encode("utf-8"),
            cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64"): json.dumps(
                {
                    "url": self.ide_x64_url,
                    "sha256hash": ide_sha,
                }
            ).encode("utf-8"),
            cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-arm64"): json.dumps(
                {
                    "url": self.ide_arm64_url,
                    "sha256hash": ide_sha,
                }
            ).encode("utf-8"),
        }
        tarball_routes = {
            self.hub_x64_url: hub_bytes,
            self.hub_arm64_url: hub_bytes,
            self.ide_x64_url: ide_bytes,
            self.ide_arm64_url: ide_bytes,
        }

        def fake_urlopen(req: Any, timeout: int = 30, context: Any = None) -> FakeResponse:
            url = req.full_url
            method = req.get_method()
            range_hdr = req.get_header("Range")
            with calls_lock:
                calls.append((method, url, range_hdr))

            if on_request is not None:
                on_request(method, url, range_hdr)

            if url in failures:
                raise urllib.error.HTTPError(
                    url, failures[url], "mock error", {}, io.BytesIO(b"")
                )

            if url in json_routes:
                return FakeResponse(json_routes[url], status=200)

            if url in tarball_routes:
                data = tarball_routes[url]
                if method == "HEAD":
                    if url in head_405:
                        raise urllib.error.HTTPError(
                            url, 405, "Method Not Allowed", {}, io.BytesIO(b"")
                        )
                    return FakeResponse(
                        b"",
                        status=200,
                        headers={"Content-Length": str(len(data))},
                    )
                if method == "GET" and range_hdr == "bytes=0-0":
                    return FakeResponse(
                        data[:1],
                        status=206,
                        headers={"Content-Length": "1"},
                    )
                headers = {} if url in omit_cl else {"Content-Length": str(len(data))}
                return FakeResponse(
                    data,
                    status=200,
                    headers=headers,
                )

            raise AssertionError(f"Unexpected URL requested: {method} {url}")

        return fake_urlopen, calls

    def test_happy_path_all_variants(self) -> None:
        urlopen, calls = self._make_mock_urlopen()
        buf = io.StringIO()

        rc = smoke_test.main(["--variant", "all"], urlopen=urlopen, out=buf, cli=cli)
        output = buf.getvalue()

        self.assertEqual(rc, 0, output)
        self.assertIn("[PASS] app:", output)
        self.assertIn("[PASS] ide:", output)
        self.assertLess(output.index("[PASS] app:"), output.index("[PASS] ide:"))
        self.assertIn(("HEAD", self.hub_arm64_url, None), calls)
        self.assertIn(("HEAD", self.ide_arm64_url, None), calls)
        self.assertIn(("GET", self.hub_x64_url, None), calls)
        self.assertIn(("GET", self.ide_x64_url, None), calls)
        self.assertEqual(sum(1 for _, u, _ in calls if u == cli.HUB_RELEASES_URL), 1)
        self.assertEqual(sum(1 for _, u, _ in calls if u == cli.IDE_RELEASES_URL), 1)

    def test_resolve_only_and_http_405_range_fallback(self) -> None:
        urlopen, calls = self._make_mock_urlopen(
            head_405_urls={self.hub_arm64_url, self.ide_x64_url}
        )
        buf = io.StringIO()

        rc = smoke_test.main(
            ["--variant", "all", "--resolve-only"],
            urlopen=urlopen,
            out=buf,
            cli=cli,
        )
        output = buf.getvalue()

        self.assertEqual(rc, 0, output)
        self.assertIn("[PASS] app:", output)
        self.assertIn("[PASS] ide:", output)
        self.assertLess(output.index("[PASS] app:"), output.index("[PASS] ide:"))
        self.assertIn("(resolve-only)", output)
        self.assertIn(("GET", self.hub_arm64_url, "bytes=0-0"), calls)
        self.assertIn(("GET", self.ide_x64_url, "bytes=0-0"), calls)
        self.assertEqual(sum(1 for _, u, _ in calls if u == cli.HUB_RELEASES_URL), 1)
        self.assertEqual(sum(1 for _, u, _ in calls if u == cli.IDE_RELEASES_URL), 1)
        # Ensure no full tarball GET occurred.
        full_tarball_gets = [
            (m, u)
            for m, u, r in calls
            if m == "GET" and u.endswith(".tar.gz") and r is None
        ]
        self.assertEqual(full_tarball_gets, [])

    def test_releases_endpoints_fetched_once_per_variant(self) -> None:
        metadata_urls = {
            cli.HUB_RELEASES_URL,
            cli.IDE_RELEASES_URL,
            cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64"),
            cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-arm64"),
        }
        for argv in (["--variant", "all"], ["--variant", "all", "--resolve-only"]):
            with self.subTest(argv=argv):
                urlopen, calls = self._make_mock_urlopen()
                buf = io.StringIO()
                rc = smoke_test.main(argv, urlopen=urlopen, out=buf, cli=cli)
                self.assertEqual(rc, 0, buf.getvalue())

                meta_calls = [u for _, u, _ in calls if u in metadata_urls]
                self.assertEqual(len(meta_calls), 4, meta_calls)
                self.assertEqual(meta_calls.count(cli.HUB_RELEASES_URL), 1)
                self.assertEqual(meta_calls.count(cli.IDE_RELEASES_URL), 1)
                self.assertEqual(
                    meta_calls.count(cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")),
                    1,
                )
                self.assertEqual(
                    meta_calls.count(cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-arm64")),
                    1,
                )

    def test_open_url_supports_method_and_extra_headers(self) -> None:
        seen_requests: list[Any] = []

        def fake_urlopen(req: Any, timeout: int = 30, context: Any = None) -> FakeResponse:
            seen_requests.append(req)
            return FakeResponse(b"x", status=206)

        with cli._open_url(
            "https://example.com/archive.tar.gz",
            urlopen=fake_urlopen,
            accept="application/octet-stream",
            method="GET",
            extra_headers={"Range": "bytes=0-0"},
        ) as resp:
            self.assertEqual(resp.status, 206)

        self.assertEqual(len(seen_requests), 1)
        req = seen_requests[0]
        self.assertEqual(req.get_method(), "GET")
        self.assertEqual(req.get_header("User-agent"), f"antigravity-update/{cli.VERSION}")
        self.assertEqual(req.get_header("Accept"), "application/octet-stream")
        self.assertEqual(req.get_header("Range"), "bytes=0-0")

        with cli._open_url(
            "https://example.com/archive.tar.gz",
            urlopen=fake_urlopen,
            method="HEAD",
        ) as resp:
            self.assertEqual(resp.status, 206)
        self.assertEqual(len(seen_requests), 2)
        self.assertEqual(seen_requests[1].get_method(), "HEAD")

    def test_resolve_upstream_for_machines_edge_cases(self) -> None:
        urlopen_never, calls_never = self._make_mock_urlopen()
        self.assertEqual(
            cli.resolve_upstream_for_machines("app", (), urlopen=urlopen_never),
            {},
        )
        self.assertEqual(calls_never, [])

        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream_for_machines("app", ("riscv64",), urlopen=urlopen_never)
        with self.assertRaises(cli.UpdaterError):
            cli.resolve_upstream_for_machines("invalid", ("x86_64",), urlopen=urlopen_never)
        self.assertEqual(calls_never, [])

        urlopen_dup, calls_dup = self._make_mock_urlopen()
        dup_res = cli.resolve_upstream_for_machines(
            "ide", ("x86_64", "x86_64"), urlopen=urlopen_dup
        )
        self.assertEqual(list(dup_res.keys()), ["x86_64"])
        self.assertEqual(
            [url for _m, url, _r in calls_dup].count(cli.IDE_RELEASES_URL), 1
        )
        self.assertEqual(
            [url for _m, url, _r in calls_dup].count(
                cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-x64")
            ),
            1,
        )

        urlopen_nodl, calls_nodl = self._make_mock_urlopen()
        nodl_res = cli.resolve_upstream_for_machines(
            "ide", ("x86_64", "aarch64"), urlopen=urlopen_nodl, include_download=False
        )
        self.assertEqual(list(nodl_res.keys()), ["x86_64", "aarch64"])
        self.assertEqual(nodl_res["x86_64"].url, "")
        self.assertEqual(nodl_res["aarch64"].url, "")
        self.assertEqual([url for _m, url, _r in calls_nodl], [cli.IDE_RELEASES_URL])

    def test_probe_url_reachable_rejects_https_to_http_redirect_downgrade(self) -> None:
        import email.message
        import urllib.request
        import urllib.response
        from unittest import mock

        redirect_headers = email.message.Message()
        redirect_headers["Location"] = "http://insecure.example.com/Antigravity.tar.gz"
        redirect_methods: list[str] = []

        def fake_https_redirect(_self: Any, req: Any) -> Any:
            redirect_methods.append(req.get_method())
            resp = urllib.response.addinfourl(
                io.BytesIO(b""),
                redirect_headers,
                "https://example.com/start",
                code=302,
            )
            resp.msg = "Found"
            return resp

        with (
            mock.patch.object(urllib.request.HTTPSHandler, "https_open", fake_https_redirect),
            self.assertRaises(cli.UpdaterError) as ctx,
        ):
            smoke_test.probe_url_reachable(cli, "https://example.com/start")
        self.assertIn("Refusing non-HTTPS URL", str(ctx.exception))
        self.assertEqual(redirect_methods, ["HEAD"])

        # Also prove 405 HEAD -> Range GET fallback rejects HTTPS->HTTP downgrade.
        def fake_head_405_then_redirect(_self: Any, req: Any) -> Any:
            if req.get_method() == "HEAD":
                raise urllib.error.HTTPError(
                    req.full_url,
                    405,
                    "Method Not Allowed",
                    email.message.Message(),
                    io.BytesIO(b""),
                )
            return fake_https_redirect(_self, req)

        with (
            mock.patch.object(
                urllib.request.HTTPSHandler, "https_open", fake_head_405_then_redirect
            ),
            self.assertRaises(cli.UpdaterError) as fallback_ctx,
        ):
            smoke_test.probe_url_reachable(cli, "https://example.com/start")
        self.assertIn("Refusing non-HTTPS URL", str(fallback_ctx.exception))

        # Direct non-HTTPS URL and unexpected HTTP status also raise UpdaterError.
        with self.assertRaises(cli.UpdaterError) as http_ctx:
            smoke_test.probe_url_reachable(cli, "http://insecure.example.com/file.tar.gz")
        self.assertIn("Refusing non-HTTPS URL", str(http_ctx.exception))

        with self.assertRaises(cli.UpdaterError) as status_ctx:
            smoke_test.probe_url_reachable(
                cli,
                "https://example.com/no-content",
                urlopen=lambda _req, timeout=30, context=None: FakeResponse(b"", status=204),
            )
        self.assertIn("Unexpected HTTP status 204", str(status_ctx.exception))

    def test_missing_binary_in_extracted_bundle_fails(self) -> None:
        bad_hub = build_hub_tarball(binary_name="wrong-hub-bin", nested_icon=True)
        bad_ide = build_ide_tarball(binary_name="wrong-ide-bin")

        for variant, expected_message in (
            (
                "app",
                "Expected binary 'antigravity-app' or 'antigravity' not found in extracted archive",
            ),
            ("ide", "Expected binary 'antigravity-ide' not found in extracted archive"),
        ):
            with self.subTest(variant=variant):
                urlopen, _ = self._make_mock_urlopen(
                    hub_tarball=bad_hub,
                    ide_tarball=bad_ide,
                )
                buf = io.StringIO()
                rc = smoke_test.main(["--variant", variant], urlopen=urlopen, out=buf, cli=cli)
                output = buf.getvalue()
                self.assertEqual(rc, 1)
                self.assertIn(f"[FAIL] {variant}:", output)
                self.assertIn(expected_message, output)

        # Legacy app bundles using the pre-2.42 binary name remain accepted by the smoke test.
        legacy_urlopen, _ = self._make_mock_urlopen(
            hub_tarball=build_hub_tarball(binary_name="antigravity", nested_icon=True),
        )
        legacy_out = io.StringIO()
        legacy_rc = smoke_test.main(
            ["--variant", "app"], urlopen=legacy_urlopen, out=legacy_out, cli=cli
        )
        self.assertEqual(legacy_rc, 0, legacy_out.getvalue())
        self.assertIn("[PASS] app:", legacy_out.getvalue())

        # Symlinked binary in extracted bundle is also rejected by smoke test
        sym_buf = io.BytesIO()
        with tarfile.open(fileobj=sym_buf, mode="w:gz") as tf:
            real_bin = b"#!/bin/sh\n"
            info_real = tarfile.TarInfo("Antigravity IDE/real-bin")
            info_real.size = len(real_bin)
            info_real.mode = 0o755
            tf.addfile(info_real, io.BytesIO(real_bin))

            sym_bin = tarfile.TarInfo("Antigravity IDE/antigravity-ide")
            sym_bin.type = tarfile.SYMTYPE
            sym_bin.linkname = "real-bin"
            tf.addfile(sym_bin)

            png = b"\x89PNG\r\n\x1a\nfake"
            icon_info = tarfile.TarInfo("Antigravity IDE/resources/app/resources/linux/code.png")
            icon_info.size = len(png)
            icon_info.mode = 0o644
            tf.addfile(icon_info, io.BytesIO(png))

        sym_urlopen, _ = self._make_mock_urlopen(ide_tarball=sym_buf.getvalue())
        sym_out = io.StringIO()
        rc_sym = smoke_test.main(["--variant", "ide"], urlopen=sym_urlopen, out=sym_out, cli=cli)
        self.assertEqual(rc_sym, 1)
        self.assertIn(
            "Refusing symlinked binary 'antigravity-ide' in extracted archive",
            sym_out.getvalue(),
        )

    def test_content_length_requirement_driven_by_release_sha256(self) -> None:
        # IDE provides SHA-256, so missing Content-Length still succeeds.
        ide_urlopen, _ = self._make_mock_urlopen(omit_content_length_urls={self.ide_x64_url})
        ide_buf = io.StringIO()
        self.assertEqual(
            smoke_test.main(["--variant", "ide"], urlopen=ide_urlopen, out=ide_buf, cli=cli),
            0,
            ide_buf.getvalue(),
        )

        # App lacks SHA-256, so missing Content-Length must fail.
        app_urlopen, _ = self._make_mock_urlopen(omit_content_length_urls={self.hub_x64_url})
        app_buf = io.StringIO()
        self.assertEqual(
            smoke_test.main(["--variant", "app"], urlopen=app_urlopen, out=app_buf, cli=cli),
            1,
        )
        self.assertIn("Missing Content-Length", app_buf.getvalue())

    def test_parallel_variants_and_intra_variant_concurrency_with_deterministic_output(self) -> None:
        import threading

        # 1. Cross-variant parallelism + deterministic stdout ordering even when ide finishes first.
        variant_barrier = threading.Barrier(2, timeout=5.0)
        ide_done = threading.Event()
        ide_fetches = 0
        ide_lock = threading.Lock()

        def on_cross_variant(method: str, url: str, _range_hdr: str | None) -> None:
            nonlocal ide_fetches
            if url in (cli.HUB_RELEASES_URL, cli.IDE_RELEASES_URL):
                variant_barrier.wait()
            elif url == self.hub_x64_url and method == "GET":
                self.assertTrue(ide_done.wait(timeout=5.0), "IDE did not finish before app")
            elif url in (self.ide_x64_url, self.ide_arm64_url):
                with ide_lock:
                    ide_fetches += 1
                    if ide_fetches == 2:
                        ide_done.set()

        urlopen, _ = self._make_mock_urlopen(on_request=on_cross_variant)
        buf = io.StringIO()
        rc = smoke_test.main(["--variant", "all"], urlopen=urlopen, out=buf, cli=cli)
        lines = buf.getvalue().splitlines()

        self.assertEqual(rc, 0, buf.getvalue())
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith("[PASS] app:"), lines)
        self.assertTrue(lines[1].startswith("[PASS] ide:"), lines)

        # 2. Intra-variant parallelism: probe(aarch64) runs concurrently with download(x86_64).
        intra_barrier = threading.Barrier(2, timeout=5.0)

        def on_intra_variant(method: str, url: str, _range_hdr: str | None) -> None:
            if (method == "HEAD" and url == self.hub_arm64_url) or (
                method == "GET" and url == self.hub_x64_url
            ):
                intra_barrier.wait()

        intra_urlopen, _ = self._make_mock_urlopen(on_request=on_intra_variant)
        intra_buf = io.StringIO()
        self.assertEqual(
            smoke_test.main(["--variant", "app"], urlopen=intra_urlopen, out=intra_buf, cli=cli),
            0,
            intra_buf.getvalue(),
        )

        # 3. Partial failure in parallel mode runs all variants and preserves output order.
        fail_barrier = threading.Barrier(2, timeout=5.0)

        def on_partial_failure(_method: str, url: str, _range_hdr: str | None) -> None:
            if url in (cli.HUB_RELEASES_URL, cli.IDE_RELEASES_URL):
                fail_barrier.wait()

        fail_urlopen, _ = self._make_mock_urlopen(
            fail_urls={cli.IDE_RELEASES_URL: 503},
            on_request=on_partial_failure,
        )
        fail_buf = io.StringIO()
        fail_rc = smoke_test.main(["--variant", "all"], urlopen=fail_urlopen, out=fail_buf, cli=cli)
        fail_lines = fail_buf.getvalue().splitlines()
        self.assertEqual(fail_rc, 1)
        self.assertEqual(len(fail_lines), 2, fail_lines)
        self.assertTrue(fail_lines[0].startswith("[PASS] app:"), fail_lines)
        self.assertTrue(fail_lines[1].startswith("[FAIL] ide:"), fail_lines)

    def test_partial_failure_runs_all_variants(self) -> None:
        urlopen, _ = self._make_mock_urlopen(fail_urls={cli.HUB_RELEASES_URL: 503})
        buf = io.StringIO()

        rc = smoke_test.main(["--variant", "all"], urlopen=urlopen, out=buf, cli=cli)
        output = buf.getvalue()

        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] app:", output)
        self.assertIn("[PASS] ide:", output)
        self.assertLess(output.index("[FAIL] app:"), output.index("[PASS] ide:"))

    def test_ide_sha256_mismatch_fails(self) -> None:
        urlopen, _ = self._make_mock_urlopen(ide_sha_override="0" * 64)
        buf = io.StringIO()

        rc = smoke_test.main(["--variant", "ide"], urlopen=urlopen, out=buf, cli=cli)
        output = buf.getvalue()

        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] ide:", output)
        self.assertIn("SHA-256 mismatch", output)

    def test_aarch64_404_reachability_fails(self) -> None:
        urlopen, calls = self._make_mock_urlopen(fail_urls={self.hub_arm64_url: 404})
        buf = io.StringIO()

        rc = smoke_test.main(["--variant", "app"], urlopen=urlopen, out=buf, cli=cli)
        output = buf.getvalue()

        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] app:", output)
        self.assertIn("404", output)
        arm64_calls = [c for c in calls if c[1] == self.hub_arm64_url]
        self.assertEqual(arm64_calls, [("HEAD", self.hub_arm64_url, None)])

    def test_load_cli_module_loads_real_cli_script(self) -> None:
        import sys

        module_name = "antigravity_update_cli"
        previous = sys.modules.get(module_name)

        def restore_module() -> None:
            if previous is None:
                sys.modules.pop(module_name, None)
            else:
                sys.modules[module_name] = previous

        self.addCleanup(restore_module)
        loaded = smoke_test.load_cli_module()
        self.assertEqual(loaded.VERSION, cli.VERSION)
        self.assertEqual(set(loaded.VARIANTS), set(cli.VARIANTS))

    def test_probe_url_reachable_error_branches(self) -> None:
        import http.client

        # 1. Non-405 HTTP error raises immediately without Range GET fallback
        seen_methods: list[str] = []

        def http_403_urlopen(req: Any, timeout: int = 30, context: Any = None) -> FakeResponse:
            seen_methods.append(req.get_method())
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b""))

        with self.assertRaises(cli.UpdaterError) as err_403:
            smoke_test.probe_url_reachable(
                cli, "https://example.com/forbidden.tar.gz", urlopen=http_403_urlopen
            )
        self.assertIn("HTTP 403", str(err_403.exception))
        self.assertEqual(seen_methods, ["HEAD"])

        # 2. Network error on HEAD raises immediately without Range GET fallback
        seen_methods.clear()

        def urlerror_urlopen(req: Any, timeout: int = 30, context: Any = None) -> FakeResponse:
            seen_methods.append(req.get_method())
            raise urllib.error.URLError("dns lookup failed")

        with self.assertRaises(cli.UpdaterError) as err_net:
            smoke_test.probe_url_reachable(
                cli, "https://example.com/neterr.tar.gz", urlopen=urlerror_urlopen
            )
        self.assertIn("Network error", str(err_net.exception))
        self.assertEqual(seen_methods, ["HEAD"])

        # 3. 405 HEAD -> Range GET returning unexpected status (e.g. 204) fails cleanly
        def fallback_bad_status(req: Any, timeout: int = 30, context: Any = None) -> FakeResponse:
            if req.get_method() == "HEAD":
                raise urllib.error.HTTPError(
                    req.full_url, 405, "Method Not Allowed", {}, io.BytesIO(b"")
                )
            return FakeResponse(b"", status=204)

        with self.assertRaises(cli.UpdaterError) as err_status:
            smoke_test.probe_url_reachable(
                cli, "https://example.com/bad-range.tar.gz", urlopen=fallback_bad_status
            )
        self.assertIn("Unexpected HTTP status 204", str(err_status.exception))
        self.assertIn("via GET", str(err_status.exception))

        # 4. 405 HEAD -> Range GET read(1) raising HTTPException / OSError wraps cleanly
        class FailingReadResp:
            def __init__(self, exc: Exception) -> None:
                self.status = 206
                self._exc = exc

            def read(self, _size: int = -1) -> bytes:
                raise self._exc

            def __enter__(self) -> FailingReadResp:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        for read_exc in (
            http.client.IncompleteRead(b"", 1),
            ConnectionResetError("peer reset"),
        ):
            with self.subTest(read_exc=type(read_exc).__name__):
                def fallback_read_fail(
                    req: Any,
                    timeout: int = 30,
                    context: Any = None,
                    _exc: Exception = read_exc,
                ) -> Any:
                    if req.get_method() == "HEAD":
                        raise urllib.error.HTTPError(
                            req.full_url, 405, "Method Not Allowed", {}, io.BytesIO(b"")
                        )
                    return FailingReadResp(_exc)

                with self.assertRaises(cli.UpdaterError) as err_read:
                    smoke_test.probe_url_reachable(
                        cli, "https://example.com/read-fail.tar.gz", urlopen=fallback_read_fail
                    )
                self.assertIn("via Range GET", str(err_read.exception))

    def test_read_only_workspace_guarantee(self) -> None:
        before = _snapshot_workspace(REPO_ROOT)

        urlopen, _ = self._make_mock_urlopen()
        buf = io.StringIO()
        rc = smoke_test.main(["--variant", "all"], urlopen=urlopen, out=buf, cli=cli)
        self.assertEqual(rc, 0, buf.getvalue())

        after = _snapshot_workspace(REPO_ROOT)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
