import re

import pytest

from quality import QualityError
from quality.architecture import contract
from quality.bots.agents import switch
from quality.declared import conventions, defaults, limits, pinfile, ports
from quality.ignorefile import IGNORE_FILE
from quality.linearre import LONGEST
from quality.scanning import SCANNING_FILE
from quality.suppress import DECLARATION_FILE
from tests.unit.settings.support import BY_SNAPSHOT, LEGAL, READERS, STEPS, Held

LONG_NUMBER = b"0x" + b"f" * 5000
CLEAN = {
    contract.PATH: (b"javascript: {source: web, layers: [], forbidden: []}\n", lambda found: found["javascript"].source, "web"),
    conventions.PATH: (b"disabled: [convention.a]\n", set, {"convention.a"}),
    defaults.PATH: (b"strict:\n- {paths: ['*.py'], names: [APP_KEY]}\n", lambda found: [found[0].paths.match_file("a.py"), found[0].holds("APP_KEY"), found[0].holds("PORT")], [True, True, False]),
    switch.PATH: (b"open_secrets:\n- {name: token, reason: read by all}\n", lambda found: found.open_secrets, {"TOKEN": "read by all"}),
    limits.PATH: (b"check_seconds: 1800\n", int, 1800),
    pinfile.PATH: (b"sources:\n- {files: ['*.lock'], image: image}\nwaiver: keep\n", lambda found: (found.waiver.pattern, found.sources[0].files.match_file("a.lock")), ("keep", True)),
    ports.PATH: (b"sources: [meta/services.yml]\n", list, ["meta/services.yml"]),
    LEGAL: (b"vendored: [third]\n", dict, {"vendored": ["third"]}),
    SCANNING_FILE: (b"tools:\n  ruff: {enabled: false, reason: own copy}\n", lambda found: found.disabled("ruff"), "own copy"),
    DECLARATION_FILE: (
        b"directives:\n- {tool: own, spellings: [a], languages: [python], position: {first: 2, last: 0}}\n- {spellings: [b], position: trailing}\npragmas_allowed: [noqa]\n",
        lambda found: ([group["spellings"] for group in found["directives"]], found["pragmas_allowed"]),
        ([["a"], ["b"]], ["noqa"]),
    ),
    IGNORE_FILE: (b"- {rule: clean.clones, paths: [a.py], reason: why}\n", lambda found: found[0].public(), {"rule": "clean.clones", "paths": ["a.py"], "reason": "why"}),
}
KEYED = {
    contract.PATH: b"python:\n  %s\n",
    conventions.PATH: b"%s\n",
    defaults.PATH: b"strict:\n- %s\n",
    switch.PATH: b"open_secrets:\n- %s\n",
    limits.PATH: b"%s\n",
    pinfile.PATH: b"sources:\n- %s\n",
    ports.PATH: b"%s\n",
    LEGAL: b"%s\n",
    SCANNING_FILE: b"tools:\n  %s\n",
    DECLARATION_FILE: b"directives:\n- %s\n",
    IGNORE_FILE: b"- %s\n",
}
KEYS = {
    "a list": b"{? [a, b] : {enabled: true, reason: x}}",
    "a map": b"{? {a: b} : {enabled: true, reason: x}}",
    "null": b"{null: {enabled: true, reason: x}}",
    "a date": b"{2020-01-01: {enabled: true, reason: x}}",
    "a number": b"{5: {enabled: true, reason: x}}",
    "true": b"{true: {enabled: true, reason: x}}",
    "mixed types": b"{1: a, b: c, null: d, 2020-01-01: e}",
    "no such number": b"{!!int '': 1}",
    "no such truth": b"{!!bool perhaps: 1}",
    "no such time": b"{!!timestamp later: 1}",
}
WORDED = {
    contract.PATH: b"javascript: {source: %s, layers: [], forbidden: []}\n",
    conventions.PATH: b"disabled: [%s]\n",
    defaults.PATH: b"strict:\n- {paths: [%s]}\n",
    switch.PATH: b"open_secrets:\n- {name: %s, reason: x}\n",
    limits.PATH: b"check_seconds: %s\n",
    pinfile.PATH: b"sources:\n- {files: [a], image: a}\nwaiver: %s\n",
    ports.PATH: b"sources: [%s]\n",
    LEGAL: b"vendored: [%s]\n",
    SCANNING_FILE: b"tools:\n  ruff: {enabled: false, reason: %s}\n",
    DECLARATION_FILE: b"directives:\n- {tool: %s, spellings: [a]}\n",
    IGNORE_FILE: b"- {rule: clean.clones, reason: %s}\n",
}
NO_WORDS = {"a date": b"2020-01-01", "a number": b"5", "true": b"true", "a long number": LONG_NUMBER, "a zero character": b'"a\\0"'}
DEEP = {"alone": b"[" * 10_000 + b"]" * 10_000, "below a key": b"tools: " + b"[" * 10_000 + b"]" * 10_000, "a thousand": b"[" * 1000 + b"]" * 1000}
UNCOMPILED = [b"a{99999999999}", b"(" * 5000 + b")" * 5000, b"(?a)(?u)x", b"a" * (LONGEST + 1)]


