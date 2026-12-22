import json
import shutil

from . import support

REPLAY = support.REPO_ROOT / "tests" / "unit" / "fixtures" / "stubs" / "python" / "medusa_replay.py"


def hit(rule: str, issue: str) -> dict:
    return {"severity": "LOW", "rule_id": rule, "issue": issue}


class MemoryCase(support.SecurityCase):
    def setUp(self):
        super().setUp()
        shutil.copy(REPLAY, self.medusa)
        self.medusa.chmod(0o755)

    def replay(self, *marks: tuple[str, dict]) -> None:
        """
        Args:
            marks: the marker and the finding the fake medusa reports for
                every line holding it.
        """
        (self.bin / "replay.json").write_text(json.dumps(marks), encoding="utf-8")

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
        folder = self.package / "rules" / "web"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "own.yaml").write_text(json.dumps({"rules": [{"id": "OWN", "message": rule_text}]}), encoding="utf-8")
        self.replay(("key", hit("OWN", issue)), ("key", hit("OTHER", issue)))
        self.write("app.py", f"{line}\n")
        own, other = self.report("--json")["findings"]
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
                self.assertNotIn(support.PLACEHOLDER, self.scan(env=self.env).stdout)

    def test_the_text_names_each_open_hit_with_its_rule_and_description(self):
        self.described("key = 1", "Finds keys", "Finds keys")
        self.assertEqual(self.scan(env=self.env).stdout.splitlines()[1:], ["- low app.py:1 OWN: Finds keys", "- low app.py:1 OTHER: Finds keys"])
