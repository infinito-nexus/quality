import ast

import pytest

from quality import QualityError
from quality.adapters.pymodules import Index
from quality.adapters.textpresence import Tests
from tests.unit.support import Files, def_lines, flagged_by

PATH = "tests/test_lint.py"
DEEP = "x = " + " + ".join(["'a'"] * 3000) + "\n\n\ndef test_deep():\n    assert 'a' in x\n"
HEAD = (
    "import os\nimport re\nimport unittest\nfrom pathlib import Path\n\nimport pytest\n\n"
    "from tools.files import project_files\n\n"
    "ROOT = Path(__file__).resolve().parents[1]\nOPEN = re.compile(r\"python3? -c '\")\nHEREDOC = re.compile(r'python3? - <<')\n"
    "PATTERN = re.compile(r'set -e')\n\n\n"
    "def bookkept(lines):\n"
    "    found = []\n"
    "    index = 0\n"
    "    while index < len(lines):\n"
    "        line = lines[index]\n"
    "        if 'python' not in line:\n"
    "            index += 1\n"
    "            continue\n"
    "        end = None\n"
    "        if OPEN.search(line):\n"
    "            end = index\n"
    "        if end is None and HEREDOC.search(line):\n"
    "            end = index\n"
    "        if end is not None:\n"
    "            found.append(index + 1)\n"
    "        index += 1\n"
    "    return found\n\n\n"
    "def plain(lines):\n"
    "    found = []\n"
    "    for number, line in enumerate(lines, start=1):\n"
    "        if 'python' not in line:\n"
    "            continue\n"
    "        if OPEN.search(line) or HEREDOC.search(line):\n"
    "            found.append(number)\n"
    "    return found\n\n\n"
    "def excepted(lines):\n"
    "    found = []\n"
    "    for number, line in enumerate(lines, start=1):\n"
    "        if OPEN.search(line) and not line.rstrip().endswith(\"'\"):\n"
    "            found.append(number)\n"
    "    return found\n\n\n"
)
TOOLS = (
    "import os\nfrom pathlib import Path\n\n"
    "ROOT = Path(__file__).resolve().parents[1]\n\n\n"
    "def project_files():\n"
    "    found = []\n"
    "    for folder, _dirs, names in os.walk(ROOT):\n"
    "        found.extend(str(Path(folder) / name) for name in names)\n"
    "    return found\n"
)
LISTINGS = {
    "rglob": "sorted(ROOT.rglob('*.sh'))",
    "glob": "ROOT.glob('*.sh')",
    "iterdir": "(ROOT / 'bin').iterdir()",
    "listdir": "[ROOT / name for name in os.listdir(ROOT)]",
    "os.walk in a helper": "project_files()",
}
NAMED = {
    "path": "[ROOT / 'install.sh']",
    "glob without a wildcard": "ROOT.glob('install.sh')",
    "rglob without a wildcard": "sorted(ROOT.rglob('install.sh'))",
}
SCAN = (
    "class TestNoInlinePython(unittest.TestCase):\n"
    "    def test_no_inline_python_bodies(self):\n"
    "        offenders = []\n"
    "        for path in {files}:\n"
    "            offenders += {helper}(Path(path).read_text().splitlines())\n"
    "        if offenders:\n"
    "            self.fail(str(offenders))\n"
)
EVERY = (
    "def test_every_script_sets_errexit():\n"
    "    missing = []\n"
    "    for path in {files}:\n"
    "        if 'set -e' {operator} Path(path).read_text():\n"
    "            missing.append(str(path))\n"
    "    assert missing == []\n"
)
OFFENDERS = (
    "class TestScripts(unittest.TestCase):\n"
    "    def test_every_script_sets_errexit(self):\n"
    "        offenders = [str(path) for path in {files} if 'set -e' {operator} Path(path).read_text()]\n"
    "        self.assertEqual(offenders, [])\n"
)
SCOPED = {
    "loop": (
        "def test_every_bash_script_sets_errexit():\n"
        "    offenders = []\n"
        "    for path in {files}:\n"
        "        text = Path(path).read_text()\n"
        "        if 'bash' in text and 'set {flag}' {operator} text:\n"
        "            offenders.append(path)\n"
        "    assert offenders == []\n"
    ),
    "offenders comprehension": (
        "class TestScripts(unittest.TestCase):\n"
        "    def test_every_bash_script_sets_errexit(self):\n"
        "        offenders = [p for p in {files} if 'bash' in Path(p).read_text() and 'set {flag}' {operator} Path(p).read_text()]\n"
        "        self.assertEqual(offenders, [])\n"
    ),
    "self.fail": (
        "class TestScripts(unittest.TestCase):\n"
        "    def test_every_bash_script_sets_errexit(self):\n"
        "        for path in {files}:\n"
        "            text = Path(path).read_text()\n"
        "            if 'bash' in text and 'set {flag}' {operator} text:\n"
        "                self.fail(str(path))\n"
    ),
    "first line scope": (
        "def test_every_bash_script_sets_errexit():\n"
        "    offenders = []\n"
        "    for path in {files}:\n"
        "        text = Path(path).read_text()\n"
        "        first = text.splitlines()[0]\n"
        "        if 'bash' in first and 'set {flag}' {operator} text:\n"
        "            offenders.append(path)\n"
        "    assert offenders == []\n"
    ),
    "line list": (
        "def test_every_bash_script_sets_errexit():\n"
        "    offenders = []\n"
        "    for path in {files}:\n"
        "        lines = Path(path).read_text().splitlines()\n"
        "        if 'bash' in lines[0] and 'set {flag}' {operator} lines:\n"
        "            offenders.append(path)\n"
        "    assert offenders == []\n"
    ),
    "demand beside line hits": (
        "class TestScripts(unittest.TestCase):\n"
        "    def test_every_script_sets_errexit_and_inlines_no_python(self):\n"
        "        offenders = []\n"
        "        for path in {files}:\n"
        "            text = Path(path).read_text()\n"
        "            offenders += plain(text.splitlines())\n"
        "            if 'set {flag}' {operator} text:\n"
        "                offenders.append(path)\n"
        "        if offenders:\n"
        "            self.fail(str(offenders))\n"
    ),
}
ASSERTION = (
    "class TestScripts(unittest.TestCase):\n"
    "    def test_every_traced_script_sets_errexit(self):\n"
    "        for path in sorted(ROOT.rglob('*.sh')):\n"
    "            text = path.read_text()\n"
    "            lines = text.splitlines()\n"
    "            {assertion}\n"
)
ASSERTIONS = {
    "or": "assert 'set -e' in text or 'set -x' not in text",
    "negated and": "assert not ('set -x' in text and 'set -e' not in text)",
    "assertTrue": "self.assertTrue('set -e' in text or 'set -x' not in text)",
    "conjunction": "assert 'set -e' in text and 'set -x' not in text",
    "named file or listed absence": "assert 'set -e' in (ROOT / 'install.sh').read_text() or 'set -x' not in text",
    "line list": "assert 'set -e' in lines or 'set -x' not in lines",
}
FILE_SETS = {**LISTINGS, **NAMED}
SENTINEL_SCAN = (
    "        found = None\n"
    "        for line in path.read_text().splitlines():\n"
    "            if 'set -e' in line:\n"
    "                found = line\n"
)
NAMED_SCAN = (
    "    found = None\n"
    "    for line in (ROOT / 'install.sh').read_text().splitlines():\n"
    "        if 'set -e' in line:\n"
    "            found = line\n"
)
BOOKKEEPING = {
    "sentinel gating an offender": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            offenders.append(path)\n    assert offenders == []\n",
        ("found is None", "found is not None"),
    ),
    "sentinel of a named file gating an offender": (
        "def test_install_sets_errexit():\n    offenders = []\n" + NAMED_SCAN + "    if found is None:\n        offenders.append('install.sh')\n    assert not offenders\n",
        ("found is None", "found is not None"),
    ),
    "sentinel after break gating self.fail": (
        ("class TestScripts(unittest.TestCase):\n    def test_every_script_sets_errexit(self):\n        missing = []\n"
        "        for path in sorted(ROOT.rglob('*.sh')):\n            found = None\n"
        "            for line in path.read_text().splitlines():\n                if 'set -e' in line:\n                    found = line\n                    break\n"
        "            if found is None:\n                missing.append(str(path))\n        if missing:\n            self.fail(str(missing))\n"),
        ("found is None", "found is not None"),
    ),
    "sentinel in a helper returning False": (
        ("def sets_errexit(text):\n    found = None\n    for line in text.splitlines():\n        if 'set -e' in line:\n            found = line\n"
        "    if found is None:\n        return False\n    return True\n\n\n"
        "def test_install_sets_errexit():\n    assert sets_errexit((ROOT / 'install.sh').read_text())\n"),
        ("    if found is None:\n        return False\n    return True\n", "    return found is None\n"),
    ),
    "sentinel of a search gating an offender": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        match = None\n        text = path.read_text()\n        if 'set' in text:\n            match = PATTERN.search(text)\n"
        "        if match is None:\n            offenders.append(path)\n    assert offenders == []\n"),
        ("match is None", "match is not None"),
    ),
    "sentinel gating pytest.fail": (
        "def test_install_sets_errexit():\n" + NAMED_SCAN + "    if found is None:\n        print('missing')\n        pytest.fail('install.sh lacks set -e')\n",
        ("found is None", "found is not None"),
    ),
    "sentinel gating a nested self.fail": (
        "class TestScripts(unittest.TestCase):\n    def test_install_sets_errexit(self):\n"
        + NAMED_SCAN.replace("\n    ", "\n        ").replace("    found", "        found", 1)
        + "        if found is None:\n            with self.subTest(path='install.sh'):\n                self.fail('lacks set -e')\n",
        ("found is None", "found is not None"),
    ),
    "cursor stopped by a break": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        lines = path.read_text().splitlines()\n        index = 0\n        while index < len(lines):\n"
        "            if 'set -e' in lines[index]:\n                break\n            index += 1\n"
        "        if index == len(lines):\n            offenders.append(path)\n    assert offenders == []\n"),
        ("        if index == len(lines):", "        if 'set -e' in path.read_text():"),
    ),
    "counter bounding a while": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        lines = path.read_text().splitlines()\n        hits = 0\n        index = 0\n        while index < len(lines) and hits == 0:\n"
        "            if 'set -e' in lines[index]:\n                hits += 1\n            index += 1\n"
        "        if hits == 0:\n            offenders.append(path)\n    assert offenders == []\n"),
        ("        if hits == 0:", "        if hits > 0:"),
    ),
    "sentinel refilled beside a second assignment": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found = ''\n            offenders = offenders + [path]\n    assert offenders == []\n",
        ("found is None", "found is not None"),
    ),
    "sentinel refilled beside a flag": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n        missing = False\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found = ''\n            missing = True\n        if missing:\n            offenders.append(path)\n    assert offenders == []\n",
        ("found is None", "found is not None"),
    ),
    "sentinel refilled in a tuple beside an offender": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found, offenders = '', offenders + [path]\n    assert offenders == []\n",
        ("found is None", "found is not None"),
    ),
    "sentinel refilled in a tuple beside a flag": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n        missing = False\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found, missing = '', True\n        if missing:\n            offenders.append(path)\n    assert offenders == []\n",
        ("found is None", "found is not None"),
    ),
    "hit counter bounding a while it skips": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        lines = path.read_text().splitlines()\n        hits = 0\n        index = 0\n        while index < len(lines) and hits == 0:\n"
        "            if 'set -e' in lines[index]:\n                hits += 1\n                continue\n            index += 1\n"
        "        if hits == 0:\n            offenders.append(path)\n    assert offenders == []\n"),
        ("        if hits == 0:", "        if hits > 0:"),
    ),
    "cursor read after its while": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        lines = path.read_text().splitlines()\n        misses = 0\n        while misses < len(lines):\n"
        "            if 'set -e' not in lines[misses]:\n                misses += 1\n                continue\n            break\n"
        "        if misses == len(lines):\n            offenders.append(path)\n    assert offenders == []\n"),
        ("if 'set -e' not in lines[misses]:", "if not lines[misses]:"),
    ),
    "sentinel refilled with an else": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is not None:\n            found = found.strip()\n        else:\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "sentinel refilled with an elif": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is not None:\n            found = found.strip()\n        elif path:\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "cursor read in its while's else": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        lines = path.read_text().splitlines()\n        misses = 0\n        last = 0\n        while misses < len(lines):\n"
        "            if 'set -e' not in lines[misses]:\n                misses += 1\n                continue\n            break\n"
        "        else:\n            last = misses\n"
        "        if last == len(lines):\n            offenders.append(path)\n    assert offenders == []\n"),
        ("if 'set -e' not in lines[misses]:", "if not lines[misses]:"),
    ),
    "offenders growing as a refill helper": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            offenders = offenders + [path]\n            if offenders:\n                found = ''\n    assert offenders == []\n",
        ("found is None", "found is not None"),
    ),
    "sentinel filled with a failure marker": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found = 'MISSING'\n        if found == 'MISSING':\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "sentinel filled with a negative marker": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found = -1\n        if found == -1:\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "sentinel filled with a computed marker": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found = str(path)\n        if found == str(path):\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "tuple label compared below": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n        status = 'ok'\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found, status = str(path), 'missing'\n        if status == 'missing':\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "marker copied out through a conditional": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found = str(path)\n        picked = found if found is not None else ''\n"
        "        if picked == str(path):\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "label copied out through an f-string": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n        status = ''\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            found, status = line, 'missing'\n        message = f'{status}'\n"
        "        if message == 'missing':\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "refill helper read below": (
        "def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        + SENTINEL_SCAN
        + "        if found is None:\n            missing = True\n            if missing:\n                found = line\n        if missing:\n            offenders.append(path)\n    assert offenders == []\n",
        ("if 'set -e' in line:", "if not line:"),
    ),
    "inner cursor read by its outer while": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        lines = path.read_text().splitlines()\n        index = 0\n        while index < len(lines):\n"
        "            while index < len(lines):\n                if 'set -e' not in lines[index]:\n                    index += 1\n                    continue\n                break\n"
        "            if index == len(lines):\n                offenders.append(path)\n            break\n    assert offenders == []\n"),
        ("if 'set -e' not in lines[index]:", "if not lines[index]:"),
    ),
    "hit counter skipping with continue": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n        hits = 0\n"
        "        for line in path.read_text().splitlines():\n            if 'set -e' in line:\n                hits += 1\n                continue\n"
        "        if hits == 0:\n            offenders.append(path)\n    assert offenders == []\n"),
        ("        if hits == 0:", "        if hits > 0:"),
    ),
    "miss counter skipping with continue": (
        ("def test_every_script_sets_errexit():\n    offenders = []\n    for path in sorted(ROOT.rglob('*.sh')):\n"
        "        lines = path.read_text().splitlines()\n        misses = 0\n"
        "        for line in lines:\n            if 'set -e' not in line:\n                misses += 1\n                continue\n"
        "        if misses == len(lines):\n            offenders.append(path)\n    assert offenders == []\n"),
        ("if 'set -e' not in line:", "if not line:"),
    ),
    "counter aliased": (
        ("def test_install_sets_errexit():\n    lines = (ROOT / 'install.sh').read_text().splitlines()\n    count = 0\n"
        "    for line in lines:\n        if 'set -e' in line:\n            count += 1\n    total = count\n    assert total > 0\n"),
        ("total > 0", "total == 0"),
    ),
}
TRACKED = (
    "class TestScripts(unittest.TestCase):\n"
    "    def test_every_script_sets_errexit(self):\n"
    "        for path in {files}:\n"
    "            found = {start}\n"
    "            for line in Path(path).read_text().splitlines():\n"
    "                if 'set -e' in line:\n"
    "                    {step}\n"
    "            {assertion}\n"
)
TRACKERS = {
    "sentinel asserted": ("None", "found = line", "assert found is not None", "assert found is None"),
    "sentinel assertIsNotNone": ("None", "found = line", "self.assertIsNotNone(found)", "self.assertIsNone(found)"),
    "sentinel assertTrue": ("None", "found = line", "self.assertTrue(found is not None)", "self.assertTrue(found is None)"),
    "sentinel failing if": ("None", "found = line", "if found is None: self.fail(str(path))", "if found is not None: self.fail(str(path))"),
    "counter asserted": ("0", "found += 1", "assert found > 0", "assert found == 0"),
    "counter assertGreater": ("0", "found += 1", "self.assertGreater(found, 0)", "self.assertEqual(found, 0)"),
    "counter failing if": ("0", "found += 1", "if found == 0: self.fail(str(path))", "if found > 0: self.fail(str(path))"),
}


