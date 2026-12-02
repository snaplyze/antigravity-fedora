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
        smoke_test,
        write_stub_cli,
    )

RELEASE_WORKFLOW = WORKFLOWS_DIR / "release.yml"
SMOKE_WORKFLOW = WORKFLOWS_DIR / "upstream-smoke-test.yml"
CI_WORKFLOW = WORKFLOWS_DIR / "ci.yml"

_ACTION_REF_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[^\s@]+)$")
_SNAPSHOT_SKIP_DIRS = frozenset({".git", "__pycache__", ".venv", ".ruff_cache"})


def _load_workflow(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    assert isinstance(data, dict), f"{path} did not parse to a YAML mapping"
    return data


def _workflow_triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    # PyYAML 1.1 parses bare `on:` as boolean True.
    triggers = workflow.get("on")
    if triggers is None:
        triggers = workflow.get(True)
    assert isinstance(triggers, dict)
    return triggers


def _uses_action(steps: list[dict[str, Any]], prefix: str) -> bool:
    marker = f"{prefix}@"
    for step in steps:
        uses = step.get("uses")
        if isinstance(uses, str) and uses.startswith(marker):
            ref = uses[len(marker) :]
            if _ACTION_REF_RE.fullmatch(ref):
                return True
    return False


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
    covered: set[str] = set()
    for line in _non_comment_lines(scripts).splitlines():
        if re.search(r"\bpython3?\s+-m\s+py_compile\b", line):
            for target in ("antigravity-update", ".github/scripts/upstream-smoke-test.py"):
                if target in line:
                    covered.add(target)
    return covered == {"antigravity-update", ".github/scripts/upstream-smoke-test.py"}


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


class TestWorkflowDefinitions(unittest.TestCase):
    def test_release_workflow_structure_and_permissions(self) -> None:
        wf = _load_workflow(RELEASE_WORKFLOW)
        triggers = _workflow_triggers(wf)

        tags = triggers.get("push", {}).get("tags", [])
        self.assertIn("v*.*.*", tags)

        concurrency = wf.get("concurrency")
        self.assertIsInstance(concurrency, dict)
        self.assertIn("release", str(concurrency.get("group", "")))
        self.assertIs(concurrency.get("cancel-in-progress"), False)

        jobs = wf.get("jobs")
        self.assertIsInstance(jobs, dict)
        self.assertTrue(jobs)

        has_contents_write = False
        all_steps: list[dict[str, Any]] = []
        publish_matches: list[tuple[str, dict[str, Any], int, dict[str, Any]]] = []

        for job_name, job in jobs.items():
            perms = _effective_job_permissions(wf, job)
            self.assertIsNotNone(perms, f"Job {job_name!r} lacks explicit permissions mapping")
            assert perms is not None
            for scope, level in perms.items():
                self.assertIn(level, {"read", "write", "none"}, f"{job_name}: {scope}={level}")
                if level == "write":
                    self.assertEqual(
                        scope,
                        "contents",
                        f"Unexpected write permission {scope!r} on release job {job_name!r}",
                    )
            if perms.get("contents") == "write":
                has_contents_write = True

            self.assertEqual(job.get("runs-on"), "ubuntu-latest", job_name)
            timeout = job.get("timeout-minutes")
            self.assertIsInstance(timeout, int, job_name)
            self.assertNotIsInstance(timeout, bool, job_name)
            self.assertGreater(timeout, 0, job_name)
            self.assertLessEqual(timeout, 10, job_name)

            steps = job.get("steps", [])
            all_steps.extend(steps)
            for idx, step in enumerate(steps):
                run_clean = _non_comment_lines(step.get("run") or "")
                if "gh release create" in run_clean:
                    publish_matches.append((job_name, job, idx, step))

        self.assertTrue(has_contents_write, "At least one release job must have contents: write")
        self.assertTrue(_uses_action(all_steps, "actions/checkout"))
        self.assertTrue(_uses_action(all_steps, "actions/setup-python"))

        all_runs = _non_comment_lines(
            "\n".join(step["run"] for step in all_steps if isinstance(step.get("run"), str))
        )
        self.assertIn("VERSION", all_runs)
        self.assertTrue(
            "GITHUB_REF_NAME" in all_runs or "github.ref_name" in all_runs,
            "Release workflow must validate the pushed git tag against VERSION",
        )
        self.assertRegex(
            all_runs,
            r"\^v(?:\[0-9\]|\\d)\+\\\.(?:\[0-9\]|\\d)\+\\\.(?:\[0-9\]|\\d)\+\$",
            "Release workflow must strictly validate vX.Y.Z tag format",
        )
        self.assertTrue(
            _has_lint_suite(all_runs) and _has_test_suite(all_runs),
            "Release workflow must run pre-release lint and test checks",
        )
        self.assertRegex(all_runs, r"\bsha256sum\b[^\n]*\bantigravity-update\b[^\n]*>\s*SHA256SUMS\b")
        self.assertRegex(all_runs, r"\bsha256sum\s+-c\s+--strict\s+SHA256SUMS\b")

        self.assertEqual(len(publish_matches), 1, "Expected a single gh release create step")
        pub_job_name, pub_job, pub_step_idx, publish_step = publish_matches[0]
        pub_perms = _effective_job_permissions(wf, pub_job)
        assert pub_perms is not None
        self.assertEqual(pub_perms.get("contents"), "write", pub_job_name)
        pub_env = _effective_step_env(wf, pub_job, publish_step)
        self.assertEqual(pub_env.get("GH_TOKEN"), "${{ secrets.GITHUB_TOKEN }}")
        pub_run = _non_comment_lines(publish_step["run"])
        self.assertIn("--verify-tag", pub_run)
        self.assertIn("dist/antigravity-update", pub_run)
        self.assertIn("dist/SHA256SUMS", pub_run)

        needed_jobs = _job_transitive_needs(jobs, pub_job_name)
        prior_runs = "\n".join(
            _non_comment_lines(step["run"])
            for dep_name in needed_jobs
            for step in jobs[dep_name].get("steps", [])
            if isinstance(step.get("run"), str)
        ) + "\n" + "\n".join(
            _non_comment_lines(step["run"])
            for step in pub_job.get("steps", [])[:pub_step_idx]
            if isinstance(step.get("run"), str)
        )
        self.assertTrue(
            _has_lint_suite(prior_runs) and _has_test_suite(prior_runs),
            "Pre-release checks must run before gh release create",
        )
        self.assertIn("VERSION", prior_runs)
        self.assertTrue(
            "GITHUB_REF_NAME" in prior_runs or "github.ref_name" in prior_runs,
            "Tag vs VERSION validation must run before gh release create",
        )
        self.assertRegex(
            prior_runs,
            r"\bsha256sum\b[^\n]*\bantigravity-update\b[^\n]*>\s*SHA256SUMS\b",
            "SHA256SUMS must be generated before gh release create",
        )
        self.assertRegex(
            prior_runs,
            r"\bsha256sum\s+-c\s+--strict\s+SHA256SUMS\b",
            "SHA256SUMS must be verified before gh release create",
        )
        self.assertRegex(
            prior_runs,
            r"\^v(?:\[0-9\]|\\d)\+\\\.(?:\[0-9\]|\\d)\+\\\.(?:\[0-9\]|\\d)\+\$",
            "Tag format validation must run before gh release create",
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
        self.assertIn("upstream-smoke-test", str(concurrency.get("group", "")))
        self.assertIsInstance(concurrency.get("cancel-in-progress"), bool)

        job = wf["jobs"]["smoke-test"]
        self.assertEqual(_effective_job_permissions(wf, job), {"contents": "read"})
        self.assertEqual(job.get("runs-on"), "ubuntu-latest")
        timeout = job.get("timeout-minutes")
        self.assertIsInstance(timeout, int)
        self.assertNotIsInstance(timeout, bool)
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 15)

        steps = job["steps"]
        self.assertTrue(_uses_action(steps, "actions/checkout"))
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

    def test_ci_workflow_runs_tests_and_lint(self) -> None:
        wf = _load_workflow(CI_WORKFLOW)
        triggers = _workflow_triggers(wf)

        self.assertIn("push", triggers)
        self.assertIn("pull_request", triggers)

        concurrency = wf.get("concurrency")
        self.assertIsInstance(concurrency, dict)
        cancel = concurrency.get("cancel-in-progress")
        self.assertTrue(
            cancel is True or (isinstance(cancel, str) and "pull_request" in cancel),
            f"Unexpected CI concurrency cancel-in-progress: {cancel!r}",
        )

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
        self.assertTrue(_uses_action(test_job["steps"], "actions/setup-python"))
        test_scripts = "\n".join(
            step["run"] for step in test_job["steps"] if isinstance(step.get("run"), str)
        )
        self.assertTrue(_has_test_suite(test_scripts), "CI test job must run test suite")

        lint_job = jobs["lint"]
        self.assertTrue(_uses_action(lint_job["steps"], "actions/checkout"))
        self.assertTrue(_uses_action(lint_job["steps"], "actions/setup-python"))
        lint_scripts = "\n".join(
            step["run"] for step in lint_job["steps"] if isinstance(step.get("run"), str)
        )
        self.assertTrue(_has_lint_suite(lint_scripts), "CI lint job must run lint suite")


class TestReleaseChecksumRoundTrip(ShimTestCase):
    def _generate_sha256sums(self, dist: Path) -> str:
        gen = subprocess.run(
            ["sha256sum", "antigravity-update"],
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
        expected_digest = hashlib.sha256(SCRIPT_PATH.read_bytes()).hexdigest()

        dist = self.root / "dist-real"
        dist.mkdir()
        staged_cli = dist / "antigravity-update"
        shutil.copy2(SCRIPT_PATH, staged_cli)
        os.chmod(staged_cli, 0o755)

        generated = self._generate_sha256sums(dist)
        parsed = cli.parse_sha256sums(generated, "antigravity-update")
        self.assertEqual(parsed, expected_digest)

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
        flipped = "1" if generated[0] != "1" else "0"
        (dist / "SHA256SUMS").write_text(flipped + generated[1:], encoding="utf-8")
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
    def setUp(self) -> None:
        self.hub_tarball = build_hub_tarball(nested_icon=True)
        self.ide_tarball = build_ide_tarball()
        self.ide_sha256 = hashlib.sha256(self.ide_tarball).hexdigest()

        self.hub_x64_url = (
            f"{cli.HUB_DOWNLOAD_BASE}/2.40.0-1001/linux-x64/Antigravity.tar.gz"
        )
        self.hub_arm64_url = (
            f"{cli.HUB_DOWNLOAD_BASE}/2.40.0-1001/linux-arm/Antigravity.tar.gz"
        )
        self.ide_x64_url = (
            "https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/"
            "1.25.0-2002/linux-x64/Antigravity%20IDE.tar.gz"
        )
        self.ide_arm64_url = (
            "https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/"
            "1.25.0-2002/linux-arm/Antigravity%20IDE.tar.gz"
        )

    def _make_mock_urlopen(
        self,
        *,
        ide_sha_override: str | None = None,
        head_405_urls: set[str] | None = None,
        fail_urls: dict[str, int] | None = None,
    ):
        head_405 = head_405_urls or set()
        failures = fail_urls or {}
        calls: list[tuple[str, str, str | None]] = []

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
                    "sha256hash": ide_sha_override or self.ide_sha256,
                }
            ).encode("utf-8"),
            cli.IDE_UPDATE_API_TMPL.format(api_arch="linux-arm64"): json.dumps(
                {
                    "url": self.ide_arm64_url,
                    "sha256hash": self.ide_sha256,
                }
            ).encode("utf-8"),
        }
        tarball_routes = {
            self.hub_x64_url: self.hub_tarball,
            self.hub_arm64_url: self.hub_tarball,
            self.ide_x64_url: self.ide_tarball,
            self.ide_arm64_url: self.ide_tarball,
        }

        def fake_urlopen(req: Any, timeout: int = 30, context: Any = None) -> FakeResponse:
            url = req.full_url
            method = req.get_method()
            range_hdr = req.get_header("Range")
            calls.append((method, url, range_hdr))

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
                return FakeResponse(
                    data,
                    status=200,
                    headers={"Content-Length": str(len(data))},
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
        self.assertIn(("HEAD", self.hub_arm64_url, None), calls)
        self.assertIn(("HEAD", self.ide_arm64_url, None), calls)
        self.assertIn(("GET", self.hub_x64_url, None), calls)
        self.assertIn(("GET", self.ide_x64_url, None), calls)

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
        self.assertIn("(resolve-only)", output)
        self.assertIn(("GET", self.hub_arm64_url, "bytes=0-0"), calls)
        self.assertIn(("GET", self.ide_x64_url, "bytes=0-0"), calls)
        # Ensure no full tarball GET occurred.
        full_tarball_gets = [
            (m, u)
            for m, u, r in calls
            if m == "GET" and u.endswith(".tar.gz") and r is None
        ]
        self.assertEqual(full_tarball_gets, [])

    def test_partial_failure_runs_all_variants(self) -> None:
        urlopen, _ = self._make_mock_urlopen(fail_urls={cli.HUB_RELEASES_URL: 503})
        buf = io.StringIO()

        rc = smoke_test.main(["--variant", "all"], urlopen=urlopen, out=buf, cli=cli)
        output = buf.getvalue()

        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] app:", output)
        self.assertIn("[PASS] ide:", output)

    def test_ide_sha256_mismatch_fails(self) -> None:
        urlopen, _ = self._make_mock_urlopen(ide_sha_override="0" * 64)
        buf = io.StringIO()

        rc = smoke_test.main(["--variant", "ide"], urlopen=urlopen, out=buf, cli=cli)
        output = buf.getvalue()

        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] ide:", output)
        self.assertIn("SHA-256 mismatch", output)

    def test_aarch64_404_reachability_fails(self) -> None:
        urlopen, _ = self._make_mock_urlopen(fail_urls={self.hub_arm64_url: 404})
        buf = io.StringIO()

        rc = smoke_test.main(["--variant", "app"], urlopen=urlopen, out=buf, cli=cli)
        output = buf.getvalue()

        self.assertEqual(rc, 1)
        self.assertIn("[FAIL] app:", output)
        self.assertIn("404", output)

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
