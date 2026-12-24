import hashlib
import json
import subprocess

from . import support


def digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


class TestAccepted(support.SecurityCase):
    def test_a_row_with_a_line_records_its_neighbours_and_survives_inserted_lines(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.write("app.py", f"a\nb\n{line}\nc\nd\ne\n")
        result = self.accept(
            "--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", digest(line), "--line", "3", "--reason", "fixture marker"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads((self.base / "council" / "security-accepted.jsonl").read_text(encoding="utf-8"))
        self.assertEqual((row["before"], row["after"]), ([digest("b"), digest("a")], [digest("c"), digest("d")]))
        self.write("app.py", f"a\nnew\nb\n{line}\nc\nnew\nd\ne\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((found["findings"], len(found["accepted"])), ([], 1))
        self.write("app.py", f"a\nnew\nb\n{line}\nc\nnew\ne\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((len(found["findings"]), found["accepted"]), (1, []))

    def test_a_lone_cr_in_a_neighbour_keeps_the_row_across_inserted_lines(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.write("app.py", f"{line}\n# a\r# b\n# c\n")
        result = self.accept(
            "--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", digest(line), "--line", "1", "--reason", "fixture marker"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.write("app.py", f"{line}\nnew\n# a\r# b\n# c\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((found["findings"], len(found["accepted"])), ([], 1))

    def test_accepted_false_positive_leaves_the_score_until_its_line_changes(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.write("app.py", f"print(1)\n{line}\n")
        sha1 = hashlib.sha1(line.encode()).hexdigest()
        result = self.accept(
            "--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", sha1, "--line", "2", "--reason", "fixture marker"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        listing = self.base / "council" / "security-accepted.jsonl"
        self.assertEqual(listing.stat().st_mode & 0o777, 0o600)
        row = json.loads(listing.read_text(encoding="utf-8"))
        self.assertEqual(
            {k: row[k] for k in ("rule", "path", "sha1", "reason", "repo")},
            {"rule": "FAKE-CRITICAL", "path": "app.py", "sha1": sha1, "reason": "fixture marker",
             "repo": str(self.repo.resolve())},
        )
        result = self.scan(env=self.env)
        self.assertEqual(
            (result.stdout, result.returncode),
            ("🛡️ security 100 % critical 0 (medusa: 0 findings, 1 accepted in 1 file)\n", 0),
        )
        accepted = json.loads(self.scan("--json", env=self.env).stdout)["accepted"]
        self.assertEqual([(a["rule"], a["path"], a["line"]) for a in accepted], [("FAKE-CRITICAL", "app.py", 2)])
        self.write("app.py", "print(1)\nx = compute(2)  # MARK-CRITICAL\n")
        result = self.scan(env=self.env)
        self.assertEqual(
            (support.headline(result), result.returncode),
            ("🛡️ security 50 % critical 1 (medusa: 1 finding in 1 file: critical app.py:2)\n", 1),
        )

    def test_one_acceptance_never_hides_an_identical_line_elsewhere(self):
        twin = "x = fetch(url)  # MARK-HIGH"
        self.write("app.py", f"print(1)\n{twin}\ny = 2\n{twin}\n")
        sha1 = hashlib.sha1(twin.encode()).hexdigest()
        both = ("🛡️ security 50 % critical 0 (medusa: 2 findings in 1 file: high app.py:2, high app.py:4)\n", 3)
        listing = self.base / "council" / "security-accepted.jsonl"
        listing.parent.mkdir(parents=True)
        listing.write_text(json.dumps({"rule": "FAKE-HIGH", "path": "app.py", "sha1": sha1, "repo": str(self.repo.resolve())}) + "\n", encoding="utf-8")
        result = self.scan(env=self.env)
        self.assertEqual((support.headline(result), result.returncode), both)
        listing.unlink()
        refused = self.accept("--rule", "FAKE-HIGH", "--path", "app.py", "--sha1", sha1, "--reason", "fixture")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("--sha1 names a line of app.py; name it with --line", refused.stderr)
        self.assertFalse(listing.exists())
        wrong = self.accept("--rule", "FAKE-HIGH", "--path", "app.py", "--sha1", sha1, "--line", "3", "--reason", "fixture")
        self.assertEqual(wrong.returncode, 2)
        self.assertIn("--sha1 is not the sha1 of line 3 of app.py", wrong.stderr)
        named = self.accept("--rule", "FAKE-HIGH", "--path", "app.py", "--sha1", sha1, "--line", "4", "--reason", "fixture")
        self.assertEqual(named.returncode, 0, named.stderr)
        result = self.scan(env=self.env)
        self.assertEqual(
            (support.headline(result), result.returncode),
            ("🛡️ security 75 % critical 0 (medusa: 1 finding, 1 accepted in 1 file: high app.py:2)\n", 3),
        )
        self.write("app.py", f"print(1)\n{twin}\ny = 3\n{twin}\n")
        result = self.scan(env=self.env)
        self.assertEqual((support.headline(result), result.returncode), both)

    def test_kept_rows_count_and_broken_rows_stop(self):
        text = "FROM debian  # MARK-FILE\n"
        self.write("Dockerfile", text)
        kept = self.base / ".local" / "state" / "agents-council" / "security-accepted.jsonl"
        kept.parent.mkdir(parents=True)
        sha1 = hashlib.sha1(text.encode()).hexdigest()
        kept.write_text(json.dumps({"rule": "FAKE-FILE", "path": "Dockerfile", "sha1": sha1, "repo": str(self.repo.resolve())}) + "\n", encoding="utf-8")
        result = self.scan(env=self.env)
        self.assertEqual(result.stdout, "🛡️ security 100 % critical 0 (medusa: 0 findings, 1 accepted in 1 file)\n")
        kept.write_text('{"rule": "FAKE-HIGH"}\n', encoding="utf-8")
        result = self.scan(env=self.env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("security-accepted.jsonl:1: want a JSON row with rule, path and sha1", result.stderr)
        result = self.accept("--rule", "R", "--path", "app.py", "--sha1", "XYZ", "--reason", "r")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--sha1 must be 40 lowercase hex digits", result.stderr)

    def test_a_file_level_finding_is_accepted_by_the_sha1_of_its_file_until_the_file_changes(self):
        text = "FROM debian  # MARK-FILE\n"
        self.write("Dockerfile", text)
        sha1 = hashlib.sha1(text.encode()).hexdigest()
        self.assertEqual(json.loads(self.scan("--json", env=self.env).stdout)["findings"][0]["sha1"], sha1)
        result = self.accept("--rule", "FAKE-FILE", "--path", "Dockerfile", "--sha1", sha1, "--reason", "fixture")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.scan(env=self.env)
        self.assertEqual(result.stdout, "🛡️ security 100 % critical 0 (medusa: 0 findings, 1 accepted in 1 file)\n")
        self.write("Dockerfile", text + "USER app\n")
        self.assertEqual(self.scan(env=self.env).returncode, 3)

    def test_a_hit_on_a_line_the_file_does_not_have_never_rides_on_an_accepted_file(self):
        text = "FROM debian  # MARK-FILE MARK-BEYOND\n"
        self.write("Dockerfile", text)
        where = ("--path", "Dockerfile", "--sha1", digest(text), "--reason", "fixture")
        self.assertEqual(self.accept("--rule", "FAKE-FILE", *where).returncode, 0)
        [left] = json.loads(self.scan("--json", env=self.env).stdout)["findings"]
        self.assertEqual(left["rule"].partition("+")[:2], ("FAKE-FILE", "+"))
        self.assertEqual(self.accept("--rule", left["rule"], *where).returncode, 0)
        self.assertEqual(self.scan(env=self.env).returncode, 0)

    def test_a_hit_without_a_rule_and_a_line_is_accepted_by_a_name_no_other_hit_has(self):
        for image, linter in (("debian", "AnsibleScanner:yaml-truthy"), ("yaml-truthy", "AnsibleScanner")):
            text = f"FROM {image}  # MARK-LINTER\n# MARK-LINTER\n"
            self.write("Dockerfile", text)
            hits = json.loads(self.scan("--json", env=self.env).stdout)["findings"]
            self.assertEqual([(hit["rule"].partition("+")[0], hit["line"], hit["sha1"]) for hit in hits], [(linter, None, digest(text))] * 2)
            for number, hit in enumerate(hits, 1):
                result = self.accept("--rule", hit["rule"], "--path", "Dockerfile", "--sha1", hit["sha1"], "--reason", "fixture")
                self.assertEqual(result.returncode, 0, result.stderr)
                found = json.loads(self.scan("--json", env=self.env).stdout)
                self.assertEqual([left["rule"] for left in found["findings"]], [left["rule"] for left in hits[number:]])

    def test_a_sha1_of_no_line_and_not_of_the_file_is_never_accepted(self):
        self.write("app.py", "print(1)\n")
        future = hashlib.sha1(b"eval(x)  # MARK-HIGH").hexdigest()
        result = self.accept("--rule", "FAKE-HIGH", "--path", "app.py", "--sha1", future, "--reason", "fixture")
        self.assertEqual(result.returncode, 2)
        self.assertIn("names no line of app.py and is not the sha1 of the whole file", result.stderr)

    def test_a_linked_ledger_refuses_accept_and_leaves_the_target_alone(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.write("app.py", f"{line}\n")
        sha1 = hashlib.sha1(line.encode()).hexdigest()
        council = self.base / "council"
        council.mkdir()
        target = self.base / "target.rc"
        target.write_text("export KEPT=1\n", encoding="utf-8")
        for name, points_to in (("file", target), ("dangling", self.base / "new.rc")):
            with self.subTest(name):
                listing = council / "security-accepted.jsonl"
                listing.symlink_to(points_to)
                result = self.accept(
                    "--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", sha1, "--line", "1", "--reason", "fixture"
                )
                listing.unlink()
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("security: accepted-findings ledger", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "export KEPT=1\n")
        self.assertFalse((self.base / "new.rc").exists())

    def test_a_linked_council_root_refuses_accept(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.write("app.py", f"{line}\n")
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (self.base / "council").symlink_to(elsewhere)
        sha1 = hashlib.sha1(line.encode()).hexdigest()
        result = self.accept(
            "--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", sha1, "--line", "1", "--reason", "fixture"
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_one_accept_takes_every_rule_of_a_line(self):
        line = "z = both()  # MARK-HIGH MARK-LOW"
        self.write("app.py", f"{line}\n")
        sha1 = hashlib.sha1(line.encode()).hexdigest()
        result = self.accept(
            "--rule", "FAKE-HIGH", "--rule", "FAKE-LOW", "--path", "app.py", "--sha1", sha1, "--line", "1", "--reason", "fixture"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("accepted FAKE-HIGH, FAKE-LOW app.py", result.stdout)
        result = self.scan(env=self.env)
        self.assertEqual(result.stdout, "🛡️ security 100 % critical 0 (medusa: 0 findings, 2 accepted in 1 file)\n")

    def accept_marker(self, line):
        """Args:
            line: The flagged second line of app.py to write and accept.
        """
        self.write("app.py", f"print(1)\n{line}\n")
        result = self.accept(
            "--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", digest(line), "--line", "2", "--reason", "fixture marker"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def fresh_repository(self, name):
        """Args:
            name: The folder under the test base that becomes self.repo, a
                new repository with one commit of its own.
        """
        self.repo = self.base / name
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("seed.py", f"print({name!r})\n")
        self.git("add", "-A")
        self.git("commit", "-qm", name)

    def scanned(self, env):
        """Args:
            env: The environment the scan runs with.

        Returns:
            The scan's JSON report of self.repo.
        """
        return json.loads(self.scan("--json", env=env).stdout)

    def test_an_acceptance_holds_for_its_repository_only(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.accept_marker(line)
        first = self.repo
        self.assertEqual(len(self.scanned(self.env)["accepted"]), 1)
        self.fresh_repository("other")
        self.write("app.py", f"print(1)\n{line}\n")
        found = self.scanned(self.env)
        self.assertEqual((len(found["findings"]), found["accepted"]), (1, []))
        self.repo = first
        self.assertEqual(len(self.scanned(self.env)["accepted"]), 1)

    def test_an_acceptance_in_a_root_ending_in_a_space_never_lands_on_its_trimmed_sibling(self):
        line = "x = compute()  # MARK-CRITICAL"
        sibling = self.repo
        self.fresh_repository(f"{sibling.name} ")
        self.accept_marker(line)
        self.assertEqual(len(self.scanned(self.env)["accepted"]), 1)
        self.repo = sibling
        self.write("app.py", f"print(1)\n{line}\n")
        found = self.scanned(self.env)
        self.assertEqual((len(found["findings"]), found["accepted"]), (1, []))

    def test_an_inherited_git_dir_never_swaps_the_history_the_scan_reads(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.accept_marker(line)
        first = self.repo
        self.fresh_repository("other")
        self.repo = first
        found = self.scanned({**self.env, "GIT_DIR": str(self.base / "other" / ".git")})
        self.assertEqual((found["findings"], len(found["accepted"])), ([], 1))

    def test_an_acceptance_holds_in_every_checkout_of_its_repository(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.accept_marker(line)
        self.assertEqual(len(json.loads((self.base / "council" / "security-accepted.jsonl").read_text(encoding="utf-8").splitlines()[0])["repo_id"]), 40)
        first = self.repo
        clone = self.base / "clone"
        subprocess.run(["git", "clone", "-q", str(first), str(clone)], env=self.env, check=True, capture_output=True)
        self.repo = clone
        self.write("app.py", f"print(1)\n{line}\n")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((found["findings"], len(found["accepted"])), ([], 1))

    def test_a_shallow_checkout_is_refused_until_its_history_is_whole(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.git("commit", "-q", "--allow-empty", "-m", "second")
        source = self.repo.as_uri()
        self.repo = self.base / "cut"
        subprocess.run(["git", "clone", "-q", "--depth", "1", source, str(self.repo)], env=self.env, check=True, capture_output=True)
        self.write("app.py", f"print(1)\n{line}\n")
        flags = ("--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", digest(line), "--line", "2", "--reason", "fixture marker")
        refused = self.accept(*flags)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("is a shallow clone", refused.stderr)
        self.assertFalse((self.base / "council" / "security-accepted.jsonl").exists())
        self.git("fetch", "-q", "--unshallow")
        self.assertEqual(self.accept(*flags).returncode, 0)

    def test_a_row_without_repo_id_follows_its_repo_path_while_that_exists(self):
        line = "x = compute()  # MARK-CRITICAL"
        self.write("app.py", f"print(1)\n{line}\n")
        listing = self.base / "council" / "security-accepted.jsonl"
        self.assertEqual(
            self.accept(
                "--rule", "FAKE-CRITICAL", "--path", "app.py", "--sha1", digest(line), "--line", "2", "--reason", "fixture marker"
            ).returncode,
            0,
        )
        row = json.loads(listing.read_text(encoding="utf-8"))
        del row["repo_id"], row["origin"]
        listing.write_text(json.dumps(row) + "\n", encoding="utf-8")
        self.assertEqual(len(json.loads(self.scan("--json", env=self.env).stdout)["accepted"]), 1)
        row["repo"] = str(self.base / "gone")
        listing.write_text(json.dumps(row) + "\n", encoding="utf-8")
        found = json.loads(self.scan("--json", env=self.env).stdout)
        self.assertEqual((len(found["findings"]), found["accepted"]), (1, []))
