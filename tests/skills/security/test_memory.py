import hashlib
import json
import resource
import subprocess
import sys
import time

from . import support

REPLAY = support.REPO_ROOT / "tests" / "unit" / "fixtures" / "stubs" / "python" / "medusa_replay.py"


LINE = "key = 1"
BARE = ("(?i)LADE", "BiLD", "(?i)newton")
NEVER = {"count": 0, "reason": None, "date": None, "elsewhere": 0}
OTHER = {"repo": "/elsewhere", "repo_id": "f" * 40, "origin": "example.org/other/one"}


def judged(path: str, line: str, day: int, reason: str) -> dict:
    """
    Returns:
        A ledger row accepting line in path for the rule OWN.
    """
    sha1 = hashlib.sha1(line.encode()).hexdigest()
    return {"rule": "OWN", "path": path, "sha1": sha1, "reason": reason, "date": f"2026-12-{day:02}T09:00:00+00:00"}


def hit(rule: str, issue: str) -> dict:
    return {"severity": "LOW", "rule_id": rule, "issue": issue}


class MemoryCase(support.SecurityCase):
    def setUp(self):
        super().setUp()
        self.medusa.write_text(f"#!{self.bin / 'python'} -E\n" + REPLAY.read_text(encoding="utf-8"), encoding="utf-8")

    def replay(self, *marks: tuple[str, dict]) -> None:
        """
        Args:
            marks: the marker and the finding the fake medusa reports for
                every line holding it.
        """
        (self.bin / "replay.json").write_text(json.dumps(marks), encoding="utf-8")

    def rule_file(self, rule: str, message: str) -> None:
        folder = self.package / "rules" / "web"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "own.yaml").write_text(json.dumps({"rules": [{"id": rule, "message": message}]}), encoding="utf-8")

    def ledger(self, *rows: dict) -> None:
        """
        Args:
            rows: made-up acceptances, oldest first, each of this repository
                unless it names another one.
        """
        council = self.base / "council"
        council.mkdir(mode=0o700, exist_ok=True)
        root = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, env=self.env, capture_output=True, text=True, check=True).stdout.strip()
        text = "".join(json.dumps({"repo": str(self.repo), "repo_id": root, **row}) + "\n" for row in rows)
        (council / "security-accepted.jsonl").write_text(text, encoding="utf-8")

    def report(self, *flags: str) -> dict:
        """
        Returns:
            What a scan prints with flags.
        """
        result = self.scan(*flags, env=self.env)
        self.assertIn(result.returncode, (0, 1, 3), result.stderr)
        return json.loads(result.stdout)


class TestUnfollowed(MemoryCase):
    def test_a_source_shellcheck_was_not_told_to_follow_never_counts_and_its_other_codes_do(self):
        self.replay(("source", hit("SC1091", "Not following: lib.sh")), ("source", hit("SC2086", "Double quote")))
        self.write("app.py", "source $lib\n")
        self.assertEqual([f["rule"] for f in self.report("--json")["findings"]], ["SC2086"])


