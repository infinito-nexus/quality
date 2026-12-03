from tests.integration.support import report

PRESENCE = "test.text-presence"
PINNING = "test.value-pinning"
REFUSED = "clean.refused-waiver"
LINT = "tests/test_lint.py"
WAIVED = "tests/test_role.py"
COMPREHENSION = "tests/test_scripts.py"
FILES = {
    LINT: (
        "import re\nimport unittest\nfrom pathlib import Path\n\n"
        "ROOT = Path(__file__).resolve().parents[1]\nOPEN = re.compile(r\"python3? -c '\")\nHEREDOC = re.compile(r'python3? - <<')\n\n\n"
        "def findings_in(lines):\n"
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
        "            close = index + 1\n"
        "            if close < len(lines):\n"
        "                end, shape = close, 'heredoc'\n"
        "        if end is not None:\n"
        "            found.append(index + 1)\n"
        "        index += 1\n"
        "    return found\n\n\n"
        "class TestNoInlinePython(unittest.TestCase):\n"
        "    def test_no_inline_python_bodies(self):\n"
        "        offenders = []\n"
        "        for path in sorted(ROOT.rglob('*.sh')):\n"
        "            offenders += findings_in(path.read_text().splitlines())\n"
        "        if offenders:\n"
        "            self.fail(str(offenders))\n"
    ),
    WAIVED: (
        "from pathlib import Path\n\n\n"
        f"# nocheck: {PRESENCE} -- the release notes quote this line\n"
        "def test_the_role_names_become():\n"
        "    assert 'become' in Path('role.yml').read_text()\n"
    ),
    COMPREHENSION: (
        "import unittest\nfrom pathlib import Path\n\n"
        "ROOT = Path(__file__).resolve().parents[1]\n\n\n"
        "class TestScripts(unittest.TestCase):\n"
        "    def test_every_script_sets_errexit(self):\n"
        "        offenders = [str(path) for path in sorted(ROOT.rglob('*.sh')) if 'set -e' not in path.read_text()]\n"
        "        self.assertEqual(offenders, [])\n"
    ),
}


def def_line(path: str) -> int:
    return next(index for index, line in enumerate(FILES[path].splitlines(), start=1) if line.lstrip().startswith("def test_"))


def test_only_the_waived_test_its_refused_waiver_and_the_comprehension_are_reported(target):
    target.write("role.yml", "become: true\n")
    target.write("bin/start.sh", "#!/bin/sh\nset -e\npython3 -c 'print(1)'\n")
    for path, content in FILES.items():
        target.write(path, content)
    target.commit()
    result = target.check("--all", "--rule", PRESENCE, "--rule", PINNING, "--json")
    found = sorted((item["rule"], item["path"], item["line"]) for item in report(result)["findings"])
    expected = [(REFUSED, WAIVED, def_line(WAIVED) - 1), (PRESENCE, COMPREHENSION, def_line(COMPREHENSION)), (PRESENCE, WAIVED, def_line(WAIVED))]
    assert found == sorted(expected)
    assert report(result)["nocheck"] == []