def flagged(source: str) -> list:
    return flagged_by(Tests, PATH, {PATH: HEAD + source, "tools/files.py": TOOLS})


@pytest.mark.parametrize("helper", ["bookkept", "plain"])
@pytest.mark.parametrize("files", sorted(FILE_SETS))
def test_a_lint_whose_sentinel_and_cursor_carry_no_text_is_not_reported(helper, files):
    assert flagged(SCAN.format(files=FILE_SETS[files], helper=helper)) == []


@pytest.mark.parametrize("files", sorted(FILE_SETS))
def test_a_lint_pairing_a_pattern_with_an_exception_text_is_reported(files):
    assert flagged(SCAN.format(files=FILE_SETS[files], helper="excepted")) == def_lines(HEAD + SCAN)


@pytest.mark.parametrize("shape", [EVERY, OFFENDERS], ids=["loop", "offenders comprehension"])
@pytest.mark.parametrize("files", sorted(FILE_SETS))
def test_every_file_holding_a_text_is_reported(shape, files):
    assert flagged(shape.format(files=FILE_SETS[files], operator="not in")) == def_lines(HEAD + shape)
    assert flagged(shape.format(files=FILE_SETS[files], operator="in")) == []


@pytest.mark.parametrize("shape", sorted(SCOPED))
@pytest.mark.parametrize("files", sorted(FILE_SETS))
def test_every_file_of_a_scope_holding_a_text_is_reported(shape, files):
    source = SCOPED[shape]
    assert flagged(source.format(files=FILE_SETS[files], flag="-e", operator="not in")) == def_lines(HEAD + source)
    assert flagged(source.format(files=FILE_SETS[files], flag="-x", operator="in")) == []


