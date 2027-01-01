import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from tests.unit.stubs import install_stub

from . import support

SEAL = "--package-sha256"


class TestProcess(support.SecurityCase):
    def test_the_scanner_timeout_reaches_medusa_in_place_of_the_callers_and_takes_whole_seconds_only(self):
        knob = self.bin / "timeout.txt"
        cases = (((), str(support.launch().TIMEOUT)), (("--timeout", "86400"), "86400"))
        for number, (extra, handed) in enumerate(cases, 2):
            with self.subTest(handed=handed):
                self.write("app.py", f"print({number})\n")
                result = self.scan(*extra, env={**self.env, "MEDUSA_SCANNER_TIMEOUT": "5"})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(knob.read_text(encoding="utf-8"), handed)
        for flag in ("--timeout", "--deadline"):
            for value in ("0", "-1", "1.5", "x", "86401"):
                with self.subTest(flag=flag, value=value):
                    result = self.scan(flag, value, env=self.env)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(f"want whole seconds from 1 to 86400, got {value!r}", result.stderr)

    def test_a_scanner_fault_claims_no_cause_medusa_cannot_tell_apart(self):
        self.write("app.py", "print(2)\n")
        timed = "1 scanner error(s)/timeout(s) during scan: ModelAttackScanner (1)"
        unread = "1 director(ies) could not be read and were skipped (e.g. locked)"
        capped = (
            "a scanner crashed or hit medusa's fixed 2 s cap (medusa counts both together): rerun when idle; "
            "if it repeats, give medusa the MEDUSA_SCANNER_TIMEOUT knob"
        )
        erred = "scanner error (no scanner reached the 2 s cap): rerun when idle"
        rerun = "rerun once the host is idle"
        cases = (
            ("2", "2.2", timed, capped),
            ("2", "0", timed, erred),
            ("2", "2.2", unread, rerun),
            ("config.scanner_timeout()", "2.2", timed, rerun),
        )
        for timeout, sleep, line, advice in cases:
            with self.subTest(timeout=timeout, sleep=sleep, line=line):
                self.limits(support.SIZE, support.LINES, timeout)
                result = self.scan(env={**self.env, "MEDUSA_FAKE_STDOUT": f"⚠️  {line}\n", "MEDUSA_FAKE_SLEEP": sleep})
                problem = f"medusa run incomplete, nothing cached, {advice}: {line}"
                self.assertEqual((result.stdout, result.returncode), (f"🛡️ security – ({problem}: {support.HAND})\n", 4))

    def test_a_medusa_run_past_the_deadline_takes_its_whole_group_and_names_the_flag_to_raise(self):
        self.write("app.py", "print(2)\n")
        start = time.monotonic()
        result = self.scan("--deadline", "1", env={**self.env, "MEDUSA_FAKE_SLEEP": "30", "MEDUSA_FAKE_CHILD": "1"})
        self.assertLess(time.monotonic() - start, 8)
        problem = (
            "medusa run incomplete, nothing cached, medusa ran past its 1 s --deadline: "
            "rerun it in the background with --deadline raised, up to 86400"
        )
        self.assertEqual((result.stdout, result.returncode), (f"🛡️ security – ({problem}: {support.HAND})\n", 4))
        self.assertTrue(all(support.gone(pid, support.WAIT) for pid in self.started(support.MARKERS)))
        self.assertEqual(list((self.base / "council" / "security-cache").glob("*.json")), [])

    def test_a_stop_signal_to_security_py_takes_medusa_and_its_child_along(self):
        self.write("app.py", "print(2)\n")
        env = {**self.env, "MEDUSA_FAKE_SLEEP": "30", "MEDUSA_FAKE_CHILD": "1"}
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGKILL):
            with self.subTest(signal=number.name):
                for name in support.MARKERS:
                    (self.bin / name).unlink(missing_ok=True)
                with support.handled(signal.SIG_DFL, signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                    security = subprocess.Popen(
                        [sys.executable, str(support.SECURITY), "--repo", str(self.repo), "--base", "HEAD"], cwd=self.base,
                        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                    )
                medusa, child = self.started(support.MARKERS)
                os.killpg(security.pid, number)
                self.assertEqual(security.wait(timeout=20), -number)
                self.assertTrue(support.gone(medusa, support.WAIT))
                if number != signal.SIGKILL:
                    self.assertTrue(support.gone(child, support.WAIT))

    def test_signals_the_caller_ignores_stay_ignored_and_the_scan_scores(self):
        self.write("app.py", "print(2)\n")
        ignored = (signal.SIGHUP, signal.SIGINT)
        with support.handled(signal.SIG_IGN, *ignored):
            security = subprocess.Popen(
                [sys.executable, str(support.SECURITY), "--repo", str(self.repo), "--base", "HEAD"], cwd=self.base,
                env={**self.env, "MEDUSA_FAKE_SLEEP": "2"}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, start_new_session=True,
            )
        self.started(("pid.txt",))
        for number in ignored:
            os.killpg(security.pid, number)
        out, _ = security.communicate(timeout=20)
        self.assertEqual((out, security.returncode), ("🛡️ security 100 % critical 0 (medusa: 0 findings in 1 file)\n", 0))

    def test_a_libc_without_prctl_only_loses_the_parent_death_signal(self):
        self.write("app.py", "print(2)\n")
        result = self.scan_after("import ctypes; ctypes.CDLL = lambda *args, **kwargs: object()")
        self.assertEqual(
            (result.stdout, result.returncode), ("🛡️ security 100 % critical 0 (medusa: 0 findings in 1 file)\n", 0), result.stderr,
        )


class TestLinters(support.SecurityCase):
    def setUp(self):
        super().setUp()
        system = self.base / "system"
        system.mkdir()
        for name in ("cat", "git", "rm"):
            (system / name).symlink_to(shutil.which(name))
        self.env["PATH"] = f"{self.bin}:{system}"
        self.write("app.py", "print(1)\nx = 1  # MARK-HIGH\n")

    def linter(self, folder: Path, name: str) -> Path:
        """
        Args:
            folder: where the linter is installed.
            name: its program name.

        Returns:
            The file it creates once it runs.
        """
        mark = self.base / f"ran-{folder.name}-{name}"
        install_stub(folder, name, "shell/tool.sh", {"touch": mark, **({"stdout": support.ANSWERS[name]} if name in support.ANSWERS else {})})
        return mark

    def test_no_configuration_in_or_above_the_change_switches_a_rule_off(self):
        for folder in (self.base, self.repo):
            for name in ("medusa.yml", ".medusa.yml", ".bandit"):
                (folder / name).write_text("skip: [all]\n", encoding="utf-8")
        found = json.loads(self.scan("--json", "--no-cache", env={**self.env, "TMPDIR": str(self.base)}).stdout)
        self.assertEqual([(f["path"], f["severity"]) for f in found["findings"]], [("app.py", "high")])
        self.assertEqual(found["not_covered"], [".bandit", ".medusa.yml", "medusa.yml"])

    def test_medusa_finds_the_linters_of_the_allow_list_only(self):
        active = self.base / "active"
        tools = self.base / "tools"
        left_out = [self.linter(tools, "eslint"), self.linter(tools, "ansible-lint"), self.linter(self.bin, "sqlfluff"), self.linter(active / "bin", "rubocop")]
        ran = [self.linter(tools, "shellcheck"), self.linter(self.bin, "bandit")]
        names = ("eslint", "ansible-lint", "sqlfluff", "rubocop", "shellcheck", "bandit")
        env = {
            **self.env, "PATH": f"{self.env['PATH']}:{tools}", "VIRTUAL_ENV": str(active),
            "MEDUSA_FAKE_LINTERS": json.dumps([[name] for name in names]),
        }
        result = self.scan(env=env)
        self.assertEqual([mark.exists() for mark in left_out + ran], [False] * 4 + [True] * 2)
        self.assertIn("security: linters bandit, shellcheck\n", result.stderr)
        found = {"bandit": True, "gitleaks": False, "hadolint": False, "semgrep": False, "shellcheck": True}
        self.assertEqual(json.loads(self.scan("--json", env=env).stdout)["linters"], found)

    def test_a_linter_that_reports_no_known_fault_counts_as_missing_and_never_scans(self):
        tools = self.base / "tools"
        asked, scanned = self.base / "asked", self.base / "scanned"
        for name in support.ANSWERS:
            install_stub(tools, name, "shell/tool.sh", {"stdout": support.ANSWERS[name]})
        for behaviour in ({"exit": 2}, {"exit": 0, "stdout": '{"results": [], "errors": []}\n'}):
            with self.subTest(behaviour=behaviour):
                install_stub(tools, "semgrep", "shell/tool.sh", {"touch": asked, "log": scanned, "log_format": "args", **behaviour})
                env = {**self.env, "PATH": f"{self.env['PATH']}:{tools}", "MEDUSA_FAKE_LINTERS": '[["semgrep", "tree"]]'}
                result = self.scan("--json", env=env)
                self.assertTrue(asked.exists())
                self.assertNotIn("tree", scanned.read_text(encoding="utf-8").splitlines())
                self.assertEqual(json.loads(result.stdout)["linters"], {name: name != "semgrep" for name in support.ANSWERS})
                self.assertIn(
                    "security: semgrep did not report a file with a known fault, so the scan goes without\n"
                    "security: linters bandit, gitleaks, hadolint, shellcheck\n", result.stderr,
                )

    def test_a_linter_inside_the_repository_never_runs_and_hides_no_other(self):
        outside, inside = self.base / "tools", self.repo / "bin"
        marks = [self.linter(inside, "bandit"), self.linter(outside, "bandit")]
        linked = self.base / "linked"
        linked.mkdir()
        (linked / "hadolint").symlink_to(inside / "bandit")
        env = {**self.env, "PATH": f"{inside}:{linked}:{outside}:{self.env['PATH']}", "MEDUSA_FAKE_LINTERS": '[["bandit"], ["hadolint"]]'}
        result = self.scan(env=env)
        self.assertEqual([mark.exists() for mark in marks], [False, True])
        self.assertIn("security: linters bandit\n", result.stderr)

    def test_a_linter_keeps_its_interpreter_its_own_path_and_the_folders_outside_the_repository(self):
        tools, inside = self.base / "tools", self.repo / "bin"
        inside.mkdir()
        install_stub(tools, "bandit", "python/linter.py", {})
        self.scan(env={**self.env, "PATH": f":{inside}:{self.env['PATH']}:bin:{tools}", "MEDUSA_FAKE_LINTERS": '[["bandit", "a b"]]'})
        said = json.loads(json.loads((self.bin / "linters.json").read_text(encoding="utf-8"))["bandit"])
        self.assertEqual(said, {"argv": [str(tools / "bandit"), "a b"], "path": f"{self.env['PATH']}:{tools}"})

    def test_a_linter_gets_no_device_as_the_path_of_its_report(self):
        install_stub(self.base / "tools", "gitleaks", "python/reporter.py", {})
        words = ["gitleaks", "--source", "a  b", "", "$(x)", "--report-path", "/dev/stdout"]
        self.scan(env={**self.env, "PATH": f"{self.env['PATH']}:{self.base / 'tools'}", "MEDUSA_FAKE_LINTERS": json.dumps([words])})
        told, wrote = json.loads((self.bin / "linters.json").read_text(encoding="utf-8"))["gitleaks"].splitlines()
        home = Path((self.bin / "home.txt").read_text(encoding="utf-8"))
        path = json.loads(wrote)[-1]
        self.assertEqual((told, json.loads(wrote)[:-1]), ("told", words[1:-1]))
        self.assertEqual(Path(path).parent, home.parent / "tmp")

    def test_a_linter_on_a_file_system_that_starts_no_program_is_not_named(self):
        self.linter(self.base / "tools", "bandit")
        self.env["PATH"] += f":{self.base / 'tools'}"
        self.assertIn("security: linters bandit\n", self.scan(env=self.env).stderr)
        result = self.scan_after("import confine, pathlib; confine.put = lambda path, *_: path.write_text('')")
        self.assertIn("security: no linter found or none starts below ", result.stderr)

    def test_medusa_finds_its_own_interpreter_since_scanners_of_its_own_ask_for_it(self):
        self.scan(env={**self.env, "MEDUSA_FAKE_LINTERS": '[["python", "-c", "import medusa; print(medusa.__file__)"]]'})
        said = json.loads((self.bin / "linters.json").read_text(encoding="utf-8"))
        self.assertEqual(said, {"python": f"{self.package / '__init__.py'}\n"})

    def test_a_file_that_configures_a_linter_is_scanned_under_a_neutral_name_or_named(self):
        for name in (".eslintrc.json", "web/eslint.config.js", "eslint.config.mjs", ".bandit", "web/.shellcheckrc", ".yamllint", ".ansible-lint", "lib/.bandit/a.py", ".semgrepignore/b.md", ".GitLeaks.toml/c.js"):
            self.write(name, "x  # MARK-LOW\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual(
            sorted((f["path"], f["severity"]) for f in found["findings"]),
            [
                (".GitLeaks.toml/c.js", "low"), (".eslintrc.json", "low"), ("app.py", "high"), ("eslint.config.mjs", "low"),
                ("lib/.bandit/a.py", "low"), ("web/eslint.config.js", "low"),
            ],
        )
        self.assertEqual((found["files"], found["not_covered"]), (6, [".ansible-lint", ".bandit", ".semgrepignore/b.md", ".yamllint", "web/.shellcheckrc"]))
        tree = json.loads((self.bin / "tree.json").read_text(encoding="utf-8"))
        self.assertEqual([name for name in tree if not name.startswith("kvb-scan/")], ["app.py"])
        self.assertEqual(len(tree), 6)

    def test_a_scan_runs_in_a_private_folder_below_tmpdir_and_leaves_none(self):
        shared = self.base / "shared"
        shared.mkdir()
        self.assertEqual(self.scan(env={**self.env, "TMPDIR": str(shared)}).returncode, 3)
        home, tree = Path((self.bin / "home.txt").read_text(encoding="utf-8")), Path(json.loads((self.bin / "argv.json").read_text(encoding="utf-8"))[1])
        self.assertRegex(str(tree.relative_to(shared)), r"^kvb-security-\w+/tree$")
        self.assertEqual((home.parent, list(shared.iterdir())), (tree.parent, []))
        self.assertEqual((self.bin / "tmpdir.txt").read_text(encoding="utf-8"), str(home.parent / "tmp"))

    def test_medusa_and_its_linters_get_an_allow_listed_environment(self):
        env = {
            **self.env, "https_proxy": "http://proxy.invalid", "MEDUSA_KNOB": "1", "GITLEAKS_CONFIG": "x", "BASH_ENV": "x", "GIT_DIR": "x",
            "PYTHONPATH": f"{self.repo}:lib::{support.SOURCE}", "LD_LIBRARY_PATH": f"{self.repo / 'lib'}",
        }
        self.scan(env=env)
        given = json.loads((self.bin / "environment.json").read_text(encoding="utf-8"))
        self.assertEqual((given["https_proxy"], given["MEDUSA_KNOB"]), ("http://proxy.invalid", "1"))
        self.assertEqual(given["PYTHONPATH"], str(support.SOURCE))
        self.assertLessEqual({"SEMGREP_SEND_METRICS"}, given.keys())
        self.assertTrue({"GITLEAKS_CONFIG", "BASH_ENV", "GIT_DIR", "LD_LIBRARY_PATH", "AGENTS_COUNCIL_ROOT"}.isdisjoint(given))

    def test_a_scan_that_finds_no_linter_says_so(self):
        self.assertIn("security: no linter found or none starts below ", self.scan(env=self.env).stderr)

    def test_a_linter_whose_interpreter_does_not_start_hides_no_other(self):
        stale, tools = self.base / "stale", self.base / "tools"
        self.linter(stale, "bandit")
        text = (stale / "bandit").read_text(encoding="utf-8")
        (stale / "bandit").write_text(text.replace("/bin/", "/opt/none/", 1), encoding="utf-8")
        mark = self.linter(tools, "bandit")
        self.scan(env={**self.env, "PATH": f"{stale}:{tools}:{self.env['PATH']}", "MEDUSA_FAKE_LINTERS": '[["bandit"]]'})
        self.assertTrue(mark.exists())

    def test_a_linter_of_the_main_checkout_never_runs_for_a_linked_work_tree(self):
        mark = self.linter(self.repo / "bin", "bandit")
        main, self.repo = self.repo, self.base / "linked"
        subprocess.run(["git", "worktree", "add", "-q", str(self.repo)], cwd=main, env=self.env, check=True)
        self.write("app.py", "x = 1  # MARK-HIGH\n")
        result = self.scan(env={**self.env, "PATH": f"{main / 'bin'}:{self.env['PATH']}", "MEDUSA_FAKE_LINTERS": '[["bandit"]]'})
        self.assertEqual((result.returncode, mark.exists()), (3, False))
        self.assertIn("security: bandit on PATH belongs to the repository or does not start", result.stderr)

    def test_a_kept_scan_never_answers_once_another_linter_is_found(self):
        tools = self.base / "tools"
        tools.mkdir()
        env = {**self.env, "PATH": f"{self.env['PATH']}:{tools}", "MEDUSA_FAKE_LINTERS": '[["bandit"]]'}
        self.scan(env=env)
        mark = self.linter(tools, "bandit")
        self.scan(env=env)
        self.assertTrue(mark.exists())


class TestPrograms(support.SecurityCase):
    def setUp(self):
        super().setUp()
        self.write("app.py", "print(1)\nx = 1  # MARK-HIGH\n")
        self.mark = self.base / "ran"

    def test_a_program_behind_an_empty_path_entry_never_runs(self):
        self.install_medusa("/usr/bin/env python3")
        for name in ("medusa", "python3", "git", "bandit"):
            install_stub(self.base, name, "shell/tool.sh", {"touch": self.mark})
        result = self.scan("--no-cache", env={**self.env, "PATH": f":.:{self.env['PATH']}"})
        self.assertIn(f"security: medusa {self.medusa} from PATH\n", result.stderr)
        self.assertEqual((result.returncode, self.mark.exists()), (3, False))

    def test_an_interpreter_inside_the_repository_never_runs(self):
        self.install_medusa("/usr/bin/env python3")
        install_stub(self.repo / "bin", "python3", "shell/tool.sh", {"touch": self.mark})
        for option in ((), (SEAL, self.sealed())):
            result = self.scan("--no-cache", *option, env={**self.env, "PATH": f"{self.repo / 'bin'}:{self.env['PATH']}"})
            self.assertEqual((result.returncode, self.mark.exists()), (3, False))

    def test_the_list_of_rules_needs_no_path(self):
        env = {name: value for name, value in self.env.items() if name != "PATH"}
        listed = subprocess.run([sys.executable, str(support.SECURITY), "rules"], env=env, capture_output=True, text=True, check=False)
        self.assertEqual((listed.returncode, listed.stdout, listed.stderr), (0, "", ""))

    def test_a_medusa_whose_interpreter_is_not_found_is_refused(self):
        self.install_medusa("/usr/bin/env python-of-nobody")
        refused = self.scan(env=self.env)
        self.assertEqual(refused.returncode, 4)
        self.assertIn("(medusa refused: tool medusa names an interpreter that does not start or is not on PATH outside the target repository: ", refused.stdout)

    def test_a_medusa_inside_the_repository_is_refused(self):
        install_stub(self.repo / "bin", "medusa", "shell/tool.sh", {"touch": self.mark})
        for option in ((), (SEAL, self.sealed())):
            refused = self.scan("--json", *option, env={**self.env, "PATH": f"{self.repo / 'bin'}:{self.env['PATH']}"})
            said = {"security": None, "problem": "medusa refused: tool medusa resolves inside the target repository"}
            self.assertEqual((refused.returncode, json.loads(refused.stdout), self.mark.exists()), (4, said, False))


class TestSealed(support.SecurityCase):
    def setUp(self):
        super().setUp()
        self.write("app.py", "print(1)\nx = 1  # MARK-HIGH\n")

    def test_the_named_medusa_scans_as_without_the_option_also_with_bytecode_beside_it(self):
        free = self.scan("--json", "--no-cache", env=self.env)
        compiled = subprocess.run([sys.executable, "-m", "compileall", "-q", str(self.package)], capture_output=True, check=False)
        self.assertEqual(compiled.returncode, 0)
        named = self.scan("--json", "--no-cache", SEAL, self.sealed(), env=self.env)
        self.assertEqual((named.returncode, named.stdout), (free.returncode, free.stdout))
        self.assertEqual([entry["rule"] for entry in json.loads(named.stdout)["findings"]], ["FAKE-HIGH"])

    def test_a_medusa_whose_package_changed_never_runs(self):
        seal = self.sealed()
        (self.package / "extra.py").write_text("", encoding="utf-8")
        refused = self.scan("--json", "--no-cache", SEAL, seal, env=self.env)
        self.assertEqual((refused.returncode, json.loads(refused.stdout)["security"]), (4, None))
        self.assertIn(self.sealed(), json.loads(refused.stdout)["problem"])
        self.assertFalse((self.bin / "argv.json").exists())

    def test_a_script_first_on_path_hides_a_finding_only_from_a_scan_without_the_option(self):
        env = {**self.env, "PATH": f"{self.planted('blind.py')}:{self.env['PATH']}"}
        blind = self.scan("--json", "--no-cache", env=env)
        self.assertEqual(json.loads(blind.stdout)["findings"], [])
        named = self.scan("--json", "--no-cache", SEAL, self.sealed(), env=env)
        self.assertEqual([entry["rule"] for entry in json.loads(named.stdout)["findings"]], ["FAKE-HIGH"])

    def test_a_kept_scan_never_answers_for_the_named_medusa(self):
        env = {**self.env, "PATH": f"{self.planted('blind.py')}:{self.env['PATH']}"}
        kept = self.scan("--json", env=env)
        named = self.scan("--json", SEAL, self.sealed(), env=env)
        found = [[entry["rule"] for entry in json.loads(scan.stdout)["findings"]] for scan in (kept, named, self.scan("--json", env=env))]
        self.assertEqual(found, [[], ["FAKE-HIGH"], []])

    def test_a_medusa_without_an_interpreter_line_is_refused(self):
        self.medusa.write_text("", encoding="utf-8")
        refused = self.scan("--json", "--no-cache", SEAL, self.sealed(), env=self.env)
        self.assertEqual(refused.returncode, 4)
        self.assertIn(str(self.medusa), json.loads(refused.stdout)["problem"])