class TestOtherWords(MemoryCase):
    def rule(self, *patterns: object) -> None:
        """
        Args:
            patterns: what medusa's rule file says the rule OWN looks for.
        """
        folder = self.package / "rules"
        folder.mkdir(exist_ok=True)
        (folder / "own.yaml").write_text(json.dumps([{"id": "OWN", "patterns": list(patterns)}]), encoding="utf-8")

    def parted(self, *lines: str) -> tuple[list[str], list[str]]:
        """
        Args:
            lines: the lines of the scanned file, each hit by the rule OWN.

        Returns:
            The lines whose finding counts and those listed as other words.
        """
        self.replay(("", hit("OWN", "Names a method")))
        self.write("app.py", "\n".join(lines))
        report = self.report("--json", "--no-cache")
        return tuple([lines[f["line"] - 1] for f in report[name]] for name in ("findings", "other_words"))

    def test_a_name_inside_another_word_or_in_another_spelling_never_counts(self):
        self.rule(*BARE)
        words = ("# Ein Bild", "# Schublade", "# laden", "BILD = 1", "# BiLDung", "# BiLD\u00fcbung", "# \u00fcBiLD", "# newtonian")
        self.assertEqual(self.parted(*words), ([], list(words)))

    def test_the_name_itself_counts_wherever_no_letter_touches_it(self):
        self.rule(*BARE)
        named = ("# BiLD", "use_LADE_2 = 1", "LADE2 = 1", "import x.BiLD", "# BiLD-like", "# Bild or BiLD", "# Newton", "NEWTON = 1")
        self.assertEqual(self.parted(*named), (list(named), []))

    def test_a_rule_that_looks_for_more_than_names_keeps_every_finding(self):
        for patterns in ((*BARE, "speculative.decoding"), (*BARE, "BiLD\\b"), (*BARE, {"regex": "BiLD"}), ()):
            with self.subTest(patterns):
                self.rule(*patterns)
                self.assertEqual(self.parted("# Ein Bild"), (["# Ein Bild"], []))

    def test_a_second_definition_of_the_rule_with_another_pattern_keeps_every_finding(self):
        self.rule(*BARE)
        more = {"rules": [{"id": "OWN", "pattern": "draft.*model"}]}
        (self.package / "rules" / "more.yaml").write_text(json.dumps(more), encoding="utf-8")
        self.assertEqual(self.parted("# Ein Bild"), (["# Ein Bild"], []))

    def test_a_critical_or_high_finding_always_counts(self):
        self.rule("CreateRemoteThread")
        self.write("app.py", "CreateRemoteThreadEx()\n")
        for severity, listed in (("CRITICAL", "findings"), ("HIGH", "findings"), ("MEDIUM", "other_words"), ("LOW", "other_words")):
            with self.subTest(severity):
                self.replay(("Create", {**hit("OWN", "Names a call"), "severity": severity}))
                self.assertEqual([f["severity"] for f in self.report("--json", "--no-cache")[listed]], [severity.lower()])

    def test_a_finding_that_cannot_be_checked_counts(self):
        self.rule(*BARE)
        self.assertEqual(self.parted("x = 1"), (["x = 1"], []))
        self.replay(("Bild", {**hit("OWN", "Names a method"), "line": None}), ("Bild", hit("OTHER", "Names a method")))
        self.write("app.py", "# Ein Bild\n")
        self.assertEqual({f["rule"] for f in self.report("--json")["findings"]}, {"OWN", "OTHER"})

    def test_every_form_of_the_report_tells_what_it_left_out_also_from_the_cache(self):
        self.rule(*BARE)
        said = ("", hit("OWN", "Names a method"))
        self.write("app.py", "# Ein Bild\n# laden")
        for flags, marks in ((("--no-cache",), [said]), ((), [said]), ((), [])):
            with self.subTest(flags=flags, marks=marks):
                self.replay(*marks)
                report = self.report("--json", *flags)
                places = [(f["rule"], f["path"], f["line"]) for f in report["other_words"]]
                self.assertEqual((report["security"], places), (100, [("OWN", "app.py", 1), ("OWN", "app.py", 2)]))
        self.assertEqual(self.report("--open")["other_words_count"], 2)
        printed = self.scan(env=self.env)
        self.assertEqual((printed.returncode, len(printed.stdout.splitlines())), (0, 1))
        self.assertIn(", 2 on other words in 1 file", printed.stdout)