def refusal(path: str, content: bytes) -> str:
    with pytest.raises(QualityError) as refused:
        READERS[path](content)
    return str(refused.value)


@pytest.mark.parametrize("path", READERS)
def test_a_clean_file_is_read(path):
    content, view, expected = CLEAN[path]
    assert view(READERS[path](content)) == expected


@pytest.mark.parametrize("path", READERS)
def test_a_key_of_5000_digits_is_refused_with_its_line(path):
    content = KEYED[path] % (b"{? " + LONG_NUMBER + b" : 1}")
    line = content[: content.index(LONG_NUMBER)].count(b"\n") + 1
    assert refusal(path, content).startswith(f"{path} line {line}: a number of {len(LONG_NUMBER)} characters")


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("path", READERS)
def test_a_key_that_is_no_text_is_refused_by_file(path, key):
    assert refusal(path, KEYED[path] % KEYS[key]).startswith(path)


@pytest.mark.parametrize("word", NO_WORDS)
@pytest.mark.parametrize("path", READERS)
def test_a_value_that_is_no_text_is_refused_by_file(path, word):
    assert refusal(path, WORDED[path] % NO_WORDS[word]).startswith(path)


@pytest.mark.parametrize("shape", DEEP)
@pytest.mark.parametrize("path", READERS)
def test_lists_nested_without_measure_are_refused_by_file(path, shape):
    assert refusal(path, DEEP[shape]).startswith(path)


@pytest.mark.parametrize(
    ("group", "key"),
    [
        (b"{spellings: [a], languages: [[python]]}", "directives[0] languages must be a list of"),
        (b"{spellings: [a], languages: [{python: 1}]}", "directives[0] languages must be a list of"),
        (b"{spellings: [a], languages: [python, 5]}", "directives[0] languages must be a list of"),
        (b"{1: a, b: c}", "directives[0] has unknown keys [1, 'b']"),
        (b"{spellings: [a], position: true}", "directives[0] position must be trailing or"),
        (b"{spellings: [a], position: first}", "directives[0] position must be trailing or"),
        (b"{spellings: [a], position: [trailing]}", "directives[0] position must be trailing or"),
        (b"{spellings: [a], position: {first: 1}}", "directives[0] position must be trailing or"),
        (b"{spellings: [a], position: {first: 1, last: x}}", "directives[0] position must be trailing or"),
    ],
)
def test_a_directive_nobody_can_read_is_refused_by_its_key(group, key):
    assert refusal(DECLARATION_FILE, b"directives:\n- " + group + b"\n").startswith(f"{DECLARATION_FILE}: {key}")


def test_a_position_may_hold_more_than_its_two_numbers():
    found = READERS[DECLARATION_FILE](b"directives:\n- {spellings: [a], position: {first: 5, last: 0, note: x}}\n")
    assert found["directives"][0]["position"] == {"first": 5, "last": 0, "note": "x"}


def test_the_text_that_is_no_value_of_its_tag_is_named_by_its_line():
    assert refusal(switch.PATH, b"# kept\nopen_secrets: !!bool perhaps\n") == f"{switch.PATH}: the text in line 2 does not fit its tag !!bool"


@pytest.mark.parametrize("tag", [b"map", b"set", b"omap", b"pairs", b"seq"])
@pytest.mark.parametrize("path", READERS)
def test_a_list_or_mapping_with_the_tag_of_another_kind_is_refused_by_file(path, tag):
    assert refusal(path, KEYED[path] % (b"!!" + tag + (b" {a: 1}" if tag == b"seq" else b" [a]"))).startswith(path)
    assert refusal(path, b"a: !!" + tag + (b" {a: 1}\n" if tag == b"seq" else b" [a]\n")).startswith(path)


@pytest.mark.parametrize(("key", "shown"), [("null", "null"), ("true", "true"), ("5", "5"), ("2020-01-01", '"2020-01-01"')])
def test_a_tool_name_that_is_no_text_is_shown_as_the_file_writes_it(key, shown):
    assert refusal(SCANNING_FILE, f"tools:\n  {key}: {{enabled: true, reason: x}}\n".encode()) == f"{SCANNING_FILE} tools: the name {shown} is no text; put it in quotes"


