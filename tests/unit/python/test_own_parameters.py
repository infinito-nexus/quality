import pytest

from quality.adapters.presenceline import Presence
from quality.adapters.textpresence import Tests
from quality.adapters.valuepinning import Pins
from tests.unit.support import def_lines, flagged_by

PATH = "tests/test_page.py"
HEAD = (
    "import json\nfrom pathlib import Path\n\nimport pytest\n\nfrom app import tool\n\nROOT = Path(__file__).resolve().parents[1]\n"
    "page = (ROOT / 'page.html').read_text()\ncaps = json.loads((ROOT / 'caps.json').read_text())\n\n\n"
)
CHECKS = {
    Tests: "    assert 'main' in page\n",
    Pins: "    assert caps['web-app-a'] == 3\n",
}
KINDS = pytest.mark.parametrize("kind", CHECKS, ids=["presence", "pinning"])
OWN = {
    "of a plugin": "def test_page(page, caps):\n",
    "by keyword only": "def test_page(*, page, caps):\n",
    "of a class": "class TestPage:\n    def test_page(self, page, caps):\n    ",
    "of a fixture that runs code": "@pytest.fixture\ndef page():\n    return tool.render()\n\n\n@pytest.fixture\ndef caps():\n    return tool.caps()\n\n\ndef test_page(page, caps):\n",
    "of a class with a fixture that makes the file": (
        "class TestPage:\n    @pytest.fixture\n    def page(self):\n        subprocess.run(['make', 'site'], check=True)\n        return (ROOT / 'page.html').read_text()\n\n"
        "    @pytest.fixture\n    def caps(self):\n        subprocess.run(['make', 'caps'], check=True)\n        return json.loads((ROOT / 'caps.json').read_text())\n\n    def test_page(self, page, caps):\n    "
    ),
    "of a fixture that makes the file": (
        "@pytest.fixture\ndef page():\n    subprocess.run(['make', 'site'], check=True)\n    return (ROOT / 'page.html').read_text()\n\n\n"
        "@pytest.fixture\ndef caps():\n    subprocess.run(['make', 'caps'], check=True)\n    return json.loads((ROOT / 'caps.json').read_text())\n\n\ndef test_page(page, caps):\n"
    ),
    "of a class with a fixture that runs code": "class TestPage:\n    @pytest.fixture\n    def page(self):\n        return tool.render()\n\n    @pytest.fixture\n    def caps(self):\n        return tool.caps()\n\n    def test_page(self, page, caps):\n    ",
    "of an imported fixture that runs code": "from tests.running import caps, page\n\n\ndef test_page(page, caps):\n",
    "of a module mark that runs code": "pytestmark = pytest.mark.parametrize('page, caps', tool.cases())\n\n\ndef test_page(page, caps):\n",
    "with a default that runs code": "def test_page(page=tool.render(), caps=tool.caps()):\n",
    "of a parametrized class": "@pytest.mark.parametrize('page, caps', tool.cases())\nclass TestPage:\n    def test_page(self, page, caps):\n    ",
}
FILES = {
    "tests/shared.py": "import json\nfrom pathlib import Path\n\nimport pytest\n\nROOT = Path(__file__).resolve().parents[1]\n\n\n@pytest.fixture\ndef page():\n    return (ROOT / 'page.html').read_text()\n\n\n@pytest.fixture\ndef caps():\n    return json.loads((ROOT / 'caps.json').read_text())\n",
    "tests/running.py": "import pytest\n\nfrom app import tool\n\n\n@pytest.fixture\ndef page():\n    return tool.render()\n\n\n@pytest.fixture\ndef caps():\n    return tool.caps()\n",
}
OUTER = {
    "no parameter": "def test_page():\n",
    "another parameter": "def test_page(browser):\n",
    "a fixture that reads the file": (
        "@pytest.fixture\ndef page():\n    return (ROOT / 'page.html').read_text()\n\n\n"
        "@pytest.fixture\ndef caps():\n    return json.loads((ROOT / 'caps.json').read_text())\n\n\ndef test_page(page, caps):\n"
    ),
    "a value of the file by parametrize": "@pytest.mark.parametrize('page', [page])\n@pytest.mark.parametrize('caps', [caps])\ndef test_page(page, caps):\n",
    "a default": "def test_page(page=page, caps=caps):\n",
    "a default by keyword only": "def test_page(*, page=page, caps=caps):\n",
    "a value of the file for a class": "@pytest.mark.parametrize('page', [page])\n@pytest.mark.parametrize('caps', [caps])\nclass TestPage:\n    def test_page(self, page, caps):\n    ",
    "a value of the file by a mark of a class": "class TestPage:\n    pytestmark = [pytest.mark.parametrize('page', [page]), pytest.mark.parametrize('caps', [caps])]\n\n    def test_page(self, page, caps):\n    ",
    "a value of the file by a mark of the module": "pytestmark = (pytest.mark.parametrize('page', [page]), pytest.mark.parametrize('caps', [caps]))\n\n\ndef test_page(page, caps):\n",
    "a fixture under another name": "@pytest.fixture(name='page')\ndef held_page():\n    return page\n\n\n@pytest.fixture(name='caps')\ndef held_caps():\n    return caps\n\n\ndef test_page(page, caps):\n",
    "a fixture without another name": "@pytest.fixture(name=None)\ndef page():\n    return (ROOT / 'page.html').read_text()\n\n\n@pytest.fixture(name=None)\ndef caps():\n    return json.loads((ROOT / 'caps.json').read_text())\n\n\ndef test_page(page, caps):\n",
    "a fixture of a class above": (
        "class Held:\n    @pytest.fixture\n    def page(self):\n        return (ROOT / 'page.html').read_text()\n\n    @pytest.fixture\n    def caps(self):\n        return json.loads((ROOT / 'caps.json').read_text())\n\n\n"
        "class TestPage(Held):\n    def test_page(self, page, caps):\n    "
    ),
    "a fixture of the class": "class TestPage:\n    @pytest.fixture\n    def page(self):\n        return (ROOT / 'page.html').read_text()\n\n    @pytest.fixture\n    def caps(self):\n        return json.loads((ROOT / 'caps.json').read_text())\n\n    def test_page(self, page, caps):\n    ",
    "an imported fixture": "from tests.shared import caps, page\n\n\ndef test_page(page, caps):\n",
}


