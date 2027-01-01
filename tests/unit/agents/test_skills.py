from dataclasses import replace

import pytest

from quality import QualityError
from quality.bots.agents.skills import (
    INSTALLED,
    PATH,
    fields_of,
    form_faults,
    front_of,
    place_faults,
    skill_limits,
)
from quality.export.explained import SKILLS
from tests.unit.bots.support import RULES
from tests.unit.deep.support import snapshot_of

LIMITS = skill_limits(RULES)
GOOD = "---\nname: own-a\ndescription: Reads a report.\n---\n\n# A\n"
PREFIXED = {PATH: "prefix: own-\n"}
BOMB = "a0: &a0 [x, x, x, x, x, x, x, x, x, x]\n" + "".join(f"a{step}: &a{step} [{', '.join([f'*a{step - 1}'] * 10)}]\n" for step in range(1, 6))
RUNS = "x: !!python/object/apply:pathlib.Path.touch [!!python/object/apply:pathlib.Path [{}]]\n"


def page(front: str) -> dict:
    return {"skills/own-a/SKILL.md": f"---\n{front}---\n\n# A\n"}


def form_of(root, files: dict) -> list:
    return [(path.removeprefix("skills/"), line) for path, line, _reason in form_faults(snapshot_of(root, files), LIMITS)]


def place_of(root, files: dict, links: dict | None = None) -> list:
    held = links or {}
    snapshot = replace(snapshot_of(root, {**files, **held}), links=set(held))
    return [path for path, _line, _reason in place_faults(snapshot, True)]


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"skills/own-a/SKILL.md": GOOD}, []),
        ({"skills/own-a/SKILL.md": GOOD.replace("\n", "\r\n")}, []),
        ({"skills/own-a/SKILL.md": GOOD, "skills/own-b/notes.md": "x\n"}, [("own-b", None)]),
        ({"skills/own-a/SKILL.md": GOOD, "skills/own-b/deep/SKILL.md": GOOD}, [("own-b", None)]),
        ({"skills/own-a/SKILL.md": GOOD, "skills/README.md": "x\n"}, []),
        ({"skills/own-a/SKILL.md": "# A\n"}, [("own-a/SKILL.md", None)]),
        ({"skills/own-a/SKILL.md": GOOD.replace("---\n\n", "\n")}, [("own-a/SKILL.md", None)]),
        ({"skills/own-a/SKILL.md": f"\n{GOOD}"}, [("own-a/SKILL.md", None)]),
        ({"skills/own-a/SKILL.md": ""}, [("own-a/SKILL.md", None)]),
        ({"skills/own-a/SKILL.md": "---\n- own-a\n---\n"}, [("own-a/SKILL.md", None)]),
    ],
    ids=["good", "windows-lines", "no-page", "page-too-deep", "file-beside", "no-front", "open-front", "late-front", "empty", "list"],
)
def test_a_skill_folder_holds_a_page_with_a_closed_frontmatter(tmp_path, files, expected):
    assert form_of(tmp_path, files) == expected


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("name: own-a\n", None),
        ("", 1),
        ("name:\n", 2),
        ("name: 12\n", 2),
        ("name: own-b\n", 2),
        ("name: Own-a\n", 2),
        ("name: own--a\n", 2),
        ("name: -own-a\n", 2),
        ("name: own-a-\n", 2),
        (f"name: {'a' * 65}\n", 2),
    ],
    ids=["good", "missing", "null", "number", "other-folder", "upper-case", "two-hyphens", "hyphen-first", "hyphen-last", "65-characters"],
)
def test_a_name_has_the_form_of_the_specification_and_is_the_one_of_its_folder(tmp_path, name, line):
    assert form_of(tmp_path, page(f"{name}description: Reads.\n")) == ([] if line is None else [("own-a/SKILL.md", line)])


@pytest.mark.parametrize("folder", ["Own-a", "own--a", "own_a", "a" * 65])
def test_a_name_that_breaks_the_form_is_reported_also_where_its_folder_has_the_same(tmp_path, folder):
    files = {f"skills/{folder}/SKILL.md": f"---\nname: {folder}\ndescription: Reads.\n---\n"}
    assert form_of(tmp_path, files) == [(f"{folder}/SKILL.md", 2)]


