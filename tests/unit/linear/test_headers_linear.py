from types import SimpleNamespace

import pytest
import yaml

from quality.legal.checks import known_ids, license_declared
from quality.legal.headers import spdx_headers
from quality.legal.spdx import agrees, allowed
from tests.unit.deep.support import RULES, bound_of, snapshot_of
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

TAG = "SPDX-License-Identifier:"
DECLARED = next(rule for rule in yaml.safe_load((RULES / "legal.yml").read_text(encoding="utf-8")) if rule["id"] == "legal.license-declared")
SETTINGS = DECLARED["enforcer"]["any"]
TOP = SETTINGS["header_bytes"]
FILLED = b"x\n" * TOP
HEADERS = tuple(SETTINGS[name] for name in ("header", "header_bytes", "listing"))


LICENCE = {"LICENSE": "Permission is hereby granted, free of charge, to any person obtaining a copy\n"}


def read(root, data: bytes, path: str, kind: str) -> list:
    """
    Args:
        root: Scratch directory.
        data: Content of the file.
        path: The file.
        kind: Its kind.

    Returns:
        Its SPDX headers under the settings of the rule.
    """
    snapshot = snapshot_of(root, {path: ""})
    (root / path).write_bytes(data)
    found = spdx_headers(bound_of(DECLARED["id"], "builtin", {path: kind}), snapshot, path, HEADERS)
    assert [own for _line, _expression, own in found[1:]] == [False] * len(found[1:])
    return [(line, expression) for line, expression, _own in found]


def judge_of(root, path: str, kind: str):
    """
    Args:
        root: Scratch directory.
        path: The file.
        kind: Its kind.

    Returns:
        A call that takes the content of the file and reads its headers,
        without the time the disk takes.
    """
    snapshot = snapshot_of(root, {path: ""})
    bound = bound_of(DECLARED["id"], "builtin", {path: kind})
    return lambda data: spdx_headers(bound, SimpleNamespace(data=lambda _path: data, kind_map=snapshot.kind_map), path, HEADERS)


def read_text(root, data: bytes) -> list:
    return read(root, data, "a.txt", "text")


@pytest.mark.parametrize(
    ("line", "expression"),
    [
        (f"# {TAG} ISC", "ISC"),
        (f"<!-- {TAG} ISC -->", "ISC"),
        (f"<!--{TAG} ISC-->", "ISC"),
        (f"[//]: # ({TAG} ISC)", "ISC"),
        (f"Its licence is free ({TAG} (ISC OR MIT)).", "(ISC OR MIT)"),
        (f" * {TAG} ISC.", "ISC"),
        (f'"use strict";/*! {TAG} ISC */var a="b";', "ISC"),
        (f"/*! a | (c) b | {TAG} (ISC AND MIT) */", "(ISC AND MIT)"),
        (f"/* don't | {TAG} ISC | it's b */", "ISC"),
        (f'"""{TAG} ISC"""', "ISC"),
        (f'" {TAG} ISC', "ISC"),
        (f"' {TAG} ISC", "ISC"),
        (f"{TAG} ISC\r", "ISC"),
        (f"# {TAG} ISC, GPL-3.0-only", "ISC , GPL-3"),
        (f"# {TAG} ISC\xa0AND GPL-3.0-only", "ISC \xa0AND GPL-3"),
        (f"# {TAG} ISC, and GPL-3.0-only", "ISC , and GPL-3"),
        (f"# {TAG} ISC, LicenseRef-b", "ISC , LicenseRef-"),
        (f"# {TAG} ISC/GPLv3", "ISC /GPLv3"),
        (f"# {TAG} ISC, CC-BY-NC-4.0", "ISC , CC-BY-NC-4"),
        (f"# {TAG} ISC, b, C-3.0, b", "ISC , b, C-3"),
        (f"# {TAG} ISC, (b OR C-3.0)", "ISC , (b OR C-3"),
        (f"/*! {TAG} ISC | 2024 b */", "ISC"),
        (f"/*! {TAG} ISC | b-11.0.5 */", "ISC"),
        (f'text = "# {TAG} ISC"', None),
        (f'text = "Taken from b, {TAG} ISC"', None),
        (f"check('{TAG} ISC', b)", None),
        (f'    f"// {TAG} ISC\\n"', None),
        (f'text = "a\\n# {TAG} ISC\\nb"', None),
        (f"Put `{TAG} ISC` on top.", None),
        (f"Put ``{TAG} ISC`` on top.", None),
        (f"Each file starts with an {TAG} line.", None),
        (f"header = /{TAG} (.*)/", None),
    ],
    ids=[
        "hash",
        "markup",
        "tight-markup",
        "link-label",
        "parentheses",
        "sentence",
        "minified",
        "banner",
        "apostrophes",
        "docstring",
        "vim",
        "basic",
        "crlf",
        "comma",
        "wide-blank",
        "small-operator",
        "own-licence-text",
        "short-id",
        "long-id",
        "third-in-a-list",
        "choice-in-a-list",
        "banner-goes-on",
        "banner-names-its-version",
        "string",
        "string-with-words",
        "argument",
        "prefixed-string",
        "written-break",
        "code-span",
        "double-backticks",
        "prose",
        "pattern",
    ],
)
def test_a_header_below_the_top_counts_unless_the_file_only_stores_it(tmp_path, line, expression):
    row = FILLED.count(b"\n") + 1
    assert read_text(tmp_path, FILLED + line.encode() + b"\n") == ([] if expression is None else [(row, expression)])