BUILDS = "    subprocess.run(['make', 'image', tmp_path], check=True)\n"
MADE = {
    "a folder it filled": ("def made(tmp_path):\n" + BUILDS + "    yield tmp_path\n", "(made / 'caps.json').read_text()"),
    "a file it wrote": ("def made(tmp_path):\n" + BUILDS + "    return tmp_path / 'caps.json'\n", "made.read_text()"),
    "the text of a file it wrote": ("def made(tmp_path):\n" + BUILDS + "    return (tmp_path / 'caps.json').read_text()\n", "made"),
    "the output of a command": ("def made():\n    return subprocess.run(['make', 'caps'], capture_output=True, text=True).stdout\n", "made"),
    "what the code opened": ("def made(tmp_path):\n" + BUILDS + "    with tool.opened(tmp_path) as disk:\n        yield disk\n", "(made.root / 'caps.json').read_text()"),
}


def judged(kind, form: str) -> tuple:
    source = HEAD + form + CHECKS[kind]
    return flagged_by(kind, PATH, {PATH: source, **FILES}), def_lines(source)


@KINDS
@pytest.mark.parametrize("form", sorted(OWN))
def test_a_parameter_named_like_an_outer_constant_is_not_that_constant(kind, form):
    assert judged(kind, OWN[form])[0] == []


@KINDS
@pytest.mark.parametrize("form", sorted(OUTER))
def test_the_outer_constant_or_a_file_a_parameter_brings_is_followed(kind, form):
    found, wanted = judged(kind, OUTER[form])
    assert found == wanted


def test_an_assertion_on_a_parameter_beside_another_check_is_left_alone():
    source = HEAD + "def test_page(page):\n    assert 'main' in page\n    assert tool.run() == 0\n"
    assert flagged_by(Presence, PATH, {PATH: source}) == []
    own = source.replace("(page)", "()")
    assert flagged_by(Presence, PATH, {PATH: own}) == [HEAD.count("\n") + 2]


@pytest.mark.parametrize("kind", [Tests, Pins, Presence], ids=["presence", "pinning", "line"])
@pytest.mark.parametrize("form", sorted(MADE))
def test_what_a_fixture_made_may_be_compared_with_a_file_of_the_repository(kind, form):
    fixture, value = MADE[form]
    source = HEAD + "@pytest.fixture\n" + fixture + f"\n\ndef test_made(made):\n    assert {value} == (ROOT / 'caps.json').read_text()\n"
    assert flagged_by(kind, PATH, {PATH: source, "caps.json": "{}\n"}) == []
