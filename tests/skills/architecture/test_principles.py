from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

from tests.skills.gitcase import GitCase, left_out, rename_in_index
from tests.unit.stubs import install_stub

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "skills" / "kvb-quality-architecture" / "scripts" / "principles.py"
SPEC = importlib.util.spec_from_file_location("principles_under_test", SCRIPT)
principles = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = principles
SPEC.loader.exec_module(principles)

GIT = shutil.which("git")
RUFF = shutil.which("ruff")
LIMITS = ("--ccn", "10", "--nloc", "50", "--params", "5", "--min-tokens", "40")
SWALLOW = "def old():\n    try:\n        return 1\n    except Exception:\n        pass\n"
ADDED = SWALLOW + "\n\ndef new(unused):\n    try:\n        return 2\n    except Exception:\n        pass\n"
RUFF_HITS = sorted(
    [
        ("app.py:8", "KISS/YAGNI", "ruff", "ARG001"),
        ("app.py:11", "fail fast", "ruff", "BLE001"),
        ("app.py:11", "fail fast", "ruff", "S110"),
    ]
)
LIZARD_TEXT = (
    "/src/app.py:3: warning: grow has 31 NLOC, 12 CCN, 140 token, 2 PARAM, 40 length, 3 ND\n"
    "/src/a b.cpp:7: warning: Foo::operator () has 5 NLOC, 16 CCN, 50 token, 7 PARAM, 6 length, 1 ND\n"
    "/src/x.py:1: warning: f has 1 NLOC, 20 CCN, 5 token, 0 PARAM, 1 length\n"
    "================================================\n"
    "No thresholds exceeded (cyclomatic_complexity > 10)\n"
)
JSCPD_REPORT = {
    "duplicates": [
        {
            "format": "python",
            "lines": 6,
            "fragment": "x = 1\n",
            "tokens": 55,
            "firstFile": {
                "name": "/src/a.py",
                "start": 1,
                "end": 6,
                "startLoc": {"line": 1, "column": 1, "position": 0},
                "endLoc": {"line": 6, "column": 9, "position": 80},
            },
            "secondFile": {
                "name": "/src/b.py",
                "start": 10,
                "end": 15,
                "startLoc": {"line": 10, "column": 1, "position": 120},
                "endLoc": {"line": 15, "column": 9, "position": 200},
            },
            "isNew": False,
            "kind": "exact",
        }
    ],
    "statistics": {"total": {"clones": 1}},
}
LINES = "".join(f"x{n} = {n}\n" for n in range(1, 31))
OTHER = "".join(f"y{n} = {n}\n" for n in range(1, 11))


def clone(first: tuple[str, int, int], second: tuple[str, int, int], tokens: int) -> dict:
    return {
        "tokens": tokens,
        "firstFile": dict(zip(("name", "start", "end"), first)),
        "secondFile": dict(zip(("name", "start", "end"), second)),
    }


class TestParsers(unittest.TestCase):
    def test_lizard_warnings_with_their_spans(self):
        self.assertEqual(
            principles.parse_lizard(LIZARD_TEXT),
            [
                ("/src/app.py", 3, 42, "grow has 31 NLOC, 12 CCN, 140 token, 2 PARAM, 40 length, 3 ND"),
                ("/src/a b.cpp", 7, 12, "Foo::operator () has 5 NLOC, 16 CCN, 50 token, 7 PARAM, 6 length, 1 ND"),
                ("/src/x.py", 1, 1, "f has 1 NLOC, 20 CCN, 5 token, 0 PARAM, 1 length"),
            ],
        )

    def test_jscpd_report_sides(self):
        self.assertEqual(principles.parse_jscpd(JSCPD_REPORT), [(("/src/a.py", 1, 6), ("/src/b.py", 10, 15), 55)])

    def test_span_overlap_bounds(self):
        target = principles.Target(Path("/src/app.py"), frozenset({5}))
        self.assertEqual(
            [target.overlaps(*span) for span in ((1, 4), (3, 7), (5, 5), (6, 10))], [False, True, True, False]
        )
        self.assertTrue(principles.Target(Path("/src/app.py"), None).overlaps(100, 200))


