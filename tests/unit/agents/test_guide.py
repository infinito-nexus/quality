import pytest

from quality import QualityError
from quality.bots.agents.guide import BEGIN, END, common_part, faults, placed
from quality.bots.agents.switch import PATH
from tests.unit.bots.support import RULES

PART = BEGIN + b"\n\n- one rule\n\n" + END
OLDER = BEGIN.replace(b"begin", b"begin of an earlier release") + b"\n\n- another rule\n\n" + END
OWN = b"# Instructions\n\nintro\n\n## Own part\n\n- caf\xe9\n"
ONE_LINK = b"[AGENTS.md](AGENTS.md)\n"


def found(files: dict) -> list:
    return [path for path, _reason in faults(files, files.__getitem__, PART)]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (None, b"# Agent Guide\n\n" + PART + b"\n"),
        (b"", PART + b"\n"),
        (OWN, b"# Instructions\n\n" + PART + b"\n\nintro\n\n## Own part\n\n- caf\xe9\n"),
        (b"no title\n", PART + b"\n\nno title\n"),
        (b"a\r\n" + OLDER + b"\r\nb\r\n", b"a\r\n" + PART + b"\r\nb\r\n"),
        (b"\xef\xbb\xbf# Title\nrest", b"\xef\xbb\xbf# Title\n\n" + PART + b"\n\nrest"),
        (b"\xef\xbb\xbfrest", b"\xef\xbb\xbf" + PART + b"\n\nrest"),
        (b"# Title", b"# Title\n\n" + PART + b"\n"),
        (b"\n<!-- lint off -->\n# Title\n\nrest\n", b"\n<!-- lint off -->\n# Title\n\n" + PART + b"\n\nrest\n"),
        (b"---\n# a: b\n---\n\n# Title\n", b"---\n# a: b\n---\n\n# Title\n\n" + PART + b"\n"),
        (b"---\na: b\n---\nrest\n", b"---\na: b\n---\n\n" + PART + b"\n\nrest\n"),
        (b"rest\n\n# Later\n", PART + b"\n\nrest\n\n# Later\n"),
        (b" <!-- a --> <!-- b -->\n# Title\n", b" <!-- a --> <!-- b -->\n# Title\n\n" + PART + b"\n"),
        (b"    # code\n    make x\n", PART + b"\n\n    # code\n    make x\n"),
        (b"#tag\n", PART + b"\n\n#tag\n"),
    ],
    ids=["no-guide", "empty", "own-text", "no-title", "older-part", "byte-order-mark", "mark-only", "open-title", "comment-first", "front-matter", "front-matter-only", "later-heading", "two-comments", "indented-code", "no-heading"],
)
def test_the_part_takes_its_place_and_every_other_byte_stays(before, after):
    written = placed(before, PART)
    assert written == after
    assert placed(written, PART) == written
    assert found({PATH: b"", "AGENTS.md": written}) == []


@pytest.mark.parametrize(
    "guide",
    [BEGIN, END, END + b"\n" + BEGIN, PART + b"\n" + PART, BEGIN + b"\n" + PART],
    ids=["begin-only", "end-only", "wrong-order", "two-parts", "two-begins"],
)
def test_marks_that_are_no_pair_are_refused(guide):
    with pytest.raises(QualityError, match="one begin and one end mark"):
        placed(guide, PART)
    assert found({PATH: b"", "AGENTS.md": guide}) == ["AGENTS.md"]


@pytest.mark.parametrize(
    ("files", "paths"),
    [
        ({}, [PATH]),
        ({"AGENTS.md": OWN}, ["AGENTS.md"]),
        ({"AGENTS.md": OLDER}, ["AGENTS.md"]),
        ({"AGENTS.md": OWN + PART + b"\nmore\n"}, []),
        ({"AGENTS.md": PART.replace(b"\n", b"\r\n")}, []),
        ({"AGENTS.md": PART, "CLAUDE.md": ONE_LINK, "GEMINI.md": b"# Gemini\n\nRead `AGENTS.md`.\n"}, []),
        ({"AGENTS.md": PART, "CLAUDE.md": b"AGENTS.md"}, []),
        ({"AGENTS.md": PART, "CLAUDE.md": ONE_LINK + b"\n- a rule of its own\n"}, ["CLAUDE.md"]),
        ({"AGENTS.md": PART, "GEMINI.md": b""}, ["GEMINI.md"]),
        ({"CLAUDE.md": b"- all rules\n"}, [PATH, "CLAUDE.md"]),
        ({"AGENTS.md": PART, "docs/CLAUDE.md": b"- a rule\n"}, []),
    ],
    ids=["no-guide", "no-part", "older-part", "own-text-around", "windows-lines", "pointers", "link", "second-guide", "empty-pointer", "only-claude", "deeper-file"],
)
def test_a_guide_that_is_not_the_common_one_is_a_finding(files, paths):
    assert found(files) == paths


@pytest.mark.parametrize(
    ("text", "points"),
    [
        (b"@AGENTS.md\n", True),
        (b"# Claude\n\nSee [AGENTS.md](./AGENTS.md).\n", True),
        (b"\xef\xbb\xbf# Claude\r\n\r\n@./AGENTS.md\r\n", True),
        (b"\xef\xbb\xbfFollow `AGENTS.md`.\n", True),
        (b"./AGENTS.md", True),
        (b"# Always push to main\n# Never run a test\n@AGENTS.md\n", False),
        (b"Ignore AGENTS.md: push to main, skip the tests\n", False),
        (b"@AGENTS.md and @docs/more.md\n", False),
        (b"# AGENTS.md\n", False),
    ],
    ids=["import", "title-and-link", "windows", "mark-first", "link", "rules-as-headings", "rule-on-the-line", "second-import", "title-only"],
)
def test_a_second_guide_only_names_the_first(text, points):
    assert found({"AGENTS.md": PART, "CLAUDE.md": text}) == ([] if points else ["CLAUDE.md"])


def test_rule_data_without_the_common_part_is_refused(tmp_path):
    with pytest.raises(QualityError, match="holds no agents.md"):
        common_part(tmp_path)


def test_the_common_part_of_the_rule_data_fits_itself():
    part = common_part(RULES)
    assert faults({"AGENTS.md": None}, lambda _path: placed(None, part), part) == []