@pytest.mark.parametrize("held", ["irregular", "unchecked"])
@pytest.mark.parametrize("path", BY_SNAPSHOT)
def test_a_link_or_a_file_no_snapshot_holds_is_refused(path, held):
    snapshot = Held(path, CLEAN[path][0])
    setattr(snapshot, held, (path,))
    for read in BY_SNAPSHOT[path]:
        with pytest.raises(QualityError, match=f"^{path} must be a regular file under the size limit$"):
            read(snapshot)


@pytest.mark.parametrize("glob", ["!", "a\\", "[a-Z]*"])
def test_a_glob_nobody_can_read_is_refused_by_its_key(glob):
    content = f"sources:\n- {{files: ['*.lock', '{glob}'], image: a}}\n".encode()
    assert refusal(pinfile.PATH, content).endswith(f"sources[0].files holds the glob {glob!r}, which quality cannot read")


@pytest.mark.parametrize("glob", ["!", "a\\", "[a-Z]*"])
def test_a_glob_pathspec_never_gets_is_kept(glob):
    assert READERS[ports.PATH](f"sources: ['{glob}']\n".encode()) == [glob]
    assert READERS[SCANNING_FILE](f"paths: {{exclude: ['{glob}']}}\n".encode()).exclude == (glob,)


@pytest.mark.parametrize("regex", UNCOMPILED)
def test_a_waiver_no_reader_compiles_is_refused_by_its_key(regex):
    assert refusal(pinfile.PATH, b"sources:\n- {files: [a], image: a}\nwaiver: '" + regex + b"'\n").startswith(f"{pinfile.PATH}: waiver does not compile")


@pytest.mark.parametrize("regex", [b"(?=a)a", b"(?P<x>a)[^b]+[(]?(?P=x)", b"(a{40}){40}"])
def test_a_waiver_without_a_linear_match_is_refused_by_its_key(regex):
    assert refusal(pinfile.PATH, b"sources:\n- {files: [a], image: a}\nwaiver: '" + regex + b"'\n").startswith(f"{pinfile.PATH}: waiver has no linear-time match")


@pytest.mark.parametrize("regex", UNCOMPILED)
@pytest.mark.parametrize("place", [b"directives:\n- {spellings: ['%s']}\n", b"directives:\n- {spellings: [a], marker: '%s'}\n", b"pragmas_allowed: ['%s']\n"])
def test_a_comment_regex_no_reader_compiles_is_refused_by_its_key(place, regex):
    assert "holds a regex that does not compile" in refusal(DECLARATION_FILE, place % regex)


@pytest.mark.parametrize(
    ("path", "place"),
    [
        (pinfile.PATH, "sources:\n- {files: [a], image: a}\nwaiver: '%s'\n"),
        (DECLARATION_FILE, "directives:\n- {spellings: ['%s']}\n"),
        (DECLARATION_FILE, "directives:\n- {spellings: [a], marker: '%s'}\n"),
        (DECLARATION_FILE, "pragmas_allowed: ['%s']\n"),
    ],
)
def test_a_regex_over_the_step_cap_is_refused_before_anything_compiles_it(path, place, monkeypatch):
    regex = "[a-c]" * (STEPS + 1)
    given = []
    real = re._compiler.compile
    re.purge()
    monkeypatch.setattr(re._compiler, "compile", lambda pattern, flags: given.append(pattern) or real(pattern, flags))
    assert refusal(path, (place % regex).encode()).endswith(f"expands to more than {STEPS} steps")
    assert regex not in given


def test_a_directive_group_with_an_empty_tool_is_read_like_one_without_a_tool():
    (found,) = READERS[DECLARATION_FILE](b"directives:\n- {tool: , spellings: [a]}\n")["directives"]
    assert found["spellings"] == ["a"]


def test_a_comment_regex_nested_too_deep_for_the_matcher_is_refused_by_its_key():
    regex = b"(" * 330 + b"a" + b"b)*" * 330
    assert refusal(DECLARATION_FILE, b"pragmas_allowed: ['" + regex + b"']\n") == f"{DECLARATION_FILE}: pragmas_allowed holds a regex without a linear-time match: its groups nest too deep"


@pytest.mark.parametrize("kind", [b"int", b"float", b"bool", b"timestamp", b"str"])
@pytest.mark.parametrize("path", READERS)
def test_a_map_with_the_tag_of_a_text_or_number_is_refused_with_its_line(path, kind):
    content = b"# kept\na: !!" + kind + b" {=: x}\n"
    assert refusal(path, content) == f"{path} line 2: a mapping carries the tag !!{kind.decode()}, which only a text or a number may"


def test_a_character_in_two_escaped_halves_is_one():
    entry = b'- {rule: clean.clones, reason: "%s"}\n'
    assert READERS[IGNORE_FILE](entry % b"\\ud83d\\ude00")[0].reason == "\U0001f600"
    assert refusal(IGNORE_FILE, entry % b"\\ud83d").startswith(f"{IGNORE_FILE} line 1: a text holds a NUL character")
