import shlex

from quality.bots.agents.labels import LABELS
from tests.unit.agents.support import FORBIDDEN, answer, asked, excepting

RULE = "repo.agents.labels"
LIST = "/labels?per_page=100&page=1"


def labelled(*names: str) -> tuple:
    found, notes, _paths = asked({LIST: answer([{"name": name, "color": "ededed"} for name in names])}, RULE, excepting())
    return found, notes


def test_only_the_labels_of_the_common_set_are_asked_for():
    first, *rest = LABELS
    assert labelled(*LABELS) == labelled(*map(str.upper, LABELS), "wontfix") == ([], [])
    found, _notes = labelled(*rest, "wontfix")
    assert [(path, reason.partition(" is missing")[0]) for path, reason in found] == [("labels", first)]


def test_the_command_a_finding_names_creates_that_label():
    found, _notes = labelled()
    commands = [shlex.split(reason.partition("`")[2].removesuffix("`")) for _path, reason in found]
    assert [(words[3], (words[5], words[7])) for words in commands] == list(LABELS.items())


def test_a_list_github_refuses_is_not_covered():
    found, notes, _paths = asked({LIST: FORBIDDEN}, RULE, excepting())
    assert (found, notes) == ([], ["labels: GitHub answered 403 for GET /labels"])
