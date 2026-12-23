import time

import pytest

from quality.adapters import pymodules, valuepinning
from quality.adapters.valuepinning import Pins
from tests.unit.support import def_lines, flagged_by

PATH = "tests/test_config.py"
BOUND_SECONDS = 10
HEAD = (
    "import json\nimport subprocess\nimport sys\nimport tempfile\nimport unittest\nfrom pathlib import Path\n\n"
    "from app import tool\nfrom app.caps import row_cap\nfrom app.expected import CAPS as EXPECTED\n"
    "from app.plan import Planner, build_payload, command, first_cap, jsonLoader, JSONLoader, main, output, parse_caps, read_caps\n\n"
    "ROOT = Path(__file__).resolve().parents[1]\nROLES = ['web-app-a']\n\n\n"
)
PLAN = (
    "import json\nfrom pathlib import Path\n\n\n"
    "def read_caps(root):\n    return json.loads((root / 'caps.json').read_text())\n\n\n"
    "def first_cap(caps, role):\n    return caps[role][0]\n\n\n"
    "def command(rules):\n    return ['scan', '--config', str(rules / 'scan.yml')]\n\n\n"
    "def output(name):\n    return '/var/cache/' + name\n\n\n"
    "def parse_caps(text):\n    return json.loads(text)\n\n\n"
    "def jsonLoader(text):\n    return json.loads(text)\n\n\n"
    "def JSONLoader(text):\n    return json.loads(text)\n\n\n"
    "def build_payload(caps):\n    return {'a': caps['a']}\n\n\n"
    "def main(argv):\n    return 1 if read_caps(Path(argv[1])) else 0\n\n\n"
    "class Planner:\n    def __init__(self, caps):\n        self.caps = caps\n\n"
    "    def first(self, role):\n        return self.caps[role][0]\n"
)
CASES = {
    "a scalar literal against data read from the repository": (
        (
            "def test_the_role_caps_three():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    assert caps['web-app-a'] == 3\n"
        ),
        (
            "def test_the_role_caps_three(tmp_path):\n"
            "    (tmp_path / 'caps.json').write_text('{\"web-app-a\": 3}')\n"
            "    caps = json.loads((tmp_path / 'caps.json').read_text())\n"
            "    assert caps['web-app-a'] == 3\n"
        ),
    ),
    "a module constant against the sorted keys read from the repository": (
        (
            "def test_only_one_role_declares_caps():\n"
            "    assert sorted(json.loads((ROOT / 'caps.json').read_text())) == ROLES\n"
        ),
        (
            "def test_only_one_role_declares_caps(tmp_path):\n"
            "    (tmp_path / 'caps.json').write_text('{\"web-app-a\": 3}')\n"
            "    assert sorted(json.loads((tmp_path / 'caps.json').read_text())) == ROLES\n"
        ),
    ),
    "a list of constants against the listed role folders": (
        (
            "class TestRoles(unittest.TestCase):\n"
            "    def test_only_one_role_exists(self):\n"
            "        names = sorted(path.name for path in (ROOT / 'roles').iterdir())\n"
            "        self.assertEqual(names, ['web-app-a'])\n"
        ),
        (
            "class TestRoles(unittest.TestCase):\n"
            "    def test_only_one_role_exists(self):\n"
            "        with tempfile.TemporaryDirectory() as tmp:\n"
            "            (Path(tmp) / 'web-app-a').mkdir()\n"
            "            names = sorted(path.name for path in Path(tmp).iterdir())\n"
            "            self.assertEqual(names, ['web-app-a'])\n"
        ),
    ),
    "a file the test wrote is no configuration of the repository": (
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'build' / 'caps.json'\n"
            "    assert json.loads(path.read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'build' / 'caps.json'\n"
            "    path.write_text('{\"a\": 3}')\n"
            "    assert json.loads(path.read_text())['a'] == 3\n"
        ),
    ),
    "the file a test opened for writing against the one it opened to read": (
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'build' / 'caps.json'\n"
            "    with open(path) as handle:\n"
            "        caps = json.load(handle)\n"
            "    assert caps['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'build' / 'caps.json'\n"
            "    with open(path, 'w') as handle:\n"
            "        json.dump({'a': 3}, handle)\n"
            "    with open(path) as handle:\n"
            "        caps = json.load(handle)\n"
            "    assert caps['a'] == 3\n"
        ),
    ),
    "a file a test only appends to against one it writes anew": (
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'caps.json'\n"
            "    with open(path, 'a') as handle:\n"
            "        handle.write('')\n"
            "    assert json.loads(path.read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'caps.json'\n"
            "    with open(path, 'x') as handle:\n"
            "        handle.write('{\"a\": 3}')\n"
            "    assert json.loads(path.read_text())['a'] == 3\n"
        ),
    ),
    "a file a path opens to change against one it empties first": (
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'caps.json'\n"
            "    with path.open('r+') as handle:\n"
            "        handle.write('{')\n"
            "    assert json.loads(path.read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'caps.json'\n"
            "    with path.open('w+') as handle:\n"
            "        handle.write('{\"a\": 3}')\n"
            "    assert json.loads(path.read_text())['a'] == 3\n"
        ),
    ),
    "the file a path opened for writing against one written too late": (
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'build' / 'caps.json'\n"
            "    caps = json.loads(path.read_text())\n"
            "    with path.open('w') as handle:\n"
            "        json.dump({'a': 3}, handle)\n"
            "    assert caps['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    path = ROOT / 'build' / 'caps.json'\n"
            "    with path.open('w') as handle:\n"
            "        json.dump({'a': 3}, handle)\n"
            "    assert json.loads(path.read_text())['a'] == 3\n"
        ),
    ),
    "a written path expression against another path": (
        (
            "def test_the_caps_read_back():\n"
            "    (ROOT / 'build.json').write_text('{\"a\": 3}')\n"
            "    assert json.loads((ROOT / 'caps.json').read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    (ROOT / 'build.json').write_text('{\"a\": 3}')\n"
            "    assert json.loads((ROOT / 'build.json').read_text())['a'] == 3\n"
        ),
    ),
    "a written path whose folder was bound again against the same folder": (
        (
            "def test_the_caps_read_back():\n"
            "    root = ROOT / 'build'\n"
            "    (root / 'caps.json').write_text('{\"a\": 3}')\n"
            "    root = ROOT / 'config'\n"
            "    assert json.loads((root / 'caps.json').read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    root = ROOT / 'build'\n"
            "    (root / 'caps.json').write_text('{\"a\": 3}')\n"
            "    other = ROOT / 'config'\n"
            "    assert json.loads((root / 'caps.json').read_text())['a'] == 3\n"
        ),
    ),
    "a written path whose attribute was bound again against the same attribute": (
        (
            "class TestCaps(unittest.TestCase):\n"
            "    def test_the_caps_read_back(self):\n"
            "        self.root = ROOT / 'build'\n"
            "        (self.root / 'caps.json').write_text('{\"a\": 3}')\n"
            "        self.root = ROOT / 'config'\n"
            "        self.assertEqual(json.loads((self.root / 'caps.json').read_text())['a'], 3)\n"
        ),
        (
            "class TestCaps(unittest.TestCase):\n"
            "    def test_the_caps_read_back(self):\n"
            "        self.root = ROOT / 'build'\n"
            "        (self.root / 'caps.json').write_text('{\"a\": 3}')\n"
            "        self.other = ROOT / 'config'\n"
            "        self.assertEqual(json.loads((self.root / 'caps.json').read_text())['a'], 3)\n"
        ),
    ),
    "a written path relative to the working directory against another one": (
        (
            "def test_the_caps_read_back():\n"
            "    Path('docs/build.json').write_text('{\"a\": 3}')\n"
            "    assert json.loads(Path('docs/caps.json').read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    Path('docs/caps.json').write_text('{\"a\": 3}')\n"
            "    assert json.loads(Path('docs/caps.json').read_text())['a'] == 3\n"
        ),
    ),
    "a file read back while it is open for writing against another file": (
        (
            "def test_the_caps_read_back():\n"
            "    with open(ROOT / 'build.json', 'w') as handle:\n"
            "        json.dump({'a': 3}, handle)\n"
            "        handle.flush()\n"
            "        assert json.loads((ROOT / 'caps.json').read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_read_back():\n"
            "    with open(ROOT / 'caps.json', 'w') as handle:\n"
            "        json.dump({'a': 3}, handle)\n"
            "        handle.flush()\n"
            "        assert json.loads((ROOT / 'caps.json').read_text())['a'] == 3\n"
        ),
    ),
    "a write a cleanup makes later against one made before the read": (
        (
            "class TestCaps(unittest.TestCase):\n"
            "    def test_the_caps_read_back(self):\n"
            "        path = ROOT / 'caps.json'\n"
            "        self.addCleanup(lambda: path.write_text('{}'))\n"
            "        self.assertEqual(json.loads(path.read_text())['a'], 3)\n"
        ),
        (
            "class TestCaps(unittest.TestCase):\n"
            "    def test_the_caps_read_back(self):\n"
            "        path = ROOT / 'caps.json'\n"
            "        self.addCleanup(path.write_text('{\"a\": 3}'))\n"
            "        self.assertEqual(json.loads(path.read_text())['a'], 3)\n"
        ),
    ),
    "a file name with the letter of a write mode against that mode": (
        (
            "def test_the_caps_of_the_store():\n"
            "    store = ROOT / 'data'\n"
            "    store.open('caps.json')\n"
            "    assert json.loads(store.read_text())['a'] == 3\n"
        ),
        (
            "def test_the_caps_of_the_store():\n"
            "    store = ROOT / 'data'\n"
            "    store.open('wb')\n"
            "    assert json.loads(store.read_text())['a'] == 3\n"
        ),
    ),
    "a literal on the left against a computed value": (
        "def test_the_role_caps_three():\n    assert 3 == json.loads((ROOT / 'caps.json').read_text())['a']\n",
        "def test_the_role_caps_three():\n    assert limit(3) == json.loads((ROOT / 'caps.json').read_text())['a']\n",
    ),
    "two computed values state an invariant": (
        (
            "def test_every_variant_has_a_cap():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    assert len(caps) == 2\n"
        ),
        (
            "def test_every_variant_has_a_cap():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    variants = json.loads((ROOT / 'variants.json').read_text())\n"
            "    assert len(caps) == len(variants)\n"
        ),
    ),
    "an empty literal states an invariant": (
        (
            "def test_no_role_lacks_a_cap():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    assert [name for name, cap in caps.items() if not cap] == ['web-app-a']\n"
        ),
        (
            "def test_no_role_lacks_a_cap():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    assert [name for name, cap in caps.items() if not cap] == []\n"
        ),
    ),
    "code under test called with literal inputs reads no repository path": (
        "def test_the_first_row_takes_its_cap():\n    assert row_cap('web-app-wordpress', ROOT / 'roles', 0) == 3\n",
        "def test_the_first_row_takes_its_cap():\n    assert row_cap('web-app-wordpress', [3, 1], 0) == 3\n",
    ),
    "code under test called on a temporary directory reads no repository path": (
        "def test_the_first_row_takes_its_cap():\n    assert row_cap('web-app-a', ROOT / 'roles', 0) == 3\n",
        "def test_the_first_row_takes_its_cap(tmp_path):\n    assert row_cap('web-app-a', tmp_path / 'roles', 0) == 3\n",
    ),
    "a program run by its repository path reads no configuration": (
        "def test_the_tool_exits_three():\n    assert len(json.loads((ROOT / 'tool.json').read_text())) == 3\n",
        (
            "def test_the_tool_exits_three():\n"
            "    result = subprocess.run([sys.executable, str(ROOT / 'tool.py')], cwd=ROOT, check=False)\n"
            "    assert result.returncode == 3\n"
        ),
    ),
    "a number that main returns is the exit status of the program": (
        (
            "def test_the_check_names_the_role():\n    assert main(['--root', str(ROOT)]) == ['web-app-a']\n\n\n"
            "def test_the_check_caps_the_role():\n    assert main(['--root', str(ROOT)])['web-app-a'] == 3\n\n\n"
            "def test_the_tool_names_the_role():\n    assert tool.main(['--root', str(ROOT)]) == ROLES\n\n\n"
            "def test_the_tool_finds_three():\n    assert len(tool.main(['--root', str(ROOT)])) == 3\n\n\n"
            "def test_the_tool_counts_three():\n    assert tool.main(['--root', str(ROOT)]).count == 3\n"
        ),
        (
            "def run(root):\n    return main(['--root', str(root)])\n\n\n"
            "def test_the_check_exits_with_findings():\n    assert main(['--root', str(ROOT)]) == 1\n\n\n"
            "def test_the_helper_exits_with_findings():\n    assert run(ROOT) == 1\n\n\n"
            "def test_the_tool_exits_with_findings():\n    status = tool.main(['--root', str(ROOT)])\n    assert status == 1\n"
        ),
    ),
    "data a test hands to code under test proves that code": (
        "def test_the_first_cap_is_three():\n    assert json.loads((ROOT / 'caps.json').read_text())['web-app-a'][0] == 3\n",
        (
            "def test_the_first_cap_is_three():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    assert first_cap(caps, 'web-app-a') == 3\n"
            "    assert row_cap('web-app-a', caps, 0) == 3\n"
        ),
    ),
    "an object of code under test built from repository data is code under test": (
        "def test_the_first_cap_is_three():\n    assert read_caps(ROOT)['web-app-a'][0] == 3\n",
        "def test_the_first_cap_is_three():\n    assert Planner(read_caps(ROOT)).first('web-app-a') == 3\n",
    ),
    "a loader word inside a name makes no parser": (
        "def test_the_role_caps_three():\n    assert jsonLoader((ROOT / 'caps.json').read_text())['a'] == 3\n",
        "def test_the_role_caps_three():\n    assert build_payload(json.loads((ROOT / 'caps.json').read_text()))['a'] == 3\n",
    ),
    "a local literal changed in place holds computed data": (
        (
            "def test_the_role_caps_three():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    expected = [3]\n"
            "    assert caps['a'] == expected\n"
        ),
        (
            "def test_the_role_caps_three():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    expected = [3]\n"
            "    expected.append(caps['other'])\n"
            "    assert caps['a'] == expected\n"
        ),
    ),
    "a class constant read through self": (
        (
            "class TestCaps(unittest.TestCase):\n"
            "    EXPECTED = 3\n\n"
            "    def test_the_role_caps_three(self):\n"
            "        self.assertEqual(json.loads((ROOT / 'caps.json').read_text())['a'], self.EXPECTED)\n"
        ),
        (
            "class TestCaps(unittest.TestCase):\n"
            "    EXPECTED = 3\n\n"
            "    def test_the_role_caps_three(self):\n"
            "        with tempfile.TemporaryDirectory() as tmp:\n"
            "            (Path(tmp) / 'caps.json').write_text('{\"a\": 3}')\n"
            "            self.assertEqual(json.loads((Path(tmp) / 'caps.json').read_text())['a'], self.EXPECTED)\n"
        ),
    ),
    "an acronym before a loader word still makes a parser": (
        "def test_the_role_caps_three():\n    assert JSONLoader((ROOT / 'caps.json').read_text())['a'] == 3\n",
        "def test_the_role_caps_three():\n    assert build_payload(json.loads((ROOT / 'caps.json').read_text()))['a'] == 3\n",
    ),
    "a class constant the instance rebinds holds computed data": (
        (
            "class TestCaps(unittest.TestCase):\n"
            "    EXPECTED = 3\n\n"
            "    def test_the_role_caps_three(self):\n"
            "        caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "        self.OTHER = caps['b']\n"
            "        self.assertEqual(caps['a'], self.EXPECTED)\n"
        ),
        (
            "class TestCaps(unittest.TestCase):\n"
            "    EXPECTED = 3\n\n"
            "    def test_the_role_caps_three(self):\n"
            "        caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "        self.EXPECTED = caps['b']\n"
            "        self.assertEqual(caps['a'], self.EXPECTED)\n"
        ),
    ),
    "a constant imported under another name": (
        "def test_the_role_caps():\n    assert json.loads((ROOT / 'caps.json').read_text())['a'] == EXPECTED\n",
        (
            "def test_the_role_caps(tmp_path):\n"
            "    (tmp_path / 'caps.json').write_text('{\"a\": [3, 1]}')\n"
            "    assert json.loads((tmp_path / 'caps.json').read_text())['a'] == EXPECTED\n"
        ),
    ),
    "a parser of the code under test keeps the data it parses": (
        "def test_the_role_caps_three():\n    assert parse_caps((ROOT / 'caps.json').read_text())['a'] == 3\n",
        (
            "def test_the_role_caps_three(tmp_path):\n"
            "    (tmp_path / 'caps.json').write_text('{\"a\": 3}')\n"
            "    assert parse_caps((tmp_path / 'caps.json').read_text())['a'] == 3\n"
        ),
    ),
    "a repository path code under test only passes on is no read": (
        "def test_the_role_caps_three():\n    assert read_caps(ROOT)['web-app-a'] == [3, 1]\n",
        "def test_the_scan_names_its_config():\n    assert command(ROOT)[:2] == ['scan', '--config']\n",
    ),
    "repository data in a filter alone leaves the kept values synthetic": (
        (
            "def test_only_one_role_caps_three():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    assert [name for name in caps if caps[name] == 3] == ['web-app-a']\n"
        ),
        (
            "def test_only_one_role_caps_three():\n"
            "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
            "    assert [name for name in ('web-app-a', 'web-app-b') if name in caps] == ['web-app-a']\n"
        ),
    ),
    "a path code under test returned is no repository path": (
        "def test_the_output_holds_the_report():\n    assert Path('build/out.txt').read_text() == 'report'\n",
        "def test_the_output_holds_the_report():\n    assert Path(output('out.txt')).read_text() == 'report'\n",
    ),
    "a literal every entry read from the repository holds states a rule": (
        (
            "def test_every_input_is_locked_by_sha256():\n"
            "    nodes = json.loads((ROOT / 'flake.lock').read_text())['nodes']\n"
            "    assert nodes['nixpkgs']['algorithm'] == 'sha256'\n"
        ),
        (
            "def test_every_input_is_locked_by_sha256():\n"
            "    nodes = json.loads((ROOT / 'flake.lock').read_text())['nodes']\n"
            "    for name in nodes:\n"
            "        assert nodes[name]['algorithm'] == 'sha256'\n"
        ),
    ),
    "a fixture beside the test is no configuration of the repository": (
        (
            "def test_the_recorded_cap_is_three():\n"
            "    assert json.loads((Path(__file__).parent.parent / 'caps.json').read_text())['a'] == 3\n"
        ),
        (
            "def test_the_recorded_cap_is_three():\n"
            "    assert json.loads((Path(__file__).parent / 'recorded.json').read_text())['a'] == 3\n"
        ),
    ),
}


