import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from . import support

COUNT = 40
RULE = "MEDUSA-INFRA-SCAN-004"
PROBE = (
    "import json, pathlib, sys; sys.path[:0] = sys.argv[1:3]; import ledger, verdict; "
    "from quality.agent import ledger as shared; tree = pathlib.Path(sys.argv[3]); entries = json.loads(sys.argv[4]); "
    "reads = []; real = shared.text_of; shared.text_of = lambda path: reads.append(str(path)) or real(path); "
    "splits = []; split = getattr(shared, 'split_lf', None); lf = shared.lf_lines; "
    "split and split.cache_clear(); "
    "shared.lf_lines = lambda text: splits.append(1) or lf(text); "
    "found = [verdict.finding(entry, tree, {}, {}) for entry in entries]; "
    "dropped = [verdict.block_valued(entry, tree) for entry in entries]; "
    "print(json.dumps({'found': found, 'dropped': dropped, 'reads': reads, 'splits': split.cache_info().misses if split else len(splits)}))"
)


def probe(tree: Path, entries: list[dict]) -> dict:
    result = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(support.SCRIPTS), str(support.SOURCE), str(tree), json.dumps(entries)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


class TestScanCost(unittest.TestCase):
    def test_a_file_is_read_and_split_once_for_all_its_findings(self):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory()))
        text = "".join(f"password:\n  - a{n}\n" for n in range(COUNT))
        (tree / "x.yml").write_text(text, encoding="utf-8")
        entries = [{"severity": "low", "rule_id": RULE, "file": "x.yml", "line": 1 + 2 * n} for n in range(COUNT)]
        result = probe(tree, entries)
        self.assertEqual(result["reads"], [str(tree / "x.yml")])
        self.assertEqual(result["splits"], 1)
        self.assertEqual(len(result["found"]), COUNT)
        self.assertEqual(result["dropped"], [True] * COUNT)

    def test_findings_equal_those_computed_straight_from_the_shared_functions(self):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory()))
        text = "a: 1\npassword:\n  - a\n\n# c\npassword: x\n"
        (tree / "x.yml").write_text(text, encoding="utf-8")
        lines, held = [2, 6, 99, 0, None], [2, 6, None, None, None]
        entries = [{"severity": "low", "rule_id": RULE, "file": "x.yml", "line": n} for n in lines]
        result = probe(tree, entries)
        script = (
            "import json, sys; sys.path[:0] = sys.argv[1:2]; from quality.agent import ledger as s; "
            "t = open(sys.argv[2], encoding='utf-8').read(); "
            "print(json.dumps([[s.fingerprint(t, n), s.neighbours(t, n)] for n in json.loads(sys.argv[3])]))"
        )
        direct = json.loads(subprocess.run(
            [sys.executable, "-I", "-c", script, str(support.SOURCE), str(tree / "x.yml"), json.dumps(held)],
            capture_output=True, text=True, check=True,
        ).stdout)
        got = [[[f["sha1"], f["context"]], [f["before"], f["after"]]] for f in result["found"]]
        self.assertEqual(got, direct)
        self.assertEqual(result["dropped"], [True, False, False, False, False])

    def test_opens_block_stops_at_the_first_content_line(self):
        tree = Path(self.enterContext(tempfile.TemporaryDirectory()))
        script = """
import sys
sys.path[:0] = sys.argv[1:3]
import verdict


class Lines(tuple):
    seen = []

    def __getitem__(self, i):
        if isinstance(i, int):
            Lines.seen.append(i)
        return tuple.__getitem__(self, i)


lines = Lines(["password:", "  - a"] + ["  - b"] * 500)
ok = verdict.opens_block(lines, 1, verdict.BLOCK_VALUED["MEDUSA-INFRA-SCAN-004"])
print(ok, max(Lines.seen))
"""
        result = subprocess.run(
            [sys.executable, "-I", "-c", script, str(support.SCRIPTS), str(support.SOURCE)],
            capture_output=True, text=True, check=False, cwd=tree,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["True", "1"])