def test_the_first_tag_of_the_top_counts_wherever_it_stands(tmp_path):
    assert read_text(tmp_path, f'text = "{TAG} ISC"\n'.encode()) == [(1, "ISC")]


LINE = f"# {TAG} ISC\n"
MARK = "\ufeff"


@pytest.mark.parametrize(
    ("path", "kind", "text", "rows"),
    [
        ("a.py", "python", f'TEXT = """\\\n{LINE}"""\n', []),
        ("a.py", "python", f'{MARK}TEXT = f"""\n{LINE}{{1}}"""\n', []),
        ("a.py", "python", f'def f():\n    """Copied.\n\n    {LINE}    """\n', [4]),
        ("a.py", "python", f'A = """\n"""\n{LINE}B = """\n"""\n', [3]),
        ("a.py", "python", f'A = """\n{LINE}"""\n(\n', []),
        ("a.ts", "typescript", f"const a = `\n{LINE}`;\n", []),
        ("a.go", "go", f"// a `b\nvar a = `\n{LINE}`\n{LINE}", [5]),
        ("a.js", "javascript", f"const a = /`/;\n// {LINE}const b = /`/;\n", [2]),
        ("a.js", "javascript", f"/**\n * Wants `{TAG} ISC`.\n */\n", []),
        ("a.go", "go", f"var a = `\\`\n// {LINE}var b = ` `\n", [2]),
        ("a.go", "go", f"var a = `\\`\nvar b = `\n// {LINE}`\n", []),
        ("a.java", "java", f'var a = """\n    say "b\n{LINE}""";\n// {LINE}', [5]),
        ("a.java", "java", f'var a = """\n    a \\""" b\n{LINE}""";\n// {LINE}', [5]),
        ("a.kt", "kotlin", f'val a = """\n{LINE}"""\n// {LINE}', [4]),
        ("a.cs", "csharp", f'var a = @"""";\n// {LINE}var b = @"""a\n{LINE}""";\n', [2]),
        ("a.rs", "rust", f'let a = r#"""#;\n// {LINE}let b = r##"\n"{LINE}"##;\nlet c = "\n{LINE}";\n', [2]),
        ("a.rs", "rust", f'const A: &\'static str = r#"\n// {LINE}"#;\n// {LINE}', [4]),
        ("a.rs", "rust", f'const A: &\'static str = "\nb\n";\n// {LINE}const B: char = \'"\';\n', [4]),
        ("d.js", "javascript", f"get(url(`/a/${{b(c)}}`));\n// {LINE}get(url(`/b`));\n", [2]),
        ("a.c", "c", f'a("""b");\n// {LINE}a("""b");\n', [2]),
        ("c.js", "javascript", f"if (/{TAG} GPL-3.0-only/.test(a)) b();\n", []),
        ("a.js", "javascript", f'/*! {TAG} ISC */a=b.replace(/"/g,"x");/*! {TAG} ISC */c=d.replace(/"/g,"y");\n', [1]),
        ("b.js", "javascript", f'a=b.replace(/"/g,1);/*! {TAG} ISC */c=d.replace(/"/g,2);\n', [1]),
        ("a.md", "markdown", f"```sh\n{LINE}```\n{LINE}", [4]),
        ("a.md", "markdown", f"1. Add it:\n\n    ```sh\n    {LINE}    ```\n{LINE}", [6]),
        ("a.md", "markdown", f"- ~~~\n  {LINE}  ~~~\n{LINE}", [4]),
        ("a.md", "markdown", f"> ```\n> {LINE}> ```\n{LINE}", [4]),
        ("a.md", "markdown", f"```markdown\n1. Add it:\n\n    ```sh\n    make\n    ```\n```\n{LINE}```\n{LINE}```\n", [8]),
        ("a.md", "markdown", f"Add it:\n\n    {LINE}\n{LINE}", [5]),
        ("a.md", "markdown", f"<!--\n    {LINE}-->\n", [2]),
        ("a.mdx", "mdx", f"{{/*\n    {LINE}*/}}\n<B>\n    {{/* {TAG} ISC */}}\n</B>\n", [2, 5]),
        ("a.md", "markdown", f"Start with `//\n{TAG} ISC` please.\n{LINE}", [3]),
        ("a.md", "markdown", f'The "licence\nheader" is `{TAG} ISC` there.\n{LINE}', [3]),
        ("a.md", "markdown", f"```npm install```\n{LINE}", [2]),
        ("a.sh", "shell", f"a='\n'\n{LINE}", [3]),
    ],
    ids=[
        "value",
        "formatted-value",
        "docstring",
        "between-values",
        "broken-code",
        "template",
        "raw-string",
        "pattern",
        "code-span",
        "raw-string-ends-in-a-backslash",
        "raw-string-behind-a-backslash",
        "text-block",
        "text-block-with-a-backslash",
        "raw-text-block",
        "verbatim-string",
        "strings-between-number-signs",
        "string-behind-a-lifetime",
        "header-behind-a-lifetime",
        "template-in-a-call",
        "strings-side-by-side",
        "pattern-of-a-header",
        "patterns-with-a-quote",
        "comment-between-patterns-with-a-quote",
        "fence",
        "fence-in-a-list",
        "fence-behind-a-list-mark",
        "fence-in-a-quote",
        "fence-in-a-fence",
        "indented-code",
        "indented-comment",
        "component",
        "code-span-over-two-lines",
        "code-span-behind-a-quotation",
        "code-span-of-three",
        "shell",
    ],
)
def test_a_text_the_file_stores_licenses_nothing(tmp_path, path, kind, text, rows):
    data = MARK * text.startswith(MARK) + "\n" * TOP + text.removeprefix(MARK)
    assert read(tmp_path, data.encode(), path, kind) == [(TOP + row, "ISC") for row in rows]