def test_a_name_of_64_characters_is_none_too_many(tmp_path):
    folder = "a" * 64
    assert form_of(tmp_path, {f"skills/{folder}/SKILL.md": f"---\nname: {folder}\ndescription: Reads.\n---\n"}) == []


@pytest.mark.parametrize(
    ("front", "line"),
    [
        ("", 1),
        ("description:\n", 3),
        ("description: '  '\n", 3),
        ("description: [a]\n", 3),
        (f"description: {'x' * 1024}\n", None),
        (f"description: {'x' * 1025}\n", 3),
        ("description: x\ncompatibility: Needs git.\n", None),
        ("description: x\ncompatibility: ''\n", 4),
        (f"description: x\ncompatibility: {'x' * 500}\n", None),
        (f"description: x\ncompatibility: {'x' * 501}\n", 4),
    ],
    ids=["missing", "null", "blank", "list", "1024", "1025", "compatibility", "compatibility-empty", "compatibility-500", "compatibility-501"],
)
def test_the_texts_of_a_frontmatter_are_there_and_not_too_long(tmp_path, front, line):
    assert form_of(tmp_path, page(f"name: own-a\n{front}")) == ([] if line is None else [("own-a/SKILL.md", line)])


@pytest.mark.parametrize(("lines", "reported"), [(500, False), (501, True)])
def test_a_page_holds_at_most_500_lines(tmp_path, lines, reported):
    text = GOOD + "x\n" * (lines - GOOD.count("\n"))
    assert form_of(tmp_path, {"skills/own-a/SKILL.md": text}) == ([("own-a/SKILL.md", None)] if reported else [])


@pytest.mark.parametrize(
    "extra",
    ["x: !!str a\n", "x: !own a\n", BOMB, f"x: {'[' * 60}{']' * 60}\n" * 2, f"x: {'[' * 300}{']' * 300}\n", "x: [\n", "name: own-a\n", "%\n"],
    ids=["standard-tag", "own-tag", "alias-bomb", "repeated-key", "deep", "broken", "second-name", "no-yaml"],
)
def test_a_hostile_frontmatter_ends_as_one_finding(tmp_path, extra):
    assert form_of(tmp_path, page(f"name: own-a\ndescription: Reads.\n{extra}")) == [("own-a/SKILL.md", None)]


def test_a_tag_that_names_code_runs_nothing(tmp_path):
    mark = tmp_path / "ran"
    assert form_of(tmp_path / "tree", page(f"name: own-a\ndescription: Reads.\n{RUNS.format(mark)}")) == [("own-a/SKILL.md", None)]
    assert not mark.exists()


def test_a_frontmatter_that_is_no_mapping_is_reported(tmp_path):
    assert form_of(tmp_path, page("- name\n")) == [("own-a/SKILL.md", None)]


@pytest.mark.parametrize("place", INSTALLED)
def test_a_file_where_skills_are_installed_is_reported_and_a_link_to_the_source_is_not(tmp_path, place):
    files = {**PREFIXED, "skills/own-a/SKILL.md": GOOD}
    assert place_of(tmp_path / "file", {**files, f"{place}/own-a/SKILL.md": GOOD}) == [f"{place}/own-a/SKILL.md"]
    assert place_of(tmp_path / "links", files, {f"{place}/own-a": "../../skills/own-a", f"{place}/own-b/SKILL.md": "../../../skills/own-b/SKILL.md"}) == []
    assert place_of(tmp_path / "folder", files, {place: "../skills"}) == []
    away = {f"{place}/a": "../../../skills/own-a", f"{place}/b": "/skills/own-a", f"{place}/c": "../../skills-old/a"}
    assert place_of(tmp_path / "away", files, away) == sorted(away)


