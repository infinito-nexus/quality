import pytest

from tests.integration.hardening.decisions.support import apply, judged, places
from tests.integration.rules.test_legal import MIT, lockfile
from tests.integration.support import (
    branchy,
    edit_yaml,
    findings_of_rule,
    report,
    rule_ids,
    rules_copy,
)

COMMENT = "clean.comment"
COMPLEXITY = "clean.complexity"
LICENCE = "legal.dependency-license"
PACKAGES = "package-lock.json"


def functions(*branches: int) -> str:
    return "\n\n".join(branchy("work", count) for count in branches)


def row_of(text: str, name: str) -> int:
    return next(number for number, line in enumerate(text.splitlines(), start=1) if f"/{name}" in line)


def merged(target, ours: dict, theirs: dict, result: dict) -> dict:
    """
    Args:
        target: Empty repository.
        ours: Files of the branch a merge runs on.
        theirs: Files of the branch it takes over.
        result: Files as the merge leaves them in the index.

    Returns:
        The JSON report of `--staged` before the merge is committed.
    """
    target.write("LICENSE", MIT)
    target.commit()
    target.git("checkout", "-q", "-b", "other")
    apply(target, theirs)
    target.commit()
    target.git("checkout", "-q", "main")
    apply(target, ours)
    target.commit()
    target.git("merge", "-q", "--no-commit", "--no-ff", "other", tolerate_failure=True)
    apply(target, result)
    target.stage()
    return report(target.check("--staged", "--json"))


def values(document: dict, rule: str) -> list:
    return sorted(item["value"] for item in document["findings"] if item["rule"] == rule)


@pytest.mark.parametrize(("ours", "theirs"), [((13, 11), (15,)), ((15,), (13, 11))], ids=["fewer in theirs", "fewer in ours"])
def test_a_merge_may_keep_the_larger_value_of_either_parent_and_no_more(target, ours, theirs):
    files = [{"work.py": functions(*branches)} for branches in (ours, theirs)]
    assert values(merged(target, *files, {"work.py": functions(11, 15)}), COMPLEXITY) == []
    target.write("work.py", functions(12, 15, 10))
    target.stage()
    assert values(report(target.check("--staged", "--json")), COMPLEXITY) == [11, 13]


def test_a_merge_may_keep_the_packages_of_both_parents_and_no_more(target):
    files = [{PACKAGES: lockfile(name)} for name in ("ours", "theirs")]
    assert places(merged(target, *files, {PACKAGES: lockfile("ours", "theirs")}), LICENCE) == []
    text = lockfile("ours", "theirs", "third")
    target.write(PACKAGES, text)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), LICENCE) == [(PACKAGES, row_of(text, "third"))]


def test_tools_failing_on_a_parent_are_named_in_the_order_of_the_parents(target):
    deep = "def test_deep():\n    assert 'b' in Path('a').read_text()" + " + 'c'" * 3000 + "\n"
    shallow = "from pathlib import Path\n\n\ndef test_shallow():\n    assert 'b' in Path('a').read_text()\n"
    ours, theirs = {'a"b.py': functions(12)}, {"tests/test_a.py": deep}
    document = merged(target, ours, theirs, {'a"b.py': None, "ab.py": functions(12), "tests/test_a.py": shallow})
    failed = [note.rpartition("counts as new: ")[2] for note in document["notes"] if note.startswith("base side failed")]
    assert [note.split()[0] for note in failed] == ["lizard", "tests/test_a.py:"]


def test_a_package_is_new_beside_an_old_one_of_the_same_licence(target, mode):
    text = lockfile("fresh", "known")
    document = judged(target, mode, {"LICENSE": MIT, PACKAGES: lockfile("known")}, {PACKAGES: text})
    assert places(document, LICENCE) == [(PACKAGES, row_of(text, "fresh"))]


def test_functions_of_one_name_are_compared_from_the_largest_down(target, mode):
    document = judged(target, mode, {"work.py": functions(11, 15)}, {"work.py": "x = 1\n\n\n" + functions(11, 15)})
    assert values(document, COMPLEXITY) == []


def test_a_value_of_another_file_or_rule_makes_no_new_one_old(target, mode):
    long = "def work(a):\n" + "    a += 1\n" * 60 + "    return a\n"
    before = {"left.py": functions(15), "long.py": long}
    document = judged(target, mode, before, {"left.py": "x = 1\n", "right.py": functions(12), "long.py": functions(11)})
    assert places(document, COMPLEXITY) == [("long.py", 1), ("right.py", 1)]


def test_a_finding_of_another_rule_makes_no_new_one_old(target, mode):
    before = {"used.py": "import os\n", "text.py": 'text = "one \N{EM DASH} two"\n'}
    after = {"used.py": "x = 1\n", "sorted.py": "import os\nimport abc\n\nprint(os, abc)\n", "text.py": 'text = "one"\n# TODO two\n'}
    document = judged(target, mode, before, after)
    assert places(document, "coding.import-order") == [("sorted.py", 1)]
    assert places(document, "clean.todo-without-link") == [("text.py", 2)]


def test_the_last_of_equal_comments_on_new_lines_is_the_new_one(target, mode):
    before = {"a.py": "if True:\n    # same note\n    a = 1\n"}
    assert places(judged(target, mode, before, {"a.py": "a = 0\n# same note\na = 1\n# same note\n"}), COMMENT) == [("a.py", 4)]


def test_an_old_comment_on_a_rewritten_line_counts_as_old(target, mode):
    before = {
        "a.py": "if True:\n    # same note\n    a = 1\n",
        "b.py": "b = 1\n# gone note\n",
        "c.py": "c = 1\n# moved note\n",
    }
    after = {"a.py": "a = 0\n# same note\na = 1\n# same note\na = 2\n# moved note\n", "b.py": "b = 1\n# same note\n", "c.py": "c = 1\n"}
    assert places(judged(target, mode, before, after), COMMENT) == [("a.py", 4)]


def test_a_finding_of_a_whole_file_stands_beside_one_of_a_line(target, mode):
    document = judged(target, mode, {"pkg/__init__.py": ""}, {"loose/a.py": "a = 1\n# new note\n"})
    assert (places(document, "coding.implicit-namespace"), places(document, COMMENT)) == ([("loose/a.py", None)], [("loose/a.py", 2)])


def judge_only_new_lines(rules: list) -> None:
    for rule in rules:
        if rule["id"] == "coding.implicit-namespace":
            rule.update(changed_only=True, changed_lines=True)


def test_a_rule_for_new_lines_keeps_a_finding_without_a_line(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "coding.yml", judge_only_new_lines)
    target.write("pkg/__init__.py", "")
    target.commit()
    target.write("loose/a.py", "a = 1\n")
    target.stage()
    assert rule_ids(target.check("--staged", "--json", "--rules", str(rules))) == ["coding.implicit-namespace"]
