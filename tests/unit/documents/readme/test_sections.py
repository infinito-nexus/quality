import pytest

from quality import QualityError
from tests.unit.documents.readme.support import (
    FILES,
    PAGE,
    README,
    changed,
    line_of,
    page_hits,
)
from tests.unit.documents.support import judged, rule_settings, side_of

QUICK = README[README.index("## 🚀") : README.index("## ⚙️")]
AUTHOR = README[README.index("## 👥") : README.index("## 📄")]
MORE = README[README.index("## 📚") : README.index("## 👥")]
ADA = "[Ada Lovelace](https://ada.example.org)"
LINKED = "[MIT licence](LICENSE)"
REASONS = ".quality/readme.yml"
SECTIONS = rule_settings("convention.readme-section-missing")["sections"]


@pytest.mark.parametrize(
    ("heading", "reported"),
    [("## 🎛️ Cards", False), ("## ✨ Cards", False), ("## 1️⃣ Cards", False), ("### Cards", False), ("## Cards", True), ("## Cards 🎛️", True), ("## 1 Card", True), ("Cards\n---", True)],
)
def test_a_big_heading_starts_with_an_emoji(tmp_path, heading, reported):
    readme = changed(("## 🎛️ Cards", heading))
    assert page_hits(tmp_path, "heading-emoji", readme) == ([(line_of(readme, heading.partition("\n")[0]), None)] if reported else [])


@pytest.mark.parametrize("section", SECTIONS)
def test_a_missing_section_is_named(tmp_path, section):
    readme = changed((f"## {section.partition(' ')[0]}", "## 🎈"))
    assert page_hits(tmp_path, "section-missing", readme) == [(None, section)]


def test_a_section_is_known_with_and_without_the_picture_mark(tmp_path):
    assert page_hits(tmp_path, "section-missing", changed(("## ⚙️", "## ⚙"))) == []


def test_a_smaller_heading_starts_no_section(tmp_path):
    assert page_hits(tmp_path, "section-missing", changed(("## 📚", "### 📚"))) == [(None, "📚 more")]


def test_a_doubled_section_is_reported_at_the_second_one(tmp_path):
    readme = changed(("## 🎛️ Cards", "## 📚 Cards"))
    assert page_hits(tmp_path, "section-doubled", README) == []
    assert page_hits(tmp_path, "section-doubled", readme) == [(line_of(readme, "## 📚 More"), "📚 more")]


def test_a_section_out_of_order_is_reported(tmp_path):
    readme = changed((MORE, ""), (QUICK, f"{QUICK}{MORE}"))
    assert page_hits(tmp_path, "section-order", README) == []
    assert page_hits(tmp_path, "section-order", readme) == [(line_of(readme, "## 📚"), "📚 more")]


def test_two_sections_that_changed_places_are_one_finding(tmp_path):
    readme = changed((MORE + AUTHOR, AUTHOR + MORE))
    assert len(page_hits(tmp_path, "section-order", readme)) == 1


@pytest.mark.parametrize("place", ["## ⚙️", "## 👥", "## 📄"])
def test_an_own_section_may_stand_anywhere(tmp_path, place):
    readme = changed((place, f"## 🎈 Party\n\nHooray.\n\n{place}"))
    assert [page_hits(tmp_path, rule, readme) for rule in ("section-missing", "section-doubled", "section-order", "heading-emoji")] == [[], [], [], []]


@pytest.mark.parametrize(
    ("block", "count"),
    [
        ("```bash\npip install engine\n\n# A comment\nengine init\nengine sum\n```", 3),
        ("```bash\npip install engine\nengine init\nengine sum\nengine show\n```", 4),
        ("```bash\npip install engine\nengine init\n```\n\nThen:\n\n```sh\nengine sum\nengine show\n```", 4),
        ("```console\n$ engine init\nready\nsteady\n$ engine sum\n42\n43\n```", 2),
        ("```bash\ndocker run \\\n  --rm \\\n  engine \\\n  sum\n```", 1),
        ("```bash\nengine sum <<'ROWS'\n1\n2\n3\n4\nROWS\n```", 1),
        ("```python\nimport engine\na = 1\nb = 2\nprint(engine.total(a, b))\n```", 0),
        ("```yaml\na: 1\nb: 2\nc: 3\nd: 4\n```", 0),
    ],
    ids=["three", "four", "four-in-two-blocks", "answers", "continued", "heredoc", "python", "yaml"],
)
def test_a_quick_start_takes_at_most_three_commands(tmp_path, block, count):
    readme = changed((QUICK, f"## 🚀 Quick start\n\n{block}\n\n"))
    assert page_hits(tmp_path, "quick-start", readme) == ([(line_of(readme, "## 🚀"), count)] if count > 3 else [])


def test_commands_of_other_sections_are_not_counted(tmp_path):
    readme = changed(("## 🎛️ Cards", "## 🎛️ Cards\n\n```bash\na\nb\nc\nd\n```"))
    assert page_hits(tmp_path, "quick-start", readme) == []