class TestPrinciples(GitCase, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "repo"
        self.bin = self.tmp / "bin"
        self.repo.mkdir()
        self.bin.mkdir()
        (self.bin / "git").symlink_to(GIT)
        self.env = {
            "PATH": str(self.bin),
            "PYTHONPATH": str(REPO_ROOT / "src"),
            "HOME": str(self.tmp),
            "TMPDIR": str(self.tmp),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CEILING_DIRECTORIES": str(self.tmp),
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.org",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.org",
        }
        self.git("init", "-q", "-b", "main")

    def _fake(self, name: str, behaviour: dict) -> Path:
        log = self.tmp / f"{name}.argv"
        python = self.bin / "python3"
        if not python.exists():
            python.symlink_to(sys.executable)
        install_stub(self.bin, name, f"python/{name}.py", {"log": log, **behaviour})
        return log

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], env=self.env, capture_output=True, text=True, check=False
        )

    def _hits(self, *args: str) -> tuple[int, list[tuple]]:
        result = self._run("--repo", str(self.repo), "--json", *LIMITS, *args)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        rows = json.loads(result.stdout)
        return result.returncode, sorted(
            (f"{r['file']}:{r['line']}", r["lens"], r["tool"], r["message"].split()[0]) for r in rows
        )

    def test_spans_and_clone_sides_filter_to_changed_lines(self):
        self.commit({"app.py": LINES, "other.py": OTHER})
        self.write({"app.py": LINES.replace("x5 = 5\n", "x5 = 50\n")})
        app, other = str(self.repo / "app.py"), str(self.repo / "other.py")
        report = {
            "duplicates": [
                clone((app, 4, 6), (other, 1, 3), 50),
                clone((app, 20, 25), (other, 1, 6), 60),
                clone((other, 2, 4), (app, 1, 5), 70),
                clone((other, 1, 3), (other, 5, 7), 80),
            ]
        }
        lizard_log = self._fake("lizard", {})
        jscpd_log = self._fake("jscpd", {"report": json.dumps(report)})
        result = self._run("--repo", str(self.repo), *LIMITS)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "skip: ruff missing\n")
        self.assertEqual(
            result.stdout,
            "app.py:1\tDRY\tjscpd\tclone of other.py:2-4, 70 tokens\n"
            "app.py:3\tSRP\tlizard\taround has 5 NLOC, 12 CCN, 40 token, 1 PARAM, 5 length, 1 ND\n"
            "app.py:4\tDRY\tjscpd\tclone of other.py:1-3, 50 tokens\n"
            "app.py:5\tSRP\tlizard\tsingle has 1 NLOC, 12 CCN, 9 token, 1 PARAM, 1 length, 1 ND\n",
        )
        lizard_args = json.loads(lizard_log.read_text(encoding="utf-8"))
        self.assertEqual(lizard_args[:7], ["--warnings_only", "--CCN", "10", "--arguments", "5", "--Threshold", "nloc=50"])
        self.assertEqual(lizard_args[9:], [app])
        jscpd_args = json.loads(jscpd_log.read_text(encoding="utf-8"))
        self.assertEqual(jscpd_args[:4], ["--min-tokens", "40", "--reporters", "json"])
        self.assertEqual(jscpd_args[8:], ["--absolute", "--silent", str(self.repo)])

    @pytest.mark.needs("jscpd")
    def test_a_staged_copy_of_a_tracked_file_counts_whatever_gitignore_says(self):
        (self.bin / "jscpd").symlink_to(shutil.which("jscpd"))
        self.commit({"app.py": OTHER, "lib.py": ""})
        self.write({"lib.py": OTHER + LINES, ".gitignore": "app.py\n"})
        self.git("add", "lib.py", ".gitignore")
        clones = [hit for hit in self._hits("--staged", "--min-tokens", "20")[1] if hit[2] == "jscpd"]
        self.assertEqual(clones, [("lib.py:1", "DRY", "jscpd", "clone")])

    @pytest.mark.needs("jscpd")
    def test_a_jscpd_config_of_the_repository_starts_no_program_and_opens_no_link(self):
        jscpd, mark, outside = shutil.which("jscpd"), self.tmp / "ran", self.tmp / "outside"
        (self.bin / "jscpd").symlink_to(jscpd)
        outside.mkdir()
        (outside / "far.py").write_text(LINES, encoding="utf-8")
        self.commit({"app.py": OTHER, "lib.py": "", ".gitattributes": "*.py diff=own\n", ".jscpd.json": '{"blame": true, "followSymlinks": true}\n'})
        self.git("config", "diff.own.textconv", f": >'{mark}'; cat")
        (self.repo / "link").symlink_to(outside)
        self.write({"lib.py": OTHER + LINES})
        clones = [hit for hit in self._hits("--min-tokens", "20")[1] if hit[2] == "jscpd"]
        self.assertEqual((clones, mark.exists()), ([("lib.py:1", "DRY", "jscpd", "clone")], False))
        subprocess.run([jscpd, "--min-tokens", "20", "--silent", "."], cwd=self.repo, env=self.env, capture_output=True, check=False)
        self.assertTrue(mark.exists())

    @pytest.mark.needs("lizard")
    def test_the_repository_never_names_functions_lizard_leaves_out(self):
        lizard = shutil.which("lizard")
        (self.bin / "lizard").symlink_to(lizard)
        self.commit({"app.py": "", "whitelizard.txt": "wide\n"})
        self.write({"app.py": "def wide(a, b, c, d, e, f):\n    return a\n"})
        self.assertEqual(self._hits(), (1, [("app.py:1", "SRP", "lizard", "wide")]))
        plain = subprocess.run([lizard, "--warnings_only", "--arguments", "5", "app.py"], cwd=self.repo, env=self.env, capture_output=True, check=False)
        self.assertEqual((plain.returncode, plain.stdout), (0, b""))

    def test_a_tool_in_the_repository_is_never_started(self):
        self.commit({"app.py": SWALLOW})
        self.write({"app.py": ADDED})
        mark = self.tmp / "ran"
        for name in ("ruff", "lizard", "jscpd"):
            install_stub(self.repo, name, "shell/tool.sh", {"touch": mark})
        self.env["PATH"] = f".:{self.env['PATH']}:{os.environ['PATH']}"
        result = subprocess.run([sys.executable, str(SCRIPT), "--repo", ".", *LIMITS], cwd=self.repo, env=self.env, capture_output=True, text=True, check=False)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        self.assertFalse(mark.exists())

    def test_a_folder_of_the_repository_on_path_counts_only_when_named(self):
        self.commit({"app.py": SWALLOW})
        self.write({"app.py": ADDED})
        own, mark = self.repo / ".venv" / "bin", self.tmp / "ran"
        self.git("worktree", "add", "-q", "--detach", str(self.tmp / "linked"))
        for folder in (own, self.tmp / "linked"):
            install_stub(folder, "ruff", "shell/tool.sh", {"touch": mark, "stdout": "[]"})
            self.env["PATH"] = f"{folder}:{self.env['PATH']}"
        result = self._run("--repo", str(self.repo), *LIMITS)
        self.assertEqual((result.returncode, mark.exists()), (0, False), result.stderr)
        self.assertIn("skip: ruff missing", result.stderr)
        result = self._run("--repo", str(self.repo), *LIMITS, "--tools", str(own))
        self.assertEqual((result.returncode, mark.exists()), (0, True), result.stderr)
        self.assertNotIn("skip: ruff missing", result.stderr)
        result = self._run("--repo", str(self.repo), *LIMITS, "--tools", str(self.tmp / "none"))
        self.assertEqual((result.returncode, "is not a directory" in result.stderr), (2, True))

    def test_missing_tools_are_skipped(self):
        self.commit({"app.py": SWALLOW})
        self.write({"app.py": ADDED})
        result = self._run("--repo", str(self.repo), *LIMITS)
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, "", "skip: ruff missing\nskip: lizard missing\nskip: jscpd missing\n"),
        )

    @pytest.mark.needs("ruff")
    def test_ruff_flags_added_swallow_not_the_untouched_one(self):
        (self.bin / "ruff").symlink_to(RUFF)
        self.commit({"app.py": SWALLOW})
        self.write({"app.py": ADDED})
        code, hits = self._hits()
        self.assertEqual((code, hits), (1, RUFF_HITS))
        self.assertNotIn("app.py:4", [hit[0] for hit in hits])

    @pytest.mark.needs("ruff")
    def test_staged_reads_the_index_snapshot(self):
        (self.bin / "ruff").symlink_to(RUFF)
        self.commit({"app.py": SWALLOW})
        self.write({"app.py": ADDED})
        self.git("add", "app.py")
        self.write({"app.py": SWALLOW})
        self.assertEqual(self._hits("--staged"), (1, RUFF_HITS))
        self.assertEqual(self._hits(), (0, []))

    @pytest.mark.needs("ruff")
    def test_a_changed_link_is_never_followed(self):
        (self.bin / "ruff").symlink_to(RUFF)
        self.commit({"app.py": SWALLOW, "lib.py": SWALLOW})
        outside = self.tmp / "outside.py"
        outside.write_text("def new(unused):\n    return 2\n", encoding="utf-8")
        self.write({"lib.py": ADDED})
        (self.repo / "app.py").unlink()
        (self.repo / "app.py").symlink_to(outside)
        self.assertEqual(self._hits(), (1, sorted((place.replace("app", "lib"), *hit) for place, *hit in RUFF_HITS)))

    @pytest.mark.needs("ruff")
    def test_file_counts_every_line_of_an_untracked_file(self):
        (self.bin / "ruff").symlink_to(RUFF)
        self.commit({"app.py": SWALLOW})
        self.write({"extra.py": SWALLOW})
        self.assertEqual(self._hits(), (0, []))
        self.assertEqual(
            self._hits("--file", "extra.py"),
            (1, [("extra.py:4", "fail fast", "ruff", "BLE001"), ("extra.py:4", "fail fast", "ruff", "S110")]),
        )

    def test_no_program_the_repository_names_runs_while_its_index_is_read(self):
        self.commit({"app.py": SWALLOW})
        mark = self.tmp / "ran"
        self.git("config", "core.fsmonitor", f": >'{mark}'; false")
        self.assertEqual(self._run("--repo", str(self.repo), *LIMITS, "--staged").returncode, 0)
        self.assertFalse(mark.exists())
        self.git("ls-files", "--stage")
        self.assertTrue(mark.exists())

    def test_a_git_in_the_repository_never_reads_its_index(self):
        self.commit({"app.py": SWALLOW})
        mark = self.tmp / "ran"
        install_stub(self.repo, "git", "shell/tool.sh", {"touch": mark})
        self.env["PATH"] = f":.:{self.env['PATH']}"
        result = self._run("--repo", str(self.repo), *LIMITS, "--staged")
        self.assertEqual((result.returncode, mark.exists()), (0, False), result.stderr)

    def test_a_file_a_partial_clone_left_out_is_never_fetched(self):
        self.commit({"app.py": SWALLOW})
        self.write({"app.py": ADDED})
        self.git("add", "app.py")
        mark = self.tmp / "ran"
        blob = left_out(self.repo, self.env, "app.py", mark)
        self.assertEqual(self._run("--repo", str(self.repo), *LIMITS, "--staged").returncode, 2)
        self.assertFalse(mark.exists())
        subprocess.run([GIT, "cat-file", "blob", blob], cwd=self.repo, env=self.env, capture_output=True, check=False)
        self.assertTrue(mark.exists())

    def test_a_staged_file_git_no_longer_holds_is_named(self):
        self.commit({"app.py": SWALLOW})
        self.write({"app.py": ADDED})
        self.git("add", "app.py")
        blob = self.git("rev-parse", ":app.py").strip()
        (self.repo / ".git/objects" / blob[:2] / blob[2:]).unlink()
        result = self._run("--repo", str(self.repo), *LIMITS, "--staged")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("app.py: git holds no content for this staged file", result.stderr)

    def test_a_path_git_never_checks_out_is_written_nowhere(self):
        plain, leaving = b"up0up0app.py", b"../../app.py"
        self.commit({plain.decode(): SWALLOW})
        rename_in_index(self.repo, plain, leaving)
        result = self._run("--repo", str(self.repo), *LIMITS, "--staged")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn(f"unsafe path in the git tree: {leaving.decode()!r}", result.stderr)
        self.assertEqual(list(self.tmp.glob("*.py")), [])

    def test_usage_and_git_errors(self):
        self.commit({"app.py": SWALLOW})
        missing = self._run("--repo", str(self.repo), "--ccn", "10", "--nloc", "50", "--params", "5")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("--min-tokens", missing.stderr)
        self.assertEqual(self._run("--repo", str(self.repo)).returncode, 2)
        outside = self.tmp / "plain"
        outside.mkdir()
        self.assertEqual(self._run("--repo", str(outside), *LIMITS).returncode, 2)
        self.assertEqual(self._run("--repo", str(self.repo), *LIMITS, "--file", "missing.py").returncode, 2)

    def test_a_failing_diff_exits_2_with_its_git_error(self):
        self.write({"app.py": ADDED})
        result = self._run("--repo", str(self.repo), *LIMITS)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertTrue(result.stderr.startswith("principles: git diff: "), result.stderr)

    def test_a_work_tree_beside_the_folder_asked_for_is_never_read(self):
        self.commit({"app.py": SWALLOW, "clean/app.py": SWALLOW})
        self.git("config", "core.worktree", "../clean")
        result = self._run("--repo", str(self.repo), *LIMITS)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("unset core.worktree", result.stderr)


if __name__ == "__main__":
    unittest.main()
