import hashlib
import json
import os
import shutil
import subprocess
import unittest.mock

import pytest

from tests.skills.gitcase import committed, submodule
from tests.unit.needs import CONFIG_HOOKS

from . import support


class TestCoverage(support.SecurityCase):
    def test_a_file_medusa_never_covers_is_named_with_its_limit_and_never_cached(self):
        argv = self.bin / "argv.json"
        folder = self.base / "council" / "security-cache"
        never = "medusa never covers this diff, nothing cached"
        big = "x = 1  # MARK-CRITICAL\n" + "#" * (2 * 1024 * 1024) + "\n"
        cases = (
            ({"big.json": big}, {}, f"{never}: big.json has {len(big)} bytes, over medusa's 2097152 byte file limit", False),
            ({"long.py": "x\n" * 50_000 + "y = 1  # MARK-CRITICAL\n"}, {},
             f"{never}: long.py has 50002 lines, over medusa's 50000 line regex limit", False),
            ({"cr.py": "x\r" * 50_000 + "y = 1  # MARK-CRITICAL\r"}, {},
             f"{never}: cr.py has 50002 lines, over medusa's 50000 line regex limit", False),
            ({"new.py": "x = 1  # MARK-CRITICAL\n"}, {"MEDUSA_FAKE_LOSE": "new.py"},
             f"{never}: medusa took up 1 of 2 files its rules take up", True),
            ({}, {"MEDUSA_FAKE_STDOUT": "⚠️  Skipped TREE/app.py (3 MB exceeds 2 MB limit)\n"},
             f"{never}: Skipped app.py (3 MB exceeds 2 MB limit)", True),
        )
        self.write("app.py", "print(2)\n")
        for files, extra, problem, ran in cases:
            with self.subTest(problem=problem):
                argv.unlink(missing_ok=True)
                for name, text in files.items():
                    self.write(name, text)
                result = self.scan(env={**self.env, **extra})
                self.assertEqual((result.stdout, result.returncode), (f"🛡️ security – ({problem}: {support.HAND})\n", 4))
                self.assertEqual(argv.exists(), ran)
                self.assertEqual(list(folder.glob("*.json")), [])
                for name in files:
                    (self.repo / name).unlink()

    def test_a_type_medusa_never_scans_is_listed_and_the_rest_scored(self):
        argv = self.bin / "argv.json"
        self.write("tpl.conf.j2", "token  # MARK-CRITICAL\n")
        never = "medusa never covers this diff, nothing cached"
        result = self.scan(env=self.env)
        self.assertEqual((result.stdout, result.returncode), (
            f"🛡️ security – ({never}: medusa scans none of its files, not covered: tpl.conf.j2: {support.HAND})\n", 4,
        ))
        self.assertFalse(argv.exists())
        self.write("app.py", "print(1)\nx = 1  # MARK-HIGH\n")
        scored = ("🛡️ security 75 % critical 0 (medusa: 1 finding in 1 file: high app.py:2; not covered: tpl.conf.j2)\n", 3)
        result = self.scan(env=self.env)
        self.assertEqual((support.headline(result), result.returncode), scored)
        argv.unlink()
        result = self.scan(env=self.env)
        self.assertEqual((support.headline(result), result.returncode), scored)
        self.assertFalse(argv.exists())
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((found["files"], found["not_covered"]), (1, ["tpl.conf.j2"]))
        self.install_medusa("/usr/bin/env -S python")
        result = self.scan(env=self.env)
        self.assertEqual((support.headline(result), result.returncode), scored)
        self.assertTrue(argv.exists())
        (self.package / "scanners" / "base.py").unlink()
        result = self.scan(env=self.env)
        unread = f"{never}: medusa's own types, exclusions and limits are unreadable from its source: {support.HAND}"
        self.assertEqual((result.stdout, result.returncode), (f"🛡️ security – ({unread})\n", 4))

    def test_a_file_behind_a_symlinked_folder_is_never_copied(self):
        self.write("dir/a.py", "x = 1\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "dir")
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "a.py").write_text("secret = 1  # MARK-CRITICAL\n", encoding="utf-8")
        shutil.rmtree(self.repo / "dir")
        (self.repo / "dir").symlink_to(outside)
        self.write("app.py", "print(1)\nx = 1  # MARK-LOW\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual(([(f["path"], f["severity"]) for f in found["findings"]], found["files"]), ([("app.py", "low")], 1))

    def test_a_file_a_path_exclusion_drops_is_scanned_and_named_at_its_repository_path(self):
        self.write("app.py", "print(1)\nx = 1  # MARK-HIGH\n")
        self.write("utils/env/run.py", "y = 1  # MARK-LOW\n")
        self.write("environ.py", "z = 1  # MARK-LOW\n")
        self.write("build/lib.min.js", "a  // MARK-CRITICAL\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual(
            sorted((f["path"], f["line"], f["severity"]) for f in found["findings"]),
            [("app.py", 2, "high"), ("environ.py", 1, "low"), ("utils/env/run.py", 1, "low")],
        )
        self.assertEqual((found["files"], found["not_covered"]), (3, ["build/lib.min.js"]))
        sha1 = next(f["sha1"] for f in found["findings"] if f["path"] == "utils/env/run.py")
        accepted = self.accept(
            "--rule", "FAKE-LOW", "--path", "utils/env/run.py", "--sha1", sha1, "--line", "1", "--reason", "fixture"
        )
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        again = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual(sorted(f["path"] for f in again["findings"]), ["app.py", "environ.py"])

    def test_a_changed_name_that_is_no_utf8_stops_the_scan_and_is_told(self):
        (self.repo / os.fsdecode(b"evil\xff.py")).write_text("x = 1  # MARK-CRITICAL\n", encoding="utf-8")
        for beside in ((), ("evil\ufffd.py",)):
            for name in beside:
                self.write(name, "print(1)\n")
            for staged in (False, True):
                with self.subTest(beside=beside, staged=staged):
                    if staged:
                        self.git("add", "-A")
                    result = self.scan(env=self.env)
                    self.assertEqual((result.stdout, result.returncode), ("", 2))
                    self.assertIn("'evil\\xff.py' is no UTF-8", result.stderr)
            self.git("reset", "-q")

    def test_a_path_the_check_refuses_stops_the_scan(self):
        plain, leaving = b"link0up0up0venv/bin/tool", b"link/../../venv/bin/tool"
        (self.repo / "a" / "b").mkdir(parents=True)
        (self.repo / "link").symlink_to("a/b")
        self.write("venv/bin/tool", "x\n")
        self.write(plain.decode(), "x\n")
        self.git("add", "-A")
        self.git("update-index", "--assume-unchanged", plain.decode())
        index = self.repo / ".git" / "index"
        entries = index.read_bytes()[:-hashlib.sha1().digest_size].replace(plain, leaving)
        index.write_bytes(entries + hashlib.sha1(entries).digest())
        shutil.rmtree(self.repo / "link0up0up0venv")
        result = self.scan(env=self.env)
        self.assertEqual((result.stdout, result.returncode), ("", 2))
        self.assertIn(f"unsafe path in the git tree: {leaving.decode()!r}", result.stderr)
        self.assertIn("FileExistsError", self.scan_after("import staging; staging.safe_path = str").stderr)

    def test_a_change_that_renames_or_deletes_a_name_that_is_no_utf8_is_scanned(self):
        evil = self.repo / os.fsdecode(b"evil\xff.py")
        evil.write_text("x = 1\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "evil")
        evil.rename(self.repo / "good.py")
        self.write("good.py", "x = 1  # MARK-LOW\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual(([f["path"] for f in found["findings"]], found["files"]), (["good.py"], 1))

    def test_a_submodule_is_never_entered(self):
        mark = self.base / "ran"
        with unittest.mock.patch.dict(os.environ, self.env):
            inner = submodule(self.repo, "sub", mark)
        self.write("app.py", "print(1)\nx = 1  # MARK-LOW\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual(([f["path"] for f in found["findings"]], found["files"]), (["app.py"], 1))
        self.assertFalse(mark.exists())
        subprocess.run(["git", "status", "--porcelain"], cwd=inner, env=self.env, capture_output=True, check=False)
        self.assertTrue(mark.exists())

    def test_a_changed_file_that_is_not_on_disk_is_named_and_gives_no_score_alone(self):
        self.write("app.py", "x = 1  # MARK-CRITICAL\n")
        self.git("add", "app.py")
        self.git("update-index", "--skip-worktree", "app.py")
        (self.repo / "app.py").unlink()
        result = self.scan(env=self.env)
        problem = "medusa never covers this diff, nothing cached: none of its files could be read, not covered: app.py"
        self.assertEqual((result.stdout, result.returncode), (f"🛡️ security – ({problem}: {support.HAND})\n", 4))
        self.write("new.py", "print(1)\n")
        self.write("tpl.conf.j2", "x\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((found["security"], found["files"], found["not_covered"]), (100, 1, ["app.py", "tpl.conf.j2"]))

    @pytest.mark.needs("a user bound by file modes")
    def test_a_changed_file_in_a_folder_nobody_may_enter_is_named(self):
        self.write("web/a.py", "x = 1\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "web")
        self.write("web/a.py", "x = 1  # MARK-CRITICAL\n")
        self.addCleanup((self.repo / "web").chmod, 0o700)
        (self.repo / "web").chmod(0)
        result = self.scan(env=self.env)
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("none of its files could be read, not covered: web/a.py", result.stdout)

    @pytest.mark.needs("a user bound by file modes")
    def test_a_changed_file_nobody_may_read_is_named_and_gives_no_score_alone(self):
        self.write("new.py", "x = 1  # MARK-CRITICAL\n")
        (self.repo / "new.py").chmod(0)
        result = self.scan(env=self.env)
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("none of its files could be read, not covered: new.py", result.stdout)

    def test_no_flag_and_no_setting_of_git_hides_a_changed_file(self):
        self.write("web/odd name.py", "x = 1\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "more")
        self.git("update-index", "--assume-unchanged", "app.py")
        self.git("update-index", "--skip-worktree", "web/odd name.py", "old.py")
        for key, value in (("sparse.expectFilesOutsideOfPatterns", "true"), ("core.ignoreCase", "true")):
            self.git("config", key, value)
        for name in ("app.py", "web/odd name.py", "APP.py"):
            self.write(name, "x = 2  # MARK-LOW\n")
        (self.repo / "old.py").unlink()
        before = (self.repo / ".git" / "index").read_bytes()
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual([f["path"] for f in found["findings"]], ["APP.py", "app.py", "web/odd name.py"])
        self.assertEqual(((self.repo / ".git" / "index").read_bytes(), found["files"], found["not_covered"]), (before, 3, []))

    def test_a_changed_file_the_index_no_longer_holds_is_scanned_while_it_is_on_disk(self):
        self.write(".gitignore", "app.py\n")
        self.git("rm", "--cached", "-q", "app.py")
        self.write("app.py", "x = 2  # MARK-LOW\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual([f["path"] for f in found["findings"]], ["app.py"])

    def test_a_work_tree_beside_the_folder_asked_for_is_a_usage_error(self):
        self.write("clean/app.py", "print(1)\n")
        self.git("config", "core.worktree", "../clean")
        result = self.scan(env=self.env)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn(f"security: git takes {self.repo / 'clean'} for the work tree of {self.repo}: unset core.worktree", result.stderr)

    def test_a_full_disk_gives_no_score(self):
        self.write("app.py", "x = 1  # MARK-CRITICAL\n")
        for writes in ("shutil.copy2", "sweep.linters", "sweep.surroundings", "tempfile.mkdtemp"):
            with self.subTest(writes=writes):
                result = self.scan_after(f"import shutil, sweep, tempfile; {writes} = lambda *_, **__: open('/dev/full', 'wb', 0).write(b'x')")
                self.assertEqual(result.returncode, 4, result.stderr)
                self.assertIn("medusa run incomplete, nothing cached, no room for the scan below ", result.stdout)
        result = self.scan_after("import tempfile; tempfile._candidate_tempdir_list = lambda: ['/proc']")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("nothing cached, no room for the scan: No usable temporary directory found in ['/proc']", result.stdout)

    def test_a_file_behind_a_link_or_replaced_by_a_folder_is_no_changed_file(self):
        self.write("lib/a.py", "x = 1  # MARK-LOW\n")
        self.write("tool", "x\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "lib")
        (self.repo / "src").mkdir()
        (self.repo / "lib").rename(self.repo / "src" / "lib")
        (self.repo / "lib").symlink_to("src/lib")
        (self.repo / "tool").unlink()
        self.write("tool/main.py", "x = 1\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual([f["path"] for f in found["findings"]], ["src/lib/a.py"])
        self.assertEqual((found["files"], found["not_followed"], found["not_covered"]), (2, ["lib"], []))

    def test_a_file_changed_under_an_old_date_is_scanned(self):
        os.utime(self.repo / "app.py", (10**9, 10**9))
        self.git("add", "app.py")
        self.git("config", "core.checkStat", "minimal")
        self.git("config", "core.trustctime", "false")
        self.write("other.py", "#" * ((self.repo / "app.py").stat().st_size - 1) + "\n")
        os.utime(self.repo / "other.py", (10**9, 10**9))
        (self.repo / "other.py").replace(self.repo / "app.py")
        self.assertEqual(json.loads(self.scan("--json", env=self.env).stdout)["files"], 1)

    @pytest.mark.needs(CONFIG_HOOKS)
    def test_no_hook_the_config_names_runs_while_the_changed_files_are_listed(self):
        mark = self.base / "ran"
        self.git("config", "hook.x.command", f": >{mark} #")
        self.git("config", "hook.x.event", "post-index-change")
        os.utime(self.repo / "app.py", (1, 1))
        result = self.scan(env=self.env)
        self.assertEqual((result.returncode, mark.exists()), (0, False), result.stderr)
        os.utime(self.repo / "app.py", (2, 2))
        self.git("diff", "--name-only")
        self.assertTrue(mark.exists())

    def test_a_change_that_only_deletes_files_scores_and_names_nothing(self):
        (self.repo / "gone.py").unlink()
        result = self.scan(env=self.env)
        self.assertEqual((result.stdout, result.returncode), ("🛡️ security 100 % critical 0 (medusa: 0 findings in 0 files)\n", 0))
        self.assertEqual(json.loads(self.scan("--json", env=self.env).stdout)["linters"], {})

    def test_links_and_submodules_are_named_and_leave_the_score_alone(self):
        (self.repo / "link.py").symlink_to("old.py")
        result = self.scan(env=self.env)
        self.assertEqual(
            (result.stdout, result.returncode),
            ("🛡️ security 100 % critical 0 (medusa: 0 findings in 0 files; not followed: link.py)\n", 0),
        )
        with unittest.mock.patch.dict(os.environ, self.env):
            committed(self.repo / "nested", "one")
            submodule(self.repo, "sub", self.base / "ran")
            committed(self.repo / "other", "two")
        self.git("-C", "sub", "commit", "-qam", "two")
        self.write("app.py", "print(1)\nx = 1  # MARK-LOW\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((found["security"], found["files"], found["not_covered"]), (98, 1, []))
        self.assertEqual(found["not_followed"], ["link.py", "nested", "other", "sub"])
        self.assertEqual(json.loads(self.scan("--open", env=self.env).stdout)["not_followed_count"], 4)

    def test_a_moved_file_never_takes_the_place_of_another_changed_one(self):
        self.write("env/a.py", "x = 1\n")
        key = hashlib.sha1(b"env/a.py").hexdigest()
        for folder in (f"kvb-scan/{key}", f"KVB-scan-1/{key}"):
            self.write(f"{folder}/a.py", "y = 1  # MARK-CRITICAL\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((found["files"], found["not_covered"]), (3, []))
        self.assertEqual(
            [(f["path"], f["severity"]) for f in found["findings"]],
            [(f"KVB-scan-1/{key}/a.py", "critical"), (f"kvb-scan/{key}/a.py", "critical")],
        )

    def test_a_move_that_would_lose_a_file_stops_the_scan(self):
        self.write("env/a.py", "x = 1\n")
        self.write(f"kvb-scan/{hashlib.sha1(b'env/a.py').hexdigest()}/a.py", "y = 1  # MARK-CRITICAL\n")
        result = self.scan_after("import staging; staging.apart = lambda names: staging.NEUTRAL")
        problem = "medusa never covers this diff, nothing cached: only 1 of 2 files kept a tree path of their own"
        self.assertEqual((result.stdout, result.returncode), (f"🛡️ security – ({problem}: {support.HAND})\n", 4), result.stderr)

    def test_a_moved_mjs_file_keeps_apart_from_a_folder_named_like_its_place(self):
        key = hashlib.sha1(b"env.mjs").hexdigest()
        self.write("env.mjs", "a  // MARK-LOW\n")
        self.write(f"kvb-scan/{key}.js", "b  // MARK-CRITICAL\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual(found["files"], 2)
        self.assertEqual([(f["path"], f["severity"]) for f in found["findings"]], [(f"kvb-scan/{key}.js", "critical"), ("env.mjs", "low")])

    def test_medusa_limits_come_from_its_source(self):
        mark = "y = 1  # MARK-CRITICAL\n"
        cases = (
            (("64", "50_000"), ("64", "50000"), "wide.py", "#" * 70 + "\n" + mark,
             "wide.py has 94 bytes, over medusa's 64 byte file limit"),
            (("2 * 1024", "100"), ("2048", "100"), "tall.py", "\n" * 120 + mark,
             "tall.py has 122 lines, over medusa's 100 line regex limit"),
        )
        for (size, lines), (fake_size, fake_lines), name, text, problem in cases:
            with self.subTest(problem=problem):
                self.limits(size, lines, support.KNOB_TIMEOUT)
                self.write(name, text)
                fake = {"MEDUSA_FAKE_FILE_LIMIT": fake_size, "MEDUSA_FAKE_LINE_LIMIT": fake_lines}
                result = self.scan(env={**self.env, **fake})
                self.assertEqual(
                    (support.headline(result), result.returncode),
                    (f"🛡️ security – (medusa never covers this diff, nothing cached: {problem}: {support.HAND})\n", 4),
                )
                (self.repo / name).unlink()
