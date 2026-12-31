import pytest

from quality.adapters.textpresence import Tests
from quality.adapters.valuepinning import Pins
from tests.unit.support import def_lines, flagged_by

PATH = "tests/e2e/test_page.py"
KIT = (
    "import subprocess\n\n\n"
    "class Browser:\n"
    "    def drive(self, script):\n"
    "        return subprocess.run(['browser', script], capture_output=True, text=True).stdout\n\n"
    "    def kept(self, script):\n"
    "        return script\n"
)
READ = "import unittest\nfrom pathlib import Path\n\nimport kit\nfrom kit import Browser\n\nVIEW = (Path(__file__).parent / 'view.js').read_text()\n\n\n"
BODY = "class TestPage(unittest.TestCase):\n{given}    def test_page(self):\n        self.assertIn('Saved', {call})\n"
CALLS = {
    "a method borrowed through the module": ("    show = kit.Browser.{method}\n\n", "self.show(VIEW)"),
    "a method borrowed from the class": ("    show = Browser.{method}\n\n", "self.show(VIEW)"),
    "a call with the module in front": ("", "kit.Browser.{method}(self, VIEW)"),
    "a call with the class in front": ("", "Browser.{method}(self, VIEW)"),
}
PINNED = "import json\nfrom pathlib import Path\n\n\ndef test_state():\n    assert json.loads(Path('{path}').read_text()) == 7\n"


def page(name: str, method: str, folder: str) -> tuple:
    """
    Args:
        name: A key of CALLS.
        method: The method of the kit the test calls.
        folder: Folder the kit lies in.

    Returns:
        The lines reported in the test, and those of its test functions.
    """
    given, call = (part.format(method=method) for part in CALLS[name])
    source = READ + BODY.format(given=given, call=call)
    return flagged_by(Tests, PATH, {PATH: source, f"{folder}/kit.py": KIT}), def_lines(source)


@pytest.mark.parametrize("folder", ["tests/e2e", "tests"])
@pytest.mark.parametrize("name", sorted(CALLS))
def test_what_a_started_program_shows_is_no_text_of_the_repository(name, folder):
    assert page(name, "drive", folder)[0] == []


@pytest.mark.parametrize("name", sorted(CALLS))
def test_a_method_that_only_gives_the_text_back_is_still_reported(name):
    reported, expected = page(name, "kept", "tests/e2e")
    assert reported == expected


@pytest.mark.parametrize("path", ["/proc/self/limits", "/sys/kernel/version", "/dev/stdin"])
def test_a_file_of_the_kernel_is_no_file_of_the_repository(path):
    assert flagged_by(Pins, PATH, {PATH: PINNED.format(path=path)}) == []


@pytest.mark.parametrize("path", ["state.json", "proc/state.json", "/process/state.json"])
def test_a_file_with_a_similar_name_is_still_pinned(path):
    source = PINNED.format(path=path)
    assert flagged_by(Pins, PATH, {PATH: source}) == def_lines(source)
