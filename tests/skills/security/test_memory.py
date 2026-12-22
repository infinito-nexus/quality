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