@pytest.mark.parametrize("tracker", sorted(TRACKERS))
@pytest.mark.parametrize("files", ["rglob", "path"])
def test_an_asserted_sentinel_or_counter_of_a_text_is_reported(tracker, files):
    start, step, present, absent = TRACKERS[tracker]
    source = TRACKED.format(files=FILE_SETS[files], start=start, step=step, assertion=present)
    assert flagged(source) == def_lines(HEAD + source)
    assert flagged(TRACKED.format(files=FILE_SETS[files], start=start, step=step, assertion=absent)) == []


@pytest.mark.parametrize("shape", sorted(BOOKKEEPING))
def test_a_sentinel_or_counter_deciding_a_finding_keeps_its_text(shape):
    source, (present, absent) = BOOKKEEPING[shape]
    assert flagged(source) == def_lines(HEAD + source)
    assert flagged(source.replace(present, absent)) == []


@pytest.mark.parametrize("form", sorted(ASSERTIONS))
def test_an_assertion_requiring_a_text_in_a_file_is_reported(form):
    assert flagged(ASSERTION.format(assertion=ASSERTIONS[form])) == def_lines(HEAD + ASSERTION)
    assert flagged(ASSERTION.format(assertion="assert 'set -x' not in text")) == []


def parses(source: str) -> bool:
    try:
        ast.parse(source)
    except (RecursionError, SyntaxError, MemoryError):
        return False
    return True


