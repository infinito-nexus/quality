import pytest

from quality.adapters.textpresence import Tests
from quality.adapters.valuepinning import Pins
from tests.unit.support import def_lines, flagged_by

PATH = "tests/test_one.py"
HELD = (
    "import json\nfrom pathlib import Path\n\nfrom app import tool\n\nROOT = Path(__file__).resolve().parents[1]\n"
    "TEXT = (ROOT / 'install.sh').read_text()\nCAPS = json.loads((ROOT / 'caps.json').read_text())\nOUTPUT = tool.run()\n"
)
PASSED_ON = "from tests.held import CAPS as LIMITS\nfrom tests.held import OUTPUT as SAID\nfrom tests.held import TEXT as SCRIPT\n"
RENAMED_AGAIN = "from tests.passed_on import LIMITS as CAPS\nfrom tests.passed_on import SAID as TEXT\nfrom tests.passed_on import SCRIPT as OUTPUT\n"
CIRCLE = "from tests.back import TEXT as CAPS\n"
BACK = "from tests.circle import CAPS as TEXT\n"
FILES = {
    "tests/held.py": HELD,
    "tests/passed_on.py": PASSED_ON,
    "tests/again.py": RENAMED_AGAIN,
    "tests/circle.py": CIRCLE,
    "tests/back.py": BACK,
}
PRESENCE = "\n\ndef test_one():\n    assert 'set -e' in {name}\n"
PINNING = "\n\ndef test_one():\n    assert {name}['web-app-a'] == 3\n"
READ_TEXT = {
    "under its own name": ("from tests.held import TEXT\n", "TEXT"),
    "under another name": ("from tests.held import TEXT as T\n", "T"),
    "under the name of another constant": ("from tests.held import TEXT as OUTPUT\n", "OUTPUT"),
    "over several modules": ("from tests.again import OUTPUT as T\n", "T"),
    "as a member of a module that renames it": ("from tests import again\n", "again.OUTPUT"),
}
READ_DATA = {
    "under its own name": ("from tests.held import CAPS\n", "CAPS"),
    "under another name": ("from tests.held import CAPS as C\n", "C"),
    "under the name of another constant": ("from tests.held import CAPS as OUTPUT\n", "OUTPUT"),
    "over several modules": ("from tests.passed_on import LIMITS as C\n", "C"),
    "as a member of a module that renames it": ("from tests import passed_on\n", "passed_on.LIMITS"),
}
NO_FILE = {
    "output under another name": ("from tests.held import OUTPUT as T\n", "T"),
    "output under the name of a read text": ("from tests.held import OUTPUT as TEXT\n", "TEXT"),
    "output under the name of read data": ("from tests.held import OUTPUT as CAPS\n", "CAPS"),
    "output over several modules": ("from tests.again import TEXT\n", "TEXT"),
    "a name two modules take from each other": ("from tests.circle import CAPS as T\n", "T"),
}


def judged(kind, form: str, case: tuple) -> tuple:
    head, name = case
    source = head + form.format(name=name)
    return flagged_by(kind, PATH, {**FILES, PATH: source}), def_lines(source)


@pytest.mark.parametrize("case", sorted(READ_TEXT))
def test_a_text_read_in_another_module_is_followed_under_each_name(case):
    found, wanted = judged(Tests, PRESENCE, READ_TEXT[case])
    assert found == wanted


@pytest.mark.parametrize("case", sorted(READ_DATA))
def test_data_read_in_another_module_is_followed_under_each_name(case):
    found, wanted = judged(Pins, PINNING, READ_DATA[case])
    assert found == wanted


@pytest.mark.parametrize(("kind", "form"), [(Tests, PRESENCE), (Pins, PINNING)], ids=["presence", "pinning"])
@pytest.mark.parametrize("case", sorted(NO_FILE))
def test_a_constant_that_holds_no_file_is_left_alone_under_each_name(kind, form, case):
    assert judged(kind, form, NO_FILE[case])[0] == []