class TestDescription(MemoryCase):
    def described(self, line: str, issue: str, rule_text: str) -> tuple[str, str]:
        """
        Args:
            line: the flagged line.
            issue: what medusa's report says about it.
            rule_text: the message medusa's rule file gives the rule OWN.

        Returns:
            The description of a hit of OWN and of one of a rule without a
            rule file, both with that issue.
        """
        self.rule_file("OWN", rule_text)
        self.replay(("key", hit("OWN", issue)), ("key", hit("OTHER", issue)))
        self.write("app.py", f"{line}\n")
        own, other = self.report("--json", "--no-cache")["findings"]
        self.assertEqual((own["rule"], other["rule"]), ("OWN", "OTHER"))
        return own["description"], other["description"]

    def test_a_message_is_told_in_full_unless_it_may_quote_the_line(self):
        said = "Hardcoded secret found, move it out"
        self.assertEqual(self.described("key = 1", said, said), (said, said))

    def test_a_value_of_the_line_never_reaches_the_description(self):
        for quoting in ("Secret found: {0}", "Secret 'x' {0} 'y' found", "Secret \"other \"value\" elsewhere\" found", "Secret found ({0}...)", "Secret found: pre{0}post"):
            with self.subTest(quoting):
                issue = quoting.format(support.PLACEHOLDER)
                own, other = self.described(f"key = '{support.PLACEHOLDER}'", issue, "Finds secrets")
                self.assertEqual(own, "Finds secrets")
                self.assertTrue(other.startswith("Secret "))
                self.assertFalse({*support.PLACEHOLDER.split("-"), "elsewhere"} & set(other.split()), other)
                self.assertNotIn(support.PLACEHOLDER, self.scan("--no-cache", env=self.env).stdout)

    def test_a_file_name_never_adds_a_line_to_the_report(self):
        self.replay(("key", hit("OWN", "Finds keys")))
        self.write("a\n  same line: accepted 9x\x1b[2J.py", "key = 1\n")
        printed = self.scan(env=self.env).stdout
        self.assertEqual(len(printed.splitlines()), 2)
        self.assertNotIn("\x1b", printed)

    def test_a_value_the_flagged_line_does_not_show_never_reaches_the_description_either(self):
        cases = (
            ("a line outside the file", "app.py", b"key = correcthorse\n", {"line": 0}, "Read error: correcthorse"),
            ("a character the scanner dropped", "app.py", b"key = Schl\xfcsselmeister\n", {}, "Read error: Schlsselmeister"),
            ("a key above the line", "mcp.json", b'{"Margaret": {\n"key": 1}}\n', {}, "Read error at Margaret"),
            ("an escape in the file", "mcp.json", b'{"key": "Schl\\u00fcssel"}\n', {}, "Read error: Schl\u00fcssel"),
            ("a word cut short", "app.py", b"key = correcthorse\n", {}, "Read error: cor..."),
            ("a quote cut open", "app.py", b"key = 1\n", {}, "Read error: 'elsewhere"),
        )
        for name, path, content, place, issue in cases:
            with self.subTest(name):
                self.replay(("key", {**hit("OTHER", issue), **place}))
                (self.repo / path).write_bytes(content)
                [found] = self.report("--json", "--no-cache")["findings"]
                self.assertIn(found["description"], ("Read error: …", "Read error at …", "Read error …"))
                (self.repo / path).unlink()

    def test_a_message_without_end_is_described_by_its_beginning(self):
        self.replay(("key", hit("OTHER", "Finds keys " + "and more " * 5_000)))
        self.write("app.py", "key = 1\n")
        [found] = self.report("--json")["findings"]
        self.assertTrue(found["description"].startswith("Finds keys and more"))
        self.assertLess(len(found["description"]), 5_000)

    def test_many_hits_of_one_file_are_described_in_linear_time(self):
        self.replay(("key", {**hit("OTHER", "Read error: " + " 'a" * 3_000), "line": None}))
        self.write("app.py", "key = 1  # some words of a long line\n" * 1_000)
        started = time.monotonic()
        self.assertEqual({found["description"] for found in self.report("--json")["findings"]}, {"Read error: …"})
        self.assertLess(time.monotonic() - started, 20)

    def test_the_text_names_each_open_hit_with_its_rule_and_description(self):
        self.described("key = 1", "Finds keys", "Finds keys")
        self.assertEqual(self.scan(env=self.env).stdout.splitlines()[1:], ["- NEW low app.py:1 OWN: Finds keys", "- NEW low app.py:1 OTHER: Finds keys"])


class TestEarlier(MemoryCase):
    def setUp(self):
        super().setUp()
        self.replay(("key", hit("OWN", "Finds keys")))
        self.write("app.py", f"{LINE}\n")

    def told(self) -> tuple[dict, list[str]]:
        """
        Returns:
            The `earlier` of the one open hit and the lines the text prints
            for it.
        """
        [found] = self.report("--json")["findings"]
        return found["earlier"], self.scan(env=self.env).stdout.splitlines()[1:]

    def test_the_same_line_text_in_another_file_names_count_last_reason_and_date(self):
        self.ledger(judged("b.py", LINE, 9, "a test key"), judged("a.py", LINE, 2, "an older one"))
        earlier, text = self.told()
        last = {"count": 2, "reason": "a test key", "date": "2026-12-09T09:00:00+00:00", "elsewhere": 0}
        self.assertEqual(earlier, {"same_line": last, "same_file": NEVER})
        self.assertEqual(text, ["- low app.py:1 OWN: Finds keys", "  same line: accepted 2x, last 2026-12-09: a test key"])

    def test_the_same_rule_in_the_same_file_is_named_apart_from_the_same_line(self):
        self.ledger(judged("app.py", LINE, 1, "moved"), judged("app.py", "key = 2", 3, "a counter"), judged("b.py", "key = 2", 4, "no match"))
        earlier, text = self.told()
        self.assertEqual({kind: (past["count"], past["reason"]) for kind, past in earlier.items()}, {"same_line": (1, "moved"), "same_file": (1, "a counter")})
        self.assertEqual(text[1:], ["  same line: accepted 1x, last 2026-12-01: moved", "  same file: accepted 1x, last 2026-12-03: a counter"])

    def test_a_hit_nobody_judged_reads_new(self):
        self.ledger({**judged("app.py", LINE, 1, "another rule"), "rule": "OTHER"}, judged("b.py", "key = 2", 1, "another line"))
        self.assertEqual(self.told(), ({"same_line": NEVER, "same_file": NEVER}, ["- NEW low app.py:1 OWN: Finds keys"]))

    def test_another_repository_adds_its_number_and_nothing_else(self):
        self.ledger({**judged("app.py", LINE, 8, "their secret reason"), **OTHER}, {**judged("app.py", "key = 2", 8, "their secret reason"), **OTHER})
        earlier, text = self.told()
        self.assertEqual(earlier, {"same_line": {**NEVER, "elsewhere": 1}, "same_file": {**NEVER, "elsewhere": 1}})
        self.assertEqual(text[1:], ["  same line: accepted 1x in other or unknown repositories", "  same file: accepted 1x in other or unknown repositories"])

    def test_a_judged_hit_counts_until_its_own_path_and_line_are_accepted(self):
        self.ledger(judged("b.py", LINE, 9, "a test key"))
        self.assertEqual(self.report("--json")["low"], 1)
        [found] = self.report("--json")["findings"]
        accepted = self.accept("--rule", "OWN", "--path", "app.py", "--sha1", found["sha1"], "--line", "1", "--reason", "a test key")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(self.report("--json")["findings"], [])


