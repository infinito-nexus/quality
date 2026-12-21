import pytest

from tests.unit.support import def_lines
from tests.unit.test_text_presence import HEAD, flagged

NAMED_FILE_CHECKS = {
    "assert": "def test_install_sets_errexit():\n    assert 'set -e' {operator} (ROOT / 'install.sh').read_text()\n",
    "assertTrue": (
        "class TestInstall(unittest.TestCase):\n    def test_install_sets_errexit(self):\n"
        "        self.assertTrue('set -e' {operator} (ROOT / 'install.sh').read_text())\n"
    ),
    "missing list": (
        "def test_install_sets_errexit():\n    missing = []\n"
        "    if 'set -e' not in (ROOT / 'install.sh').read_text():\n        missing.append('install.sh')\n    assert missing == []\n"
    ),
}


@pytest.mark.parametrize("operator", ["in", "not in"])
@pytest.mark.parametrize("form", ["assert", "assertTrue"])
def test_a_named_file_required_to_hold_or_to_lack_a_text_is_reported(form, operator):
    source = NAMED_FILE_CHECKS[form].format(operator=operator)
    assert flagged(source) == def_lines(HEAD + source)


@pytest.mark.parametrize("form", ["assert", "assertTrue"])
def test_a_walked_set_required_to_lack_a_text_is_not_reported_where_a_named_file_is(form):
    walked = NAMED_FILE_CHECKS[form].format(operator="not in").replace("(ROOT / 'install.sh')", "next(ROOT.rglob('*.sh'))")
    assert flagged(walked) == []


def test_a_named_file_collected_as_missing_a_text_is_reported_and_a_text_it_may_hold_is_not():
    source = NAMED_FILE_CHECKS["missing list"]
    assert flagged(source) == def_lines(HEAD + source)
    assert flagged(source.replace("'set -e' not in (ROOT / 'install.sh').read_text()", "not (ROOT / 'install.sh').read_text()")) == []
