import pytest

from quality.adapters.presenceline import presence_assertion
from quality.adapters.textpresence import text_presence
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.test_waivers import IGNORE, REFUSED, WAIVABLE, outcome

RULE = "test.presence-assertion"
PATH = "tests/test_page.py"
HEAD = "import re\nimport subprocess\nimport unittest\nfrom pathlib import Path\n\nHUB = Path('hub')\nRE = re.compile(r'release (.*)')\n\n\n"


def reported(root, body: str, rule) -> list:
    """
    Args:
        root: Folder the snapshot is written to.
        body: Test module source below the imports.
        rule: The builtin to run.

    Returns:
        The source text of each line the builtin reports.
    """
    source = HEAD + body
    hits = rule(bound_of(RULE, "builtin", {PATH: "python"}), snapshot_of(root, {PATH: source}))
    lines = source.splitlines()
    return [lines[hit.line - 1].strip() for hit in hits]


MIXED = (
    "class PageTest(unittest.TestCase):\n"
    "    def test_page(self):\n"
    "        done = subprocess.run(['build'], capture_output=True, text=True)\n"
    "        self.assertEqual(done.returncode, 0)\n"
    "        self.assertIn('if (entry.held)', (HUB / 'page-tree.js').read_text())\n"
)

CASES = {
    "behaviour line stays clean, the presence line is reported": (MIXED, ["self.assertIn('if (entry.held)', (HUB / 'page-tree.js').read_text())"]),
    "a subprocess run beside an f-string needle": (
        "class DockerTest(unittest.TestCase):\n"
        "    def test_release(self):\n"
        "        folder = 'x'\n"
        "        subprocess.run(['build', folder], check=True)\n"
        "        self.assertIn(f'release {folder}\\n', Path('Dockerfile').read_text())\n",
        ["self.assertIn(f'release {folder}\\n', Path('Dockerfile').read_text())"],
    ),
    "a regex extract compared with a value": (
        "def test_release():\n"
        "    value = 'v1'\n"
        "    subprocess.run(['build', value], check=True)\n"
        "    assert RE.search(Path('Dockerfile').read_text()).group(1) == value\n",
        ["assert RE.search(Path('Dockerfile').read_text()).group(1) == value"],
    ),
    "a haystack read in setUp": (
        "class PageTest(unittest.TestCase):\n"
        "    def setUp(self):\n"
        "        self.text = Path('Dockerfile').read_text()\n"
        "\n"
        "    def test_page(self):\n"
        "        subprocess.run(['build'], check=True)\n"
        "        self.assertIn('FROM scratch', self.text)\n",
        ["self.assertIn('FROM scratch', self.text)"],
    ),
    "a guard whose replace result is assigned": (
        "class PageTest(unittest.TestCase):\n"
        "    def test_page(self):\n"
        "        source = Path('page.js').read_text()\n"
        "        self.assertIn('held', source)\n"
        "        broken = source.replace('held', 'free')\n"
        "        done = subprocess.run(['check', broken], capture_output=True, text=True)\n"
        "        self.assertEqual(done.returncode, 1)\n",
        [],
    ),
    "a guard whose replace result is passed on": (
        "class PageTest(unittest.TestCase):\n"
        "    def test_page(self):\n"
        "        source = Path('page.js').read_text()\n"
        "        self.assertIn('held', source)\n"
        "        subprocess.run(['check', source.replace('held', 'free')], check=True)\n",
        [],
    ),
    "a guard whose replace result is discarded": (
        "class PageTest(unittest.TestCase):\n"
        "    def test_page(self):\n"
        "        source = Path('page.js').read_text()\n"
        "        self.assertIn('held', source)\n"
        "        source.replace('held', 'free')\n"
        "        subprocess.run(['check', source], check=True)\n",
        ["self.assertIn('held', source)"],
    ),
    "a guard followed by an uncalled function that replaces": (
        "class PageTest(unittest.TestCase):\n"
        "    def test_page(self):\n"
        "        source = Path('page.js').read_text()\n"
        "        self.assertIn('held', source)\n"
        "        def later():\n"
        "            return source.replace('held', 'free')\n"
        "        subprocess.run(['check'], check=True)\n",
        ["self.assertIn('held', source)"],
    ),
    "a regex extract held in a name": (
        "def test_release():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    release = RE.search(Path('Dockerfile').read_text()).group(1)\n"
        "    assert release == 'v1'\n",
        ["assert release == 'v1'"],
    ),
    "a plain name compared with a value": (
        "def test_release():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    release = Path('Dockerfile').read_text().strip()\n"
        "    assert release == 'v1'\n",
        [],
    ),
    "a patch of an unrelated target": (
        "class PageTest(unittest.TestCase):\n"
        "    @patch('time.time')\n"
        "    def test_page(self, clock):\n"
        "        subprocess.run(['build'], check=True)\n"
        "        self.assertIn('held', Path('page.js').read_text())\n",
        ["self.assertIn('held', Path('page.js').read_text())"],
    ),
    "a patch of the read": (
        "class PageTest(unittest.TestCase):\n"
        "    @patch('builtins.open')\n"
        "    def test_page(self, opened):\n"
        "        subprocess.run(['build'], check=True)\n"
        "        self.assertIn('held', Path('page.js').read_text())\n",
        [],
    ),
    "a file the test writes": (
        "def test_written():\n"
        "    path = Path('generated.txt')\n"
        "    path.write_text('ok')\n"
        "    subprocess.run(['build', str(path)], check=True)\n"
        "    assert 'ok' in path.read_text()\n",
        [],
    ),
    "a file the test writes, read into a name": (
        "def test_written():\n"
        "    path = Path('generated.txt')\n"
        "    path.write_text('ok')\n"
        "    subprocess.run(['build', str(path)], check=True)\n"
        "    text = path.read_text()\n"
        "    assert 'ok' in text\n",
        [],
    ),
    "a repository file beside a written one": (
        "def test_written():\n"
        "    path = Path('generated.txt')\n"
        "    path.write_text('ok')\n"
        "    subprocess.run(['build', str(path)], check=True)\n"
        "    assert 'ok' in Path('Dockerfile').read_text()\n",
        ["assert 'ok' in Path('Dockerfile').read_text()"],
    ),
    "a file the test writes, read into an annotated name": (
        "def test_written():\n"
        "    path = Path('generated.txt')\n"
        "    path.write_text('ok')\n"
        "    subprocess.run(['build', str(path)], check=True)\n"
        "    text: str = path.read_text()\n"
        "    assert 'ok' in text\n",
        [],
    ),
    "a regex extract held in an annotated name": (
        "def test_release():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    release: str = RE.search(Path('Dockerfile').read_text()).group(1)\n"
        "    assert release == 'v1'\n",
        ["assert release == 'v1'"],
    ),
    "a file written through an alias": (
        "def test_written():\n"
        "    path = Path('generated.txt')\n"
        "    alias = path\n"
        "    alias.write_text('ok')\n"
        "    subprocess.run(['build', str(path)], check=True)\n"
        "    assert 'ok' in path.read_text()\n",
        [],
    ),
    "a repository file beside a file written through an alias": (
        "def test_written():\n"
        "    path = Path('generated.txt')\n"
        "    alias = path\n"
        "    alias.write_text('ok')\n"
        "    subprocess.run(['build', str(path)], check=True)\n"
        "    assert 'ok' in Path('Dockerfile').read_text()\n",
        ["assert 'ok' in Path('Dockerfile').read_text()"],
    ),
    "a read patched by a context manager": (
        "def test_page():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    with patch('pathlib.Path.read_text', return_value='held'):\n"
        "        assert 'held' in Path('page.js').read_text()\n",
        [],
    ),
    "a read after the context manager of the patch": (
        "def test_page():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    with patch('pathlib.Path.read_text', return_value='held'):\n"
        "        pass\n"
        "    assert 'held' in Path('page.js').read_text()\n",
        ["assert 'held' in Path('page.js').read_text()"],
    ),
    "a context manager patching an unrelated target": (
        "def test_page():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    with patch('time.time'):\n"
        "        assert 'held' in Path('page.js').read_text()\n",
        ["assert 'held' in Path('page.js').read_text()"],
    ),
    "a negated regex search": (
        "def test_page():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    assert not re.search('held', Path('page.js').read_text())\n",
        [],
    ),
    "a doubly negated regex search": (
        "def test_page():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    assert not re.search('held', Path('page.js').read_text()) is None\n",
        ["assert not re.search('held', Path('page.js').read_text()) is None"],
    ),
    "a positive regex search": (
        "def test_page():\n"
        "    subprocess.run(['build'], check=True)\n"
        "    assert re.search('held', Path('page.js').read_text())\n",
        ["assert re.search('held', Path('page.js').read_text())"],
    ),
    "a startswith check is no listed form": (
        "class IdTest(unittest.TestCase):\n"
        "    def test_id(self):\n"
        "        subprocess.run(['build'], check=True)\n"
        "        self.assertTrue(Path('rule.txt').read_text().startswith('ux.'))\n",
        [],
    ),
    "run output": (
        "class RunTest(unittest.TestCase):\n"
        "    def test_run(self):\n"
        "        done = subprocess.run(['build'], capture_output=True, text=True)\n"
        "        self.assertIn('ok', done.stdout)\n",
        [],
    ),
    "a file under tmp_path": (
        "def test_written(tmp_path):\n"
        "    target = tmp_path / 'out.txt'\n"
        "    subprocess.run(['build', str(target)], check=True)\n"
        "    assert 'ok' in target.read_text()\n",
        [],
    ),
    "an absence check on a read file": (
        "class PolicyTest(unittest.TestCase):\n"
        "    def test_policy(self):\n"
        "        subprocess.run(['build'], check=True)\n"
        "        self.assertNotIn('python -c', Path('Makefile').read_text())\n",
        [],
    ),
    "a presence-only test the older rule reports on its def line": (
        "class PageTest(unittest.TestCase):\n    def test_page(self):\n        self.assertIn('held', Path('page.js').read_text())\n",
        [],
    ),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_each_case_reports_exactly_its_lines(tmp_path, name):
    body, expected = CASES[name]
    assert reported(tmp_path, body, presence_assertion) == expected


def test_the_presence_only_test_is_the_older_rules_finding(tmp_path):
    body = CASES["a presence-only test the older rule reports on its def line"][0]
    assert reported(tmp_path, body, text_presence) == ["def test_page(self):"]


def test_the_behaviour_line_of_the_mixed_test_is_never_reported(tmp_path):
    assert "self.assertEqual(done.returncode, 0)" not in reported(tmp_path, MIXED, presence_assertion)


def test_a_haystack_swapped_for_run_output_is_no_longer_reported(tmp_path):
    swapped = MIXED.replace("(HUB / 'page-tree.js').read_text()", "done.stdout")
    assert reported(tmp_path, swapped, presence_assertion) == []


def test_a_test_case_whose_bases_close_a_circle_is_still_judged(tmp_path):
    circle = "class Loop(TestCase):\n    pass\n\n\nclass TestCase(Loop):\n    pass\n\n\n"
    unknown = MIXED.replace("self.assertIn", "self.nowhere()\n        self.assertIn")
    source = circle + unknown.replace("unittest.TestCase", "TestCase")
    assert reported(tmp_path, source, presence_assertion) == ["self.assertIn('if (entry.held)', (HUB / 'page-tree.js').read_text())"]


def refusal(root, files: dict, refused_path: str, refused_row) -> None:
    """
    Args:
        root: Folder the snapshot is written to.
        files: The snapshot files by path.
        refused_path: File the refusal is expected on.
        refused_row: Row of the refusal, or None for the row of the finding.
    """
    hits = presence_assertion(bound_of(RULE, "builtin", {PATH: "python"}), snapshot_of(root, files))
    row = next(hit.line for hit in hits)
    expected = sorted([(RULE, PATH, row), (REFUSED, refused_path, row if refused_row is None else refused_row)])
    assert outcome(root, files, hits) == expected


def test_a_nocheck_on_the_assertion_line_is_refused_and_leaves_the_finding(tmp_path):
    line = "        self.assertIn('if (entry.held)', (HUB / 'page-tree.js').read_text())"
    source = HEAD + MIXED.replace(line, f"{line}  # nocheck: {RULE} -- the page is quoted")
    refusal(tmp_path, {PATH: source}, PATH, None)


def test_an_ignore_entry_is_refused_and_leaves_the_finding(tmp_path):
    files = {PATH: HEAD + MIXED, ".qualityignore.yml": IGNORE.format(waivable=WAIVABLE, name=RULE)}
    refusal(tmp_path, files, ".qualityignore.yml", 3)


def test_a_javascript_assert_match_on_a_repository_file_is_not_checked(tmp_path):
    source = "const assert = require('assert');\nconst fs = require('fs');\nit('holds', () => {\n  assert.match(fs.readFileSync('page.js', 'utf8'), /held/);\n});\n"
    path = "tests/page.test.js"
    hits = presence_assertion(bound_of(RULE, "builtin", {path: "javascript"}), snapshot_of(tmp_path, {path: source}))
    assert hits == []