class TestAcceptScan(MemoryCase):
    def setUp(self):
        super().setUp()
        self.replay(("key", hit("OWN", "Finds keys")), ("key", hit("OTHER", "Finds more")))
        self.write("app.py", f"a\n{LINE}\nb\n")
        self.write("new.py", f"{LINE}\nc\nkey = 2\n")
        self.sha1 = hashlib.sha1(LINE.encode()).hexdigest()
        self.saved = self.base / "report.json"
        self.saved.write_text(json.dumps(self.report("--json")), encoding="utf-8")

    def picked(self, rule: str, sha1: str, *flags: str) -> tuple[int, str, list[dict]]:
        """
        Returns:
            How accept ends for the saved report, what it complains about and
            the ledger's rows.
        """
        result = self.accept("--scan", str(self.saved), "--rule", rule, "--sha1", sha1, "--reason", "test keys", *flags)
        ledger = self.base / "council" / "security-accepted.jsonl"
        rows = ledger.read_text(encoding="utf-8").splitlines() if ledger.exists() else []
        return result.returncode, result.stderr, [json.loads(row) for row in rows]

    def test_one_call_records_a_row_of_its_own_for_every_open_hit_it_picks(self):
        code, complaint, rows = self.picked("OWN", self.sha1)
        self.assertEqual(code, 0, complaint)
        around = {name: [hashlib.sha1(name.encode()).hexdigest()] for name in "abc"}
        self.assertEqual(
            [(row["rule"], row["path"], row["before"], row["after"][:1], row["description"]) for row in rows],
            [("OWN", "app.py", around["a"], around["b"], "Finds keys"), ("OWN", "new.py", [], around["c"], "Finds keys")],
        )
        left = [(f["rule"], f["path"], f["line"]) for f in self.report("--json")["findings"]]
        self.assertEqual(left, [("OTHER", "app.py", 2), ("OTHER", "new.py", 1), ("OWN", "new.py", 3), ("OTHER", "new.py", 3)])

    def test_one_hit_that_changed_since_the_scan_keeps_every_other_from_being_recorded(self):
        self.write("new.py", "c\nkey = 2\n")
        code, complaint, rows = self.picked("OWN", self.sha1)
        self.assertEqual((code, rows), (2, []))
        self.assertIn("--sha1 is not the sha1 of line 1 of new.py", complaint)

    def test_a_write_that_stops_halfway_leaves_no_row(self):
        written = subprocess.run(
            [sys.executable, str(support.SECURITY), "accept", "--repo", str(self.repo), "--scan", str(self.saved),
             "--rule", "OWN", "--sha1", self.sha1, "--reason", "r" * 400],
            cwd=self.base, env=self.env, capture_output=True, text=True, check=False,
            preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (1500, 1500)),
        )
        self.assertEqual(written.returncode, 2)
        self.assertIn("File too large", written.stderr)
        self.assertEqual((self.base / "council" / "security-accepted.jsonl").read_bytes(), b"")
        self.assertEqual(self.picked("OWN", self.sha1)[0], 0)

    def test_a_rule_or_a_line_text_without_an_open_hit_is_refused(self):
        for rule, sha1, idle in (("ABSENT", self.sha1, "ABSENT"), ("OWN", "0" * 40, "0" * 40)):
            with self.subTest(idle=idle):
                code, complaint, rows = self.picked("OWN", self.sha1, "--rule", rule, "--sha1", sha1)
                self.assertEqual((code, rows), (2, []))
                self.assertIn(f"holds no open hit to accept for {idle}", complaint)

    def test_a_report_of_another_repository_or_none_at_all_is_refused(self):
        self.git("remote", "add", "origin", "https://example.org/one/other.git")
        code, complaint, rows = self.picked("OWN", self.sha1)
        self.assertEqual((code, rows), (2, []))
        self.assertIn("was not taken in this repository", complaint)
        self.saved.write_text('{"findings": [{"rule": "OWN"}]}', encoding="utf-8")
        code, complaint, rows = self.picked("OWN", self.sha1)
        self.assertEqual((code, rows), (2, []))
        self.assertIn("is no JSON report of a scan", complaint)

    def test_a_path_beside_a_report_is_refused(self):
        code, complaint, rows = self.picked("OWN", self.sha1, "--path", "app.py")
        self.assertEqual((code, rows), (2, []))
        self.assertIn("remove --path and --line", complaint)


