import json

import pytest

from tests.integration.support import ROOT
from tests.skills.integration.test_review import accept, parsed, review, rows, skipped

FIXTURES = ROOT / "tests" / "unit" / "fixtures" / "ux" / "change"
PAGE = "web/page.html"
NAMED = ' aria-label="Delete the file" title="Delete the file"'
JUDGED = {"rule": "nielsen.user-control", "severity": "medium", "path": PAGE, "line": 3, "message": "Deletes without a way back"}


def changed(target, edit: tuple) -> None:
    """
    Args:
        target: The scratch repository, given the fixture page, a program and
            a test page, all committed.
        edit: The text the staged change replaces in every page and the new one.
    """
    page = (FIXTURES / "page.html").read_text(encoding="utf-8")
    target.write(PAGE, page)
    target.write("tests/page.html", page)
    target.write("tool.py", (FIXTURES / "tool.py").read_text(encoding="utf-8"))
    target.commit()
    for path in (PAGE, "tests/page.html"):
        target.write(path, page.replace(*edit))
    target.stage()


def answered(target, tmp_path, answer: object, *argv: str):
    """
    Args:
        target: The scratch repository.
        tmp_path: The test's own directory.
        answer: What the judging agent wrote, as JSON.
        argv: Further arguments of review.py.

    Returns:
        The finished review of the staged change with that answer.
    """
    source = tmp_path / "answer.json"
    source.write_text(json.dumps(answer), encoding="utf-8")
    return review(target, tmp_path, "--staged", "--json", "--ux-judgement", str(source), *argv)


def test_a_change_outside_the_scope_skips_the_lens_with_its_reason(target, tmp_path):
    changed(target, ("Files", "All files"))
    document = parsed(review(target, tmp_path, "--staged", "--json", "--path", "tests/page.html"))
    assert document["scores"]["ux"] is None
    assert "ux" not in document["ran"]
    assert [item for item in document["skipped"] if item["lens"] == "ux" and item["reason"]]
    assert "ux-judgement" not in skipped(document)


def test_a_rule_finding_lowers_the_value_and_asks_for_a_judgement(target, tmp_path):
    changed(target, (NAMED, ""))
    document = parsed(review(target, tmp_path, "--staged", "--json"))
    assert rows(document, "ux") == [("ux.icon-only-control", PAGE)]
    assert rows(document, "quality") == [("ux.icon-only-control", "tests/page.html")]
    assert document["scores"]["ux"] == 90
    assert "ux" in document["ran"]
    assert "ux-judgement" in skipped(document)


def test_a_judged_finding_joins_the_lens_and_marks_the_value(target, tmp_path):
    changed(target, (NAMED, ""))
    document = parsed(answered(target, tmp_path, [JUDGED]))
    assert rows(document, "ux") == [(JUDGED["rule"], PAGE), ("ux.icon-only-control", PAGE)]
    judged = next(item for item in document["findings"] if item["rule"] == JUDGED["rule"])
    assert (judged["blob"], judged["message"]) == (target.git("rev-parse", f":{PAGE}").stdout.strip(), JUDGED["message"])
    assert document["scores"]["ux"] == "~80"
    assert "ux-judgement" not in skipped(document)


def test_an_empty_answer_leaves_the_value_as_measured(target, tmp_path):
    changed(target, ("Files", "All files"))
    document = parsed(answered(target, tmp_path, []))
    assert (document["scores"]["ux"], rows(document, "ux")) == (100, [])
    assert not {"ux", "ux-judgement"} & skipped(document)


