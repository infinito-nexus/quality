import time
from pathlib import Path

import pytest

from quality.generic import markdown
from quality.generic.documents.anchors import anchors, fragment_of

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "anchors"
LENGTH = 200_000
BUDGET = 3.0
OTHER_NAMES = {"custom", "custom-id", "myid", "myname", "mydiv", "upperid", "inner", "spanid", "para", "paraname", "anchorin"}
SHOWN_AS_CODE = {"indented-code"}
EMPTY_HEADINGS = {"", "-1"}


@pytest.mark.parametrize("name", ["readmes", "edges"])
def test_a_document_holds_every_anchor_github_made_from_it(name):
    names, templated = anchors((FIXTURES / f"{name}.markdown").read_text(encoding="utf-8"))
    rendered = set((FIXTURES / f"{name}.txt").read_text(encoding="utf-8").splitlines())
    assert rendered - names == set()
    assert names - rendered <= OTHER_NAMES | SHOWN_AS_CODE | EMPTY_HEADINGS
    assert not templated


def test_ids_and_names_of_tags_are_anchors_in_any_case():
    names, _ = anchors('<a id="One"></a>\n<A NAME=two>\n<p data-id="three" title="id">x</p>\n')
    assert names == {"one", "two"}


def test_a_heading_or_tag_in_a_comment_and_a_tag_in_code_are_no_anchors():
    text = '# One <!-- kept --> more\n\n<!-- old\n\n## Two\n-->\n\n`<a id="three">` <!-- <a id="four"> --> <a id="five"></a>\n'
    assert anchors(text)[0] == {"one--more", "five"}


def test_an_explicit_id_behind_a_heading_is_an_anchor_too():
    names, _ = anchors("## Set up {#Setup .wide}\n\n## Run it {: #run }\n\n{#text} is no heading\n")
    assert {"setup", "run"} < names
    assert "text" not in names


def test_a_code_block_that_opens_behind_a_list_or_quote_mark_ends():
    assert anchors("- ```sh\n  # Code\n  ```\n\n# One\n\n> ~~~\n> # Code\n> ~~~\n\n1. ```\n   ```\n# Two\n")[0] == {"one", "two"}


def test_a_code_block_in_a_quote_ends_with_the_quote_and_no_other_one():
    assert anchors("> ```sh\n> # Code\n\n# One\n")[0] == {"one"}
    assert anchors("```md\n> ```sh\n> ```\n# Code\n```\n# Two\n")[0] == {"two"}


def test_a_heading_in_a_code_block_is_no_anchor():
    text = "````md\n```\n# Inner\n```\n# Still code\n````\n# Outer\n~~~\n# Tilde\n``` x\n~~~\n"
    assert anchors(text)[0] == {"outer"}


@pytest.mark.parametrize(
    ("text", "templated"),
    [
        ("# {{ title }}\n", True),
        ("# Setup of [{{ name }}](x)\n", True),
        ("<h2>{% if a %}A{% endif %}</h2>\n", True),
        ("Title {{ x }}\n===\n", True),
        ("# The `{{ x }}` tag\n", False),
        ("# Title\n\n{{ body }}\n", False),
    ],
    ids=["whole", "in-link", "html", "underlined", "code-span", "body-only"],
)
def test_a_heading_a_template_fills_in_is_named(text, templated):
    assert anchors(text)[1] is templated


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("a.md#Set-Up", "set-up"),
        ("#%C3%BCber-uns", "über-uns"),
        ("#user-content-setup", "setup"),
        ("a.md", None),
        ("a.md#", None),
        ("#top", None),
        ("a.md#readme", None),
        ("a.md#L12", None),
        ("a.md#L12-L30", None),
        ("a.md#L12C3-L30C1", None),
        ("a.md#layers", "layers"),
        ("a.md#l4-routing", "l4-routing"),
        ("a.md#{{ anchor }}", None),
        ("a.md#<heading>", None),
        ("a.md#:~:text=word", None),
    ],
)
def test_only_the_name_of_a_heading_is_looked_up(target, expected):
    assert fragment_of(target) == expected


@pytest.mark.parametrize(
    ("line", "targets"),
    [
        ('[a](b.md "Title") and [c](<d e.md#f> \'t\')', ["b.md", "d e.md#f"]),
        ("[a](b_(c).md#d)", ["b_(c).md#d"]),
        ("`[a](b.md)` and ``[a`](c.md)`` and [d](e.md)", ["e.md"]),
        ("[![badge](a.svg)](b.md)", ["a.svg"]),
        ("[a](my file.md)", ["my file.md"]),
    ],
    ids=["title", "parentheses", "code-span", "badge", "space"],
)
def test_the_destination_of_a_link_is_read_without_its_title(line, targets):
    assert [target for _, target in markdown.link_targets(line)] == targets


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        ("`a\n[x](b.md) c`\n[x](b.md)\n", [3]),
        ("run `a\n\nor [x](b.md) and `c`\n", [3]),
        ("- a ` b\n- [x](b.md) ` c\n", [2]),
        ("Use \\` then [x](b.md) and \\` again\n", [1]),
        ("`\\` [x](b.md) `c`\n", [1]),
        ("<!-- [x](b.md)\n[x](b.md) -->\n[x](b.md) `<!--`\n[x](b.md)\n", [3, 4]),
        ("a ` b\n```\ncode\n```\n[x](b.md) ` c\n", [5]),
        ("a\u2028b\fc\r\n[x](b.md)\r\n", [2]),
        ("Write <!-- and \\<!-- there\n\n[x](b.md)\n", [3]),
        ("<!-->\n[x](b.md)\n<!-- `a\n\n[x](b.md) -->\n[x](b.md) and `c`\n<!--\n\n[x](b.md)\n", [2, 6]),
        ("<!-- [x](b.md)\n--!>\n[x](b.md) and <!-- [x](b.md) --!> [x](b.md)\n", [3, 3]),
        ("## The ` key\nuse [x](b.md) and `d`\n", [2]),
        ("> a `b\n> c` [x](b.md) `d`\n", [2]),
    ],
    ids=["span-over-lines", "span-ends-with-paragraph", "span-ends-with-item", "escaped", "backslash-in-span", "comment", "fence-between", "line-breaks", "lone-comment-marks", "comments-that-start-a-line", "other-comment-end", "heading-ends-block", "quoted-span"],
)
def test_a_link_is_found_outside_code_and_comments_on_its_line(text, lines):
    assert markdown.link_targets(text) == [(line, "b.md") for line in lines]


@pytest.mark.parametrize(
    "piece",
    ["[", "![", "]", "[a](", "](b", "](b(c)", "[a][", "`", "` `` ", "<h1", "<h1>", "<a id=", "<!--", "&amp", "_a ", "a_", "__", "\\", "> ", "- ", "x\n", "# x\n", "```\n", "[a]: b\n", '"', "#", " ", "{#", "{:", "\\`", "`x\n", "- ` ", "\n\n", "a", "<!-- ", "\n<!--", "-->", "> `", "> ```\n"],
)
@pytest.mark.parametrize("prefix", ["", "# ", "# {#"], ids=["prose", "heading", "explicit-id"])
def test_a_hostile_document_takes_linear_time(prefix, piece):
    text = prefix + piece * (LENGTH // len(piece))
    start = time.process_time()
    anchors(text)
    markdown.link_targets(text)
    assert time.process_time() - start < BUDGET
