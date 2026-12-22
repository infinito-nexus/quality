import pytest

from quality.generic.source.fallback import unhandled_empty
from quality.generic.source.markup import leaks, mixed_vendor_lists, without_tags


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (".a, ::-moz-selection { color: red; }", [1]),
        ("a { b: c }\n\n.a,\n:-ms-input-placeholder {\n  color: red;\n}\n", [3]),
        ("a::-moz-selection, b::-webkit-selection { x: y }", [1]),
        (".a { color: red; }\n::-moz-selection { color: red; }", []),
        ("a::-moz-selection, b::-moz-selection { color: {{ c }}; }", []),
        ("a::-webkit-scrollbar, a::-webkit-scrollbar-thumb { x: y }", []),
        (":is(.a, ::-moz-x) { x: y; }", []),
        ("@supports selector(::-moz-x), (a: b) { a { x: y } }", []),
        ("/* .a, ::-moz-x { */ .b { x: y }", []),
        ("{# .a, ::-moz-x { #}\n.b { x: y }", []),
        ("a { -webkit-hyphens: auto, none }", []),
        (".a, ::-moz-x", []),
        ("a { x: y } /* .a, ::-moz-x {", []),
    ],
    ids=["mixed", "second-rule", "two-vendors", "split", "same-vendor", "same-prefix", "is", "at-rule", "comment", "jinja-comment", "property", "no-rule", "unclosed-comment"],
)
def test_mixed_vendor_lists(text, expected):
    assert mixed_vendor_lists(text) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (":where(' ~ scope ~ ') .a {", True),
        (".a' if dark else '.b {", True),
        ("location ~ '^/static/' {", False),
        ("if ($uri ~ '^/a') { return 'x'; }", False),
        ("map: { '~^a' b; '~^c' d; }", False),
        ("[class~='a'] ~ [class~='b'] {", False),
        ("it's fine if you ask or else 'no'", False),
        ("a ~ b {", False),
        ("don't stop", False),
    ],
)
def test_leaks(line, expected):
    assert leaks(line) is expected


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"root: admin\n", [1]),
        (b"root: {{ admin }}\n", []),
        (b"{% if a %}b{% endif %}", []),
        (b"{# note #}", []),
        (b"#jinja2: variable_start_string: '[%'\n[% a %]\n", []),
        (b"dn: {SSHA}\n", [1]),
        (b"", [1]),
    ],
)
def test_without_tags(data, expected):
    assert without_tags(data) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('const base = clean(process.env.BASE || "");\nopen(`${base}/`);\n', [1]),
        ("let base: string = process.env.BASE ?? '';\n", [1]),
        ('a();\nconst base =\n  process.env.A || process.env.B || ""; // note\n', [2]),
        ('const base = process.env.BASE || "";\nif (!base) throw new Error();\n', []),
        ('const base = process.env.BASE || "";\nexpect(\n  base,\n  "set it",\n).toBeTruthy();\n', []),
        ('const base = process.env.BASE || "";\nconst url = base ? a : b;\n', []),
        ('const base = process.env.BASE || "";\nconst url = base?.trim();\n', [1]),
        ('const base = process.env.BASE || "";\nconst url = event.base === 1;\n', [1]),
        ('const base = JSON.parse(quoted(process.env.BASE || "") || "{}");\n', []),
        ('const on = (process.env.ON || "").toLowerCase() === "true";\n', []),
        ('const names = (process.env.NAMES || "").split(",").filter(Boolean);\n', []),
        ('const base = process.env.BASE || "http://localhost";\n', []),
        ('const base = settings.base || "";\n', []),
        ('export const base = process.env.BASE || "";\n', []),
    ],
    ids=["unhandled", "typed", "next-line", "guard", "expect", "ternary", "optional-chain", "other-owner", "second-fallback", "compared", "filtered", "real-fallback", "no-env", "export"],
)
def test_unhandled_empty(text, expected):
    assert unhandled_empty(text) == expected