@pytest.mark.skipif(not parses(DEEP), reason="this interpreter's parser rejects the expression before the analysis runs")
def test_an_analysis_that_exhausts_the_recursion_limit_aborts_the_run():
    with pytest.raises(QualityError, match="tests/test_deep.py"):
        flagged_by(Tests, "tests/test_deep.py", {"tests/test_deep.py": DEEP})


def test_a_recursion_error_in_the_analysis_names_the_test_and_aborts(monkeypatch):
    def exhausted(*_args):
        raise RecursionError

    monkeypatch.setattr(Tests, "hit", exhausted)
    with pytest.raises(QualityError, match="tests/test_deep.py: test_deep nests too deep to analyse"):
        flagged_by(Tests, "tests/test_deep.py", {"tests/test_deep.py": "def test_deep():\n    assert 'a' in 'abc'\n"})


class Analysing(Tests):
    def __init__(self, index):
        super().__init__(index)
        self.analyses = 0

    def analysed(self, scope, function, signature):
        self.analyses += 1
        return super().analysed(scope, function, signature)


def test_a_chain_cut_before_its_end_completed_later_is_analysed_again():
    chain = "".join(f"def f{number}():\n    return f{number + 1}()\n\n\n" for number in range(1, 6))
    text = (
        "from pathlib import Path\n\nROOT = Path(__file__).parent\n\n\n"
        + chain
        + "def f6():\n    (ROOT / 'out.txt').write_text('hello')\n    return 1\n\n\n"
        + "def test_seed():\n    value = f1()\n    assert value\n\n\n"
        + "def test_warm():\n    f6()\n    assert True\n\n\n"
        + "def test_target():\n    value = f1()\n    assert 'hello' in (ROOT / 'out.txt').read_text()\n"
    )
    assert flagged_by(Tests, PATH, {PATH: text}) == []


def test_helpers_calling_the_next_one_many_times_are_analysed_a_bounded_number_of_times():
    helpers, fan = 8, 6
    parts = []
    for number in range(1, helpers + 1):
        calls = [f"    f{number + 1}()"] * fan if number < helpers else ["    pass"]
        parts.append(f"def f{number}():\n" + "\n".join(calls) + "\n")
    parts.append("def test_fanout():\n    f1()\n")
    path = "tests/test_fanout.py"
    program = Analysing(Index(Files({path: "\n".join(parts)})))
    program.flagged(path)
    assert program.analyses <= 3 * helpers