class TestRules(MemoryCase):
    def ranking(self) -> list[str]:
        result = subprocess.run(
            [sys.executable, str(support.SECURITY), "rules"], cwd=self.base, env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_the_most_accepted_rule_comes_first_with_what_it_looks_for(self):
        self.rule_file("OWN", "Finds keys")
        rare = {**judged("app.py", LINE, 9, "rare"), "rule": "RARE", "description": "Finds rare things"}
        self.ledger(
            rare, judged("app.py", LINE, 3, "a"), judged("app.py", "key = 2", 7, "b"),
            {**judged("app.py", LINE, 5, "c"), **OTHER}, {**rare, "rule": "MUTE+0a1b2c3d", "description": None}, {**rare, "rule": "MUTE+4e5f6a7b", "description": None},
        )
        self.assertEqual(self.ranking(), [
            "3x in 2 files, last 2026-12-07: OWN: Finds keys",
            "2x in 1 file, last 2026-12-09: MUTE: ?",
            "1x in 1 file, last 2026-12-09: RARE: Finds rare things",
        ])

    def test_a_reader_that_stops_early_gets_no_error(self):
        self.ledger(judged("app.py", LINE, 3, "a"))
        with subprocess.Popen(
            [sys.executable, str(support.SECURITY), "rules"], cwd=self.base, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as process:
            process.stdout.close()
            self.assertEqual(process.stderr.read(), b"")

    def test_an_empty_ledger_lists_no_rule(self):
        self.assertEqual(self.ranking(), [])


class TestOpen(MemoryCase):
    def test_only_counts_and_open_hits_are_printed_and_accept_takes_them(self):
        self.replay(("key", hit("OWN", "Finds keys")))
        self.write("app.py", f"{LINE}\nkey = 2\n")
        self.write("notes.j2", "x\n")
        sha1 = hashlib.sha1(LINE.encode()).hexdigest()
        self.accept("--rule", "OWN", "--path", "app.py", "--sha1", sha1, "--line", "1", "--reason", "a test key")
        found = self.report("--open")
        [open_hit] = found.pop("findings")
        self.assertEqual({key: open_hit[key] for key in ("rule", "path", "line")}, {"rule": "OWN", "path": "app.py", "line": 2})
        self.assertEqual({name: count for name, count in found.items() if name != "repository"}, {
            "security": 98, "files": 1, "critical": 0, "high": 0, "medium": 0, "low": 1, "info": 0, "accepted_count": 1, "not_covered_count": 1, "not_followed_count": 0,
            "other_words_count": 0,
        })
        self.assertEqual([len(self.report("--json")[name]) for name in ("findings", "accepted", "not_covered")], [1, 1, 1])
        saved = self.base / "open.json"
        saved.write_text(json.dumps({**found, "findings": [open_hit]}), encoding="utf-8")
        result = self.accept("--scan", str(saved), "--rule", "OWN", "--sha1", open_hit["sha1"], "--reason", "a counter")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.report("--open")["accepted_count"], 2)

    def test_a_scan_without_a_score_says_why_as_json(self):
        self.write("notes.j2", "x\n")
        result = self.scan("--open", env=self.env)
        self.assertEqual((json.loads(result.stdout)["security"], result.returncode), (None, 4))