def test_a_line_names_each_licence_once(tmp_path):
    assert read_text(tmp_path, f"/*! {TAG} ISC */a;/*! {TAG} ISC */b;/*! {TAG} MIT */".encode()) == [(1, "ISC"), (1, "MIT")]


@pytest.mark.parametrize(
    ("path", "rows"),
    [
        ("a.py", [2]),
        ("third_party/a.py", [2]),
        ("NOTICES/a.py", [2]),
        ("NOTICE_board.py", [2]),
        ("src/license.py", [2]),
        ("NOTICE.md", []),
        ("Notice.txt", []),
        ("docs/ThirdPartyNotices.html", []),
        ("dist/main.js.LICENSE.txt", []),
        ("THIRD-PARTY-LICENSES.md", []),
        ("LICENSE-APACHE-2.0", []),
        ("COPYING.LESSER", []),
        ("debian/copyright", []),
        ("ACKNOWLEDGEMENTS.md", []),
        ("LICENSES.chromium.html", []),
        ("licenses/b/c.txt", []),
        ("src/licenses/a.py", [2]),
        ("LICENSES/MIT.txt", []),
        ("logo.png.license", []),
        ("fix.patch", []),
    ],
)
def test_a_notice_may_name_the_licences_of_others(tmp_path, path, rows):
    snapshot = snapshot_of(tmp_path, LICENCE | {path: f"{TAG} MIT\n{TAG} GPL-3.0-only\n"})
    bound = bound_of(DECLARED["id"], "builtin", {path: "text"})
    assert [hit.line for hit in license_declared(bound, snapshot, {})] == rows


def test_a_binary_file_has_the_header_of_its_top_alone(tmp_path):
    head = f"# {TAG} MIT\n".encode()
    assert read_text(tmp_path, head + FILLED + b"\0" + head) == [(1, "MIT")]
    assert read_text(tmp_path, b"\0" + head) == []
    assert read_text(tmp_path, (f"{TAG} MIT\n{TAG} ISC\n").encode("utf-16")) == [(1, "MIT"), (2, "ISC")]