def test_a_library_leaves_the_quick_start_out_with_a_reason(tmp_path):
    readme = changed((QUICK, ""))
    declared = {REASONS: "quick_start: a library other programs load\n"}
    assert page_hits(tmp_path / "bare", "section-missing", readme) == [(None, "🚀 quick start")]
    assert page_hits(tmp_path / "declared", "section-missing", readme, declared) == []
    assert judged("convention.readme-quick-start-reason", side_of(tmp_path / "reason", {**FILES, PAGE: readme, **declared})) == []


@pytest.mark.parametrize("reason", ["", " ''", " true", " [a, b]"])
def test_a_quick_start_left_out_without_a_reason_is_reported(tmp_path, reason):
    side = side_of(tmp_path, {**FILES, REASONS: f"# Why\nquick_start:{reason}\n"})
    assert judged("convention.readme-quick-start-reason", side) == [(REASONS, 2, None)]


def test_an_unknown_setting_is_an_error(tmp_path):
    side = side_of(tmp_path, {**FILES, REASONS: "quickstart: no\n"})
    with pytest.raises(QualityError, match="quickstart"):
        judged("convention.readme-section-missing", side)


@pytest.mark.parametrize(
    ("link", "linked"),
    [
        (LINKED, True),
        ("<a href='./LICENSE'>MIT licence</a>", True),
        ("[MIT licence](https://github.com/ada/engine/blob/main/LICENSE)", True),
        ("MIT licence", False),
        ("[MIT licence](https://opensource.org/license/mit)", False),
        ("[MIT licence](docs/licence.md)", False),
    ],
)
def test_the_licence_section_leads_to_the_licence_file(tmp_path, link, linked):
    readme = changed((LINKED, link))
    assert page_hits(tmp_path, "licence-link", readme) == ([] if linked else [(line_of(readme, "## 📄"), None)])


@pytest.mark.parametrize("name", ["COPYING", "license", "LICENSE-MIT", "LICENSES/engine.txt"])
def test_the_licence_file_may_have_another_known_name(tmp_path, name):
    readme = changed((LINKED, f"[MIT licence]({name})"))
    assert page_hits(tmp_path, "licence-link", readme, {"LICENSE": None, name: FILES["LICENSE"]}) == []


def test_a_heading_right_below_a_table_starts_its_section(tmp_path):
    readme = changed(("## 👥", "| a | b |\n| - | - |\n| c | d |\n## 👥"))
    assert page_hits(tmp_path, "section-missing", readme) == []


APACHE = "\n                                 Apache License\n                           Version 2.0, January 2004\n"
AGPL = "                    GNU AFFERO GENERAL PUBLIC LICENSE\n                       Version 3, 19 November 2007\n"
GPL = "                    GNU GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007\n"


@pytest.mark.parametrize(
    ("told", "held", "same"),
    [
        ("MIT licence", FILES["LICENSE"], True),
        ("Apache-2.0", APACHE, True),
        ("AGPL-3.0", AGPL, True),
        ("GPLv3", GPL, True),
        ("Licence of the house", FILES["LICENSE"], True),
        ("MIT licence", "All rights reserved.\n", True),
        ("MIT licence", APACHE, False),
        ("Apache-2.0", FILES["LICENSE"], False),
        ("GPLv3", AGPL, False),
        ("AGPL-3.0", GPL, False),
        ("GPL-3.0-or-later", GPL, True),
        ("GPL-2.0-only", GPL, False),
        ("Apache License, Version 2.0", APACHE, True),
        ("Apache-2.0 since version 1.3", APACHE, True),
        ("GPL. 2 fonts are not", GPL, True),
        ("BSD-3-Clause", "BSD 3-Clause License\n", True),
        ("BSD-2-Clause", "BSD 3-Clause License\n", False),
    ],
)
def test_the_licence_section_names_the_licence_of_the_file(tmp_path, told, held, same):
    readme = changed((LINKED, f"[{told}](LICENSE)"))
    assert page_hits(tmp_path, "licence-name", readme, {"LICENSE": held}) == ([] if same else [(line_of(readme, "## 📄"), None)])


@pytest.mark.parametrize(
    ("author", "linked"),
    [
        (ADA, True),
        ("<a href='https://ada.example.org'>Ada Lovelace</a>", True),
        ("Ada Lovelace", False),
        ("[Ada Lovelace](http://ada.example.org)", False),
        ("[Ada Lovelace](docs/ada.md)", False),
        ("Ada Lovelace [🌐](https://ada.example.org)", False),
        ("[![Ada Lovelace](docs/look/engine.png)](https://ada.example.org)", False),
    ],
)
def test_the_author_section_links_a_name(tmp_path, author, linked):
    readme = changed((ADA, author))
    assert page_hits(tmp_path, "author", readme) == ([] if linked else [(line_of(readme, "## 👥"), None)])