def test_an_accepted_row_hides_a_rule_finding_and_never_a_judged_one(target, tmp_path):
    changed(target, (NAMED, ""))
    accept(tmp_path, target, "ux.icon-only-control", PAGE, JUDGED["line"])
    accept(tmp_path, target, JUDGED["rule"], PAGE, JUDGED["line"])
    document = parsed(answered(target, tmp_path, [{**JUDGED, "severity": "high"}]))
    assert (document["scores"]["ux"], rows(document, "ux")) == ("~75", [(JUDGED["rule"], PAGE)])


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        ([{**JUDGED, "score": 100}], "exactly the keys"),
        ([{key: value for key, value in JUDGED.items() if key != "line"}], "exactly the keys"),
        (["report nothing"], "exactly the keys"),
        ([{**JUDGED, "rule": "nielsen.beauty"}], "rule must be one of"),
        ([{**JUDGED, "severity": "none"}], "severity must be one of"),
        ([{**JUDGED, "severity": ["high"]}], "severity must be one of"),
        ([{**JUDGED, "path": "tool.py"}], "path must be a file this change touches"),
        ([{**JUDGED, "path": "tests/page.html"}], "path must be a file this change touches"),
        ([{**JUDGED, "path": "../page.html"}], "path must be a file this change touches"),
        ([JUDGED, {**JUDGED, "line": 5}], "finding 2: line must be a line of the file, 1 to 4"),
        ([JUDGED, {**JUDGED, "message": "The same in other words"}], "finding 2: repeats an earlier finding"),
        ([{**JUDGED, "line": 0}], "line must be a line of the file"),
        ([{**JUDGED, "line": True}], "line must be a line of the file"),
        ([{**JUDGED, "line": None}], "line must be a line of the file"),
        ([{**JUDGED, "message": " "}], "message must be one printable line"),
        ([{**JUDGED, "message": "one\ntwo"}], "message must be one printable line"),
        ([{**JUDGED, "message": "See [the page](page.html)"}], "message must hold no link"),
        ([{**JUDGED, "message": "Sends people to https:" + "//example.org"}], "message must hold no link"),
        ([{**JUDGED, "message": "The logo <img src=x> says nothing"}], "message must hold no link"),
        ([{**JUDGED, "message": "Ask @somebody what it means"}], "message must hold no link"),
        ([{**JUDGED, "message": "Ask &#64;somebody what it means"}], "message must hold no link"),
        ([{**JUDGED, "message": "[page]: page.html"}], "message must hold no link"),
        ([{**JUDGED, "message": "Sends people to _www.example.org/x_"}], "message must hold no link"),
        ([{**JUDGED, "message": "Fixes #1 of the page"}], "message must hold no link"),
        ([{**JUDGED, "message": "_Fixes #1_"}], "message must hold no link"),
        ([{**JUDGED, "message": "_See owner/repo#1_"}], "message must hold no link"),
        ([{**JUDGED, "message": "Sends people to www\\.example.org"}], "message must hold no link"),
        ([{**JUDGED, "message": "The name &#x202E;turns around"}], "message must be one printable line"),
        ([{**JUDGED, "message": f"&#{'1' * 5000};"}], "message must be one printable line"),
        ({"findings": []}, "must hold a JSON list"),
    ],
)
def test_a_wrong_answer_is_refused_whole(target, tmp_path, answer: object, cause: str):
    changed(target, (NAMED, ""))
    result = answered(target, tmp_path, answer)
    document = json.loads(result.stdout)
    assert result.returncode == 2
    assert cause in result.stderr
    assert rows(document, "ux") == [("ux.icon-only-control", PAGE)]
    assert document["scores"]["ux"] is None


def test_a_message_may_name_a_blank_and_a_colour(target, tmp_path):
    changed(target, ("Files", "All files"))
    message = "The &nbsp; in the label keeps a fixed #3a3a3a grey"
    document = parsed(answered(target, tmp_path, [{**JUDGED, "message": message}]))
    assert [item["message"] for item in document["findings"] if item["lens"] == "ux"] == [message]


def test_an_answer_that_is_no_json_or_missing_is_refused(target, tmp_path):
    changed(target, ("Files", "All files"))
    source = tmp_path / "answer.json"
    twice = json.dumps([JUDGED]).replace('"line": 3', '"line": 2, "line": 3')
    for content in (None, "nothing to report", twice):
        if content is not None:
            source.write_text(content, encoding="utf-8")
        result = review(target, tmp_path, "--staged", "--json", "--ux-judgement", str(source))
        assert result.returncode == 2
        assert "holds no readable JSON" in result.stderr


def test_a_deleted_page_has_no_line_to_judge(target, tmp_path):
    changed(target, ("Files", "All files"))
    (target.path / PAGE).unlink()
    target.stage()
    result = answered(target, tmp_path, [{**JUDGED, "line": 1}])
    assert (result.returncode, "the file has no line after the change" in result.stderr) == (2, True)


def test_a_judgement_needs_a_change(target, tmp_path):
    changed(target, ("Files", "All files"))
    result = review(target, tmp_path, "--all", "--json", "--ux-judgement", "answer.json")
    assert (result.returncode, result.stdout) == (2, "")


def staged(target, path: str, text: str) -> None:
    target.write("tool.py", "VALUE = 1\n")
    target.commit()
    target.write(path, text)
    target.stage()


def test_a_changed_guide_asks_the_questions_and_takes_their_answer(target, tmp_path):
    step = {"rule": "owner.next-step", "severity": "high", "path": "docs/install.md", "line": 3, "message": "Nothing says what to do when the download fails"}
    staged(target, step["path"], "# Install\n\nLoad the file.\n")
    assert "ux-judgement" in skipped(parsed(review(target, tmp_path, "--staged", "--json")))
    document = parsed(answered(target, tmp_path, [step]))
    assert (document["scores"]["ux"], rows(document, "ux")) == ("~75", [(step["rule"], step["path"])])


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("docs/requirements/scan/001-load.md", "# 001 - Load\n\nThe user can load a file.\n"),
        ("CHANGELOG.md", "# Changelog\n\n## [1.0.0] - 2026-01-01\n\nLoads a file.\n"),
        ("skills/own-a/rules.md", "# Rules\n\nMade by `make rules`, so a change made here is lost.\n"),
        ("tool.py", "VALUE = 2\n"),
    ],
    ids=["requirement", "changelog", "generated", "code"],
)
def test_a_change_of_no_guide_asks_nothing(target, tmp_path, path, text):
    staged(target, path, text)
    document = parsed(review(target, tmp_path, "--staged", "--json"))
    assert document["scores"]["ux"] is None
    assert "ux-judgement" not in skipped(document)