@pytest.mark.parametrize(
    ("expression", "allow", "own", "part"),
    [
        ("MIT", None, True, True),
        ("ISC", {"ISC"}, False, True),
        ("ISC", {"MIT"}, False, False),
        ("ISC", None, False, None),
        ("MIT AND ISC", {"ISC"}, True, True),
        ("MIT AND ISC", {"MIT"}, False, False),
        ("MIT AND ISC", None, None, None),
        ("MIT OR ISC", None, True, True),
        ("MIT ISC", {"ISC"}, None, None),
        ("MIT AND " + "(" * 100_000, {"MIT"}, None, None),
        ("mit and isc", {"ISC"}, True, True),
        ("MIT License", None, True, True),
        ("The MIT Licence", None, True, True),
        ("MIT - see LICENSE", {"ISC"}, None, None),
        ("GPL-3.0-only AND", {"ISC"}, False, None),
        ("MIT WITH", {"ISC"}, None, None),
        ("MIT WITH OR", {"ISC"}, None, None),
        ("MIT WITH b-exception", {"ISC"}, True, True),
    ],
    ids=[
        "own",
        "allowed-only",
        "refused-only",
        "no-allowlist-for-it",
        "both-allowed",
        "one-refused",
        "no-allowlist",
        "choice",
        "no-operator",
        "deep",
        "any-case",
        "spoken",
        "spoken-in-full",
        "words-behind",
        "foreign-and-broken",
        "no-exception",
        "operator-for-an-exception",
        "exception",
    ],
)
def test_an_expression_agrees_undecided_or_not(expression, allow, own, part):
    known = known_ids(["MIT"], allow)
    assert (agrees(expression, True, known), agrees(expression, False, known)) == (own, part)


@pytest.mark.parametrize(
    ("path", "kind", "part"),
    [
        ("a.txt", "text", f"# {TAG} MIT\n"),
        ("a.txt", "text", f"'{TAG} MIT' "),
        ("a.txt", "text", f'"{TAG} MIT \\'),
        ("a.js", "javascript", f"/*{TAG} MIT*/`"),
        ("a.js", "javascript", f"`{TAG} MIT\\"),
        ("a.py", "python", f'A = """{TAG} MIT"""\n'),
        ("a.md", "markdown", f"```\n{TAG} MIT\n"),
        ("a.txt", "text", f"{TAG} MIT" + ")" * 50),
        ("a.go", "go", f"`{TAG} MIT\\`\"\"\""),
        ("a.md", "markdown", f"> - ```\n    {TAG} MIT ``"),
        ("a.rs", "rust", f'r#"{TAG} MIT'),
        ("a.cs", "csharp", f'@"""{TAG} MIT" '),
        ("a.java", "java", f'"""{TAG} MIT\\'),
        ("a.kt", "kotlin", f'"" "{TAG} MIT'),
        ("a.java", "java", f'{TAG} MIT\\"""\n'),
        ("a.rs", "rust", f'{TAG} MIT\\"\n'),
        ("a.rs", "rust", f"{TAG} MIT &'a "),
        ("a.js", "javascript", f"url( `{TAG} MIT\n"),
        ("a.md", "markdown", f"`{TAG} MIT ``\n"),
    ],
    ids=[
        "lines",
        "strings",
        "open-strings",
        "comments",
        "open-templates",
        "values",
        "fences",
        "parentheses",
        "raw-strings",
        "nested-fences",
        "strings-between-number-signs",
        "verbatim-strings",
        "text-blocks",
        "raw-text-blocks",
        "open-text-blocks",
        "open-strings-over-lines",
        "lifetimes",
        "calls",
        "code-spans",
    ],
)
def test_headers_are_found_in_linear_time(tmp_path, path, kind, part):
    assert min(slowdowns(judge_of(tmp_path, path, kind), 2_000, lambda size: FILLED + part.encode() * size)) < SLOWDOWN_LIMIT


@pytest.mark.parametrize("behind", ["\xa0", " ", ", ", "a-", "\xa0,", "a, ", "(", "(a or ", "and "])
def test_what_stands_behind_a_header_is_read_in_linear_time(tmp_path, behind):
    assert min(slowdowns(judge_of(tmp_path, "a.txt", "text"), 5_000, lambda size: f"{TAG} MIT, {behind * size}".encode())) < SLOWDOWN_LIMIT


@pytest.mark.parametrize("operator", ["AND", "OR"])
def test_an_expression_is_judged_in_linear_time(operator):
    assert min(slowdowns(lambda text: allowed(text, {"MIT"}), 2_000, lambda size: f"MIT {operator} " * size + "MIT")) < SLOWDOWN_LIMIT
