import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.unit.needs import lacking

from . import support

BLOCK_VALUED = (
    "import json, pathlib, sys; sys.path[:0] = sys.argv[1:3]; import verdict; tree = pathlib.Path(sys.argv[3]); "
    "print(json.dumps([verdict.block_valued(entry, tree) for entry in json.loads(sys.argv[4])]))"
)
USERS = (
    "users:\n  flowise:\n    password:\n      algorithm: strong_password\n      validation: '^.{12,}$'\n"
    "    token:\n    empty_password:\n    # comment\n  other:\n    - password:\n        length: 3\n"
    "  password:\n    hunter2\n  db_password:\n    \"a: b\"\n  password:\n    -hunter2\n"
    "  password:\n    'kind': generated\n"
    "  password:\n    \"x\\\": secret\"\n  list:\n    - password:\n      username: alice\n"
    "  password:\n    -foo: bar\n"
)


class TestBlockValued(unittest.TestCase):
    def test_only_a_password_key_holding_an_indented_block_is_dropped(self):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tree / "users.yml").write_text(USERS, encoding="utf-8")
        (tree / "users.json").write_text(USERS, encoding="utf-8")
        rule = "MEDUSA-INFRA-SCAN-004"
        cases = [
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 3}, True),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 10}, True),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 7}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 6}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 12}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 14}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 16}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 18}, True),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 20}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 23}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 25}, True),
            ({"rule_id": [rule], "file": str(tree / "users.yml"), "line": 3}, False),
            ({"rule_id": rule, "file": str(tree / "users.yml"), "line": 99}, False),
            ({"rule_id": rule, "file": str(tree / "users.json"), "line": 3}, False),
            ({"rule_id": rule, "file": "/etc/users.yml", "line": 3}, False),
            ({"rule_id": "FAKE-CRITICAL", "file": str(tree / "users.yml"), "line": 3}, False),
            ("not a finding", False),
        ]
        result = subprocess.run(
            [sys.executable, "-I", "-c", BLOCK_VALUED, str(support.SCRIPTS), str(support.SOURCE), str(tree),
             json.dumps([entry for entry, _ in cases])],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [expected for _, expected in cases])

    def test_unicode_line_separators_in_a_scalar_keep_the_line_medusa_counted(self):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory()))
        separator = chr(0x2028)
        text = f'model: m\nc: "{separator}x_password:{separator}  - k"\npassword:\nd: 1\n'
        (tree / "infer.yml").write_text(text, encoding="utf-8")
        line = next(number for number, row in enumerate(text.split("\n"), 1) if row == "password:")
        entry = {"rule_id": "MEDUSA-INFRA-SCAN-004", "file": str(tree / "infer.yml"), "line": line}
        result = subprocess.run(
            [sys.executable, "-I", "-c", BLOCK_VALUED, str(support.SCRIPTS), str(support.SOURCE), str(tree),
             json.dumps([entry])],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [False])

    def test_a_yaml11_line_break_between_key_and_block_keeps_the_finding(self):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cases = {
            "nel.yml": (f"password:\n#{chr(0x85)}name: |\n  - y\n", False),
            "ls.yml": (f"password:\n#{chr(0x2028)}name: |\n  - y\n", False),
            "ps.yml": (f"password:\n  - y{chr(0x2029)}\n", False),
            "cr.yml": ("password:\n#\rname: |\n  - y\n", False),
            "crlf.yml": ("password:\r\n# note\r\n  - y\r\n", True),
            "mixed.yml": ("password:\n  - y\r\n", True),
            "before.yml": (f"a: 1{chr(0x2028)}\npassword:\n  - y\n", True),
            "comment.yml": ("password:\n# note\n  - y\n", True),
        }
        entries = []
        for name, (text, _) in cases.items():
            (tree / name).write_text(text, encoding="utf-8")
            line = next(number for number, row in enumerate(text.split("\n"), 1) if row.rstrip("\r") == "password:")
            entries.append({"rule_id": "MEDUSA-INFRA-SCAN-004", "file": str(tree / name), "line": line})
        self.assertEqual(self.block_valued(tree, entries), [dropped for _, dropped in cases.values()])

    def test_a_line_led_by_a_unicode_space_and_a_hash_is_no_comment_and_keeps_the_finding(self):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory()))
        leads = {"nbsp.yml": chr(0xA0), "ideographic.yml": chr(0x3000), "emsp.yml": chr(0x2003), "tab.yml": "\t"}
        entries = []
        for name, lead in leads.items():
            (tree / name).write_text(f"model: m\npassword:\n{lead}# x:\n  - a\n", encoding="utf-8")
            entries.append({"rule_id": "MEDUSA-INFRA-SCAN-004", "file": str(tree / name), "line": 2})
        self.assertEqual(self.block_valued(tree, entries), [False, False, False, True])

    def block_valued(self, tree, entries):
        """Args:
            tree: Directory holding the scanned YAML files.
            entries: MEDUSA rule-004 findings to judge.

        Returns:
            Per entry whether verdict drops it as block-valued.
        """
        result = subprocess.run(
            [sys.executable, "-I", "-c", BLOCK_VALUED, str(support.SCRIPTS), str(support.SOURCE), str(tree),
             json.dumps(entries)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class TestScoring(support.SecurityCase):
    def test_changed_and_untracked_files_are_weighted(self):
        self.write("app.py", f"print(1)\ntoken = '{support.PLACEHOLDER}'  # MARK-HIGH\n")
        self.write("new.py", "a = 1  # MARK-LOW\nb = 2\nc = 3  # MARK-MEDIUM\nd = 4  # MARK-INFO\n")
        (self.repo / "gone.py").unlink()
        (self.repo / "link.py").symlink_to(self.repo / "old.py")
        result = self.scan(env=self.env)
        self.assertEqual(
            support.headline(result),
            "🛡️ security 63 % critical 0 (medusa: 4 findings in 2 files: high app.py:2, medium new.py:3, low new.py:1, "
            "info new.py:4; not followed: link.py)\n",
        )
        self.assertEqual(result.returncode, 3, result.stderr)
        argv = json.loads((self.bin / "argv.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [argv[0], *argv[2:4], argv[4], *argv[6:-1]],
            ["scan", "--format", "json", "-o", "--no-cache", "--workers"],
        )
        self.assertGreaterEqual(int(argv[-1]), 1)
        result = self.scan("--json", env=self.env)
        self.assertNotIn(support.PLACEHOLDER, result.stdout + result.stderr)
        found = json.loads(result.stdout)
        self.assertEqual(
            {k: found[k] for k in ("security", "files", "critical", "high", "medium", "low", "info")},
            {"security": 63, "files": 2, "critical": 0, "high": 1, "medium": 1, "low": 1, "info": 1},
        )
        self.assertEqual(
            found["findings"][0],
            {
                "severity": "high", "rule": "FAKE-HIGH", "path": "app.py", "line": 2,
                "sha1": hashlib.sha1(f"token = '{support.PLACEHOLDER}'  # MARK-HIGH".encode()).hexdigest(),
                "context": hashlib.sha1(f"print(1)\ntoken = '{support.PLACEHOLDER}'  # MARK-HIGH".encode()).hexdigest(),
                "before": [hashlib.sha1(b"print(1)").hexdigest()],
                "after": [],
                "description": None,
                "earlier": dict.fromkeys(("same_line", "same_file"), {"count": 0, "reason": None, "date": None, "elsewhere": 0}),
            },
        )
        self.assertEqual(found["accepted"], [])
        home = Path((self.bin / "home.txt").read_text(encoding="utf-8"))
        self.assertNotEqual(home, self.base)
        self.assertTrue(home.name == "home" and home.parent.name.startswith("kvb-security-"), home)

    def test_stderr_names_the_medusa_that_ran_and_where_it_came_from(self):
        self.write("app.py", "print(2)\n")
        result = self.scan(env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"security: medusa {self.medusa} from PATH\n", result.stderr)

    def test_critical_exits_1_and_floors_at_0(self):
        self.write("app.py", "a  # MARK-CRITICAL\nb  # MARK-CRITICAL\nc  # MARK-CRITICAL\n")
        result = self.scan(env=self.env)
        self.assertTrue(result.stdout.startswith("🛡️ security 0 % critical 3 (medusa: 3 findings in 1 file: critical app.py:1, "))
        self.assertEqual(result.returncode, 1)

    def test_more_than_five_locations_are_cut(self):
        self.write("app.py", "".join(f"v{n}  # MARK-LOW\n" for n in range(7)))
        result = self.scan(env=self.env)
        self.assertEqual(
            support.headline(result),
            "🛡️ security 86 % critical 0 (medusa: 7 findings in 1 file: low app.py:1, low app.py:2, low app.py:3, "
            "low app.py:4, low app.py:5, +2 more)\n",
        )
        self.assertEqual(result.returncode, 3)

    def test_clean_and_empty_changes_are_100(self):
        result = self.scan(env=self.env)
        self.assertEqual((result.stdout, result.returncode), ("🛡️ security 100 % critical 0 (medusa: 0 findings in 0 files)\n", 0))
        self.assertFalse((self.bin / "argv.json").exists())
        self.write("app.py", "print(2)\n")
        result = self.scan(env=self.env)
        self.assertEqual((result.stdout, result.returncode), ("🛡️ security 100 % critical 0 (medusa: 0 findings in 1 file)\n", 0))

    def test_missing_medusa_asks_for_a_review_by_hand(self):
        beside = shutil.which("medusa", path=support.GIT_DIR)
        if beside:
            lacking("a git without medusa beside it", f"{beside} stands in the folder of git")
        self.write("app.py", "print(2)\n")
        result = self.scan(env={**self.env, "PATH": support.GIT_DIR})
        self.assertEqual((result.stdout, result.returncode), (f"🛡️ security – (medusa missing: {support.HAND})\n", 4))
        result = self.scan("--json", env={**self.env, "PATH": support.GIT_DIR})
        self.assertEqual(json.loads(result.stdout), {"security": None, "problem": "medusa missing"})

    def test_unreadable_report_asks_for_a_review_by_hand(self):
        self.write("app.py", "print(2)\n")
        result = self.scan(env={**self.env, "MEDUSA_FAKE_SHAPE": "other"})
        self.assertEqual(result.returncode, 4)
        self.assertRegex(result.stdout, r"^🛡️ security – \(medusa report unreadable: .*holds no findings list")

    def test_usage_errors_exit_2(self):
        result = subprocess.run(
            [sys.executable, str(support.SECURITY), "--repo", str(self.repo), "--base", "nope"],
            env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 2)
        result = subprocess.run(
            [sys.executable, str(support.SECURITY), "--repo", str(self.base / "absent"), "--base", "HEAD"],
            env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 2)