@pytest.mark.parametrize("place", INSTALLED)
def test_a_link_in_place_of_the_folder_above_is_reported_unless_it_leads_to_the_source(tmp_path, place):
    above = place.partition("/")[0]
    files = {**PREFIXED, "skills/own-a/SKILL.md": GOOD}
    held = {**files, "shared/agents/skills/own-b/SKILL.md": GOOD}
    assert place_of(tmp_path / "held", held, {above: "shared/agents"}) == [above]
    assert place_of(tmp_path / "source", held, {above: "."}) == []
    assert place_of(tmp_path / "empty", files, {above: "shared/agents"}) == []
    assert place_of(tmp_path / "other", held, {"notes": "shared/agents"}) == []


@pytest.mark.parametrize("files", [{}, {"a.py": "x = 1\n"}, {"skills/a.py": "x = 1\n"}, {"skills/tool/run.py": "x = 1\n"}, PREFIXED], ids=["empty", "other", "module", "folder", "prefix-only"])
def test_a_repository_without_skills_gets_no_finding(tmp_path, files):
    assert form_of(tmp_path, files) == []
    assert place_of(tmp_path, files) == []


def test_a_skill_folder_outside_the_prefix_is_reported(tmp_path):
    files = {**PREFIXED, "skills/own-a/SKILL.md": GOOD, "skills/other-a/SKILL.md": GOOD, "skills/owner/SKILL.md": GOOD}
    assert place_of(tmp_path, files) == ["skills/other-a", "skills/owner"]


@pytest.mark.parametrize(
    ("names", "line"),
    [
        (("own-tool-a", "own-tool-b"), "`prefix: own-tool-`"),
        (("own-a", "other-b"), "`prefix: <the start all skill folders of this repository share>-`"),
        (("own-a",), "`prefix: own-`"),
    ],
    ids=["shared", "nothing-shared", "one-skill"],
)
def test_skills_without_a_prefix_get_one_finding_that_shows_the_line_to_add(tmp_path, names, line):
    files = {f"skills/{name}/SKILL.md": GOOD for name in names}
    for settings in ({}, {PATH: ""}):
        ((path, row, reason),) = place_faults(snapshot_of(tmp_path, {**files, **settings}), True)
        assert (path, row) == (PATH, None)
        assert line in reason


def test_the_line_a_finding_shows_ends_it(tmp_path):
    files = {"skills/own-tool-a/SKILL.md": GOOD, "skills/own-tool-b/SKILL.md": GOOD}
    ((_path, _row, reason),) = place_faults(snapshot_of(tmp_path, files), True)
    assert place_of(tmp_path, {**files, PATH: f"{reason.split('`')[1]}\n"}) == []


@pytest.mark.parametrize("text", ["prefix: own\n", "prefix: ''\n", "prefix: [own-]\n", "prefix: Own-\n", "prefix: own-\nmore: 1\n", "- own-\n"], ids=["no-hyphen", "empty", "list", "upper-case", "second-key", "no-mapping"])
def test_a_malformed_prefix_stops_the_checked_side_and_names_none_on_the_other(tmp_path, text):
    snapshot = snapshot_of(tmp_path, {"skills/own-a/SKILL.md": GOOD, PATH: text})
    with pytest.raises(QualityError, match=PATH):
        place_faults(snapshot, True)
    assert [path for path, _line, _reason in place_faults(snapshot, False)] == [PATH]


def test_a_byte_order_mark_in_front_of_a_good_frontmatter_is_named(tmp_path):
    ((path, line, reason),) = form_faults(snapshot_of(tmp_path, {"skills/own-a/SKILL.md": "\ufeff" + GOOD}), LIMITS)
    assert (path, line) == ("skills/own-a/SKILL.md", None) and "byte order mark" in reason


@pytest.mark.parametrize("skill", SKILLS)
def test_a_skill_without_the_code_has_the_form_and_the_place_and_says_what_it_needs(tmp_path, skill):
    own = RULES.parent
    paths = [PATH, *(path.relative_to(own).as_posix() for path in (own / "skills" / skill).iterdir())]
    snapshot = snapshot_of(tmp_path, {path: (own / path).read_text(encoding="utf-8") for path in paths})
    assert form_faults(snapshot, LIMITS) == place_faults(snapshot, True) == []
    page_path = f"skills/{skill}/SKILL.md"
    fields, _lines = fields_of(front_of((own / page_path).read_bytes()), page_path)
    assert "compatibility" in fields