def flagged(source: str) -> list:
    return flagged_by(Pins, PATH, {PATH: HEAD + source, "app/plan.py": PLAN, "app/expected.py": "CAPS = [3, 1]\n"})


@pytest.mark.parametrize("case", sorted(CASES))
def test_only_the_pinning_side_of_a_case_is_reported(case):
    pinning, control = CASES[case]
    assert flagged(pinning) == def_lines(HEAD + pinning)
    assert flagged(control) == []


def test_a_pinned_collection_of_module_constants_resolves_each_name_in_constant_work(monkeypatch):
    names = 200
    constants = "".join(f"C{number}= 'v{number}'\n" for number in range(names))
    pinned = ", ".join(f"C{number}" for number in range(names))
    source = "import json\nfrom pathlib import Path\n\n" + constants
    source += f"\n\ndef test_pin():\n    data = json.loads(Path('data.json').read_text())\n    assert data == [{pinned}]\n"
    steps = []
    real = pymodules.assigned_names

    def counted(node):
        steps.append(node)
        return real(node)

    monkeypatch.setattr(pymodules, "assigned_names", counted)
    monkeypatch.setattr(valuepinning, "assigned_names", counted)
    path = "tests/test_many.py"
    assert flagged_by(Pins, path, {path: source})
    assert len(steps) <= 8 * names


def test_a_chain_of_writes_is_judged_in_time_linear_in_its_length():
    chain = ".post('/x').write_text('y')" * 60
    source = f"def test_the_reply():\n    path = Path('caps.json')\n    reply = path{chain}\n    assert reply == 3\n"
    started = time.perf_counter()
    flagged(source)
    assert time.perf_counter() - started < BOUND_SECONDS
