import pytest
import yaml

from quality import QualityError
from quality.adapters.actionlint import runner_labels
from quality.adapters.builtin import yaml_error
from quality.adapters.yamlkeys import repeated_rows
from quality.adapters.yamlshell import shell_texts
from quality.architecture import contract
from quality.bots.automerge import files
from quality.embedded.yamlscripts import script_nodes
from quality.fixturecopy import yaml_strings
from quality.generic import workflows
from quality.generic.source.make.calls import workflow_steps
from quality.generic.source.tasks import tasks
from quality.ignorefile import merged_entries
from quality.ignorefile import parse as parse_ignored
from quality.scanning import parse as parse_scanning
from quality.suppress import declaration
from quality.uniqueyaml import (
    by_either,
    composed,
    document,
    load_unique,
    load_yaml,
    roots_of,
)
from quality.version.pinrules import built_images
from quality.yamltree import (
    DEEPEST,
    TAG_CHARACTERS,
    YAML_LOADER,
    TooLarge,
    height,
    oversize,
)
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

LINE_SEPARATOR = "\u2028".encode()
ONLY_THE_PYTHON_READER = b"# " + b"-" * DEEPEST + b"\na:\n  command: |\n    \techo\n"
ONLY_THE_FAST_READER = b"x: 1\t# why\nservices:\n  web: {build: ., image: web}\ncommand: make\ta\n"
SHAPES = {
    "sequences": lambda levels: b"[" * levels + b"]" * levels,
    "mappings": lambda levels: b"{a: " * levels + b"1" + b"}" * levels,
    "pairs in sequences": lambda levels: b"[a: " * (levels // 2) + b"1" + b"]" * (levels // 2),
    "dashes": lambda levels: b"- " * levels + b"1\n",
    "question marks": lambda levels: b"? " * levels + b"1\n",
    "indented keys": lambda levels: b"\n".join(b" " * level + b"a:" for level in range(levels)),
    "keys behind another line break": lambda levels: LINE_SEPARATOR.join(b" " * level + b"a:" for level in range(levels)),
    "sequences at their key": lambda levels: b"\n".join(b"  " * level + b"- a:" for level in range(levels // 2)),
    "wide characters": lambda levels: ("- " * levels + "1\n").encode("utf-16"),
}
HOSTILE = {
    "deep": b"[" * 200_000,
    "no such character": b'x: "\\U00110000"\n',
    "open": b"a: [",
}
CYCLE = b"a: &a [*a]\n"
READERS = {
    "ignore entries": merged_entries,
    "images": built_images,
    "job steps": workflow_steps,
    "labels": lambda data: runner_labels(Held(data)),
    "repeated keys": repeated_rows,
    "script keys": lambda data: script_nodes(data, True),
    "shell texts": shell_texts,
    "strings": yaml_strings,
    "tasks": tasks,
}
SETTINGS = {
    "contract": contract.parse,
    "directives": lambda data: declaration(data, None, 1),
    "ignore file": lambda data: parse_ignored(data, None),
    "scanning": parse_scanning,
}


class Held:
    """
    Args:
        content: What the snapshot holds for its only file.
    """

    def __init__(self, content: bytes):
        self.files = {".github/actionlint.yaml": None}
        self.content = content

    def data(self, _path: str) -> bytes:
        return self.content


@pytest.mark.parametrize("loader", [YAML_LOADER, yaml.SafeLoader], ids=["fast", "python"])
@pytest.mark.parametrize("shape", SHAPES)
def test_a_hundred_levels_are_read_and_more_are_refused(shape, loader):
    build = SHAPES[shape]
    assert len(roots_of(build(DEEPEST), loader)) == 1
    with pytest.raises(TooLarge):
        roots_of(build(DEEPEST + 2), loader)


def chained(levels: int) -> bytes:
    """
    Args:
        levels: Sequences, each holding an alias of the one before.

    Returns:
        A mapping of them, its text two levels deep.
    """
    lines = [f"a{row}: &a{row} [*a{row - 1}]\n" for row in range(1, levels)]
    return "".join(["a0: &a0 [x]\n", *lines]).encode()


@pytest.mark.parametrize("loader", [YAML_LOADER, yaml.SafeLoader], ids=["fast", "python"])
def test_aliases_nest_like_what_they_name(loader):
    assert len(roots_of(chained(DEEPEST - 1), loader)) == 1
    with pytest.raises(TooLarge, match="aliases"):
        roots_of(chained(DEEPEST), loader)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le", "utf-16-be"])
@pytest.mark.parametrize("loader", [YAML_LOADER, yaml.SafeLoader], ids=["fast", "python"])
def test_tags_are_read_up_to_the_most_characters_and_more_are_refused(loader, encoding):
    tagged = TAG_CHARACTERS // 1_000
    start = "\ufeff%TAG !a! " + "x" * 999 + "\n---\n"
    assert len(roots_of((start + "- !a!b c\n" * tagged).encode(encoding), loader)) == 1
    with pytest.raises(TooLarge, match="tags"):
        roots_of((start + "- !a!b c\n" * (tagged + 1)).encode(encoding), loader)


@pytest.mark.parametrize("text", ["- !!str a\n" * 250_000, "- !" + "x" * TAG_CHARACTERS + " a\n"], ids=["many", "one-long"])
def test_the_limit_for_tags_also_holds_where_the_text_declares_none(text):
    assert "tags" in oversize(text)


@pytest.mark.parametrize("tag", ["int", "bool", "timestamp"])
def test_a_mapping_under_the_tag_of_a_number_is_no_valid_yaml(tag):
    with pytest.raises(yaml.YAMLError):
        load_yaml(f"x: !!{tag} {{=: ''}}\n")


@pytest.mark.parametrize("name", READERS)
def test_a_long_chain_of_aliases_stops_no_reader(name):
    READERS[name](chained(20 * DEEPEST))


def test_a_hundred_levels_are_read_beside_an_ampersand():
    assert len(roots_of(b"# R&D\n" + SHAPES["mappings"](DEEPEST), yaml.SafeLoader)) == 1


@pytest.mark.parametrize("loader", [YAML_LOADER, yaml.SafeLoader], ids=["fast", "python"])
@pytest.mark.parametrize("content", [CYCLE, b"&a {k: {<<: *a}}\n", b"? &a [*a]\n: 1\n", b"x: &x [y]\nb: &b [*x, [*b]]\n"], ids=["sequence", "merge", "key", "deeper"])
def test_an_alias_of_a_node_that_holds_it_is_no_valid_yaml(content, loader):
    with pytest.raises(yaml.YAMLError, match="holds it"):
        roots_of(content, loader)


@pytest.mark.parametrize("name", READERS)
def test_a_cycle_is_a_finding_and_stops_no_reader(name):
    assert list(READERS[name](CYCLE)) == []
    assert yaml_error(CYCLE)[0]


def test_text_only_one_reader_takes_is_read_by_that_one():
    assert len(roots_of(ONLY_THE_PYTHON_READER, yaml.SafeLoader)) == 1
    assert [key for _labels, key, _node in script_nodes(ONLY_THE_PYTHON_READER, True)] == ["command"]
    with pytest.raises(yaml.scanner.ScannerError):
        roots_of(ONLY_THE_PYTHON_READER, YAML_LOADER)
    assert workflows.quick_document(ONLY_THE_PYTHON_READER).tag == document(ONLY_THE_PYTHON_READER).tag


def test_text_only_the_fast_reader_takes_is_read_like_any_other():
    blanks = ONLY_THE_FAST_READER.replace(b"1\t#", b"1 #")
    with pytest.raises(yaml.scanner.ScannerError):
        roots_of(ONLY_THE_FAST_READER, yaml.SafeLoader)
    assert not yaml_error(ONLY_THE_FAST_READER)[0]
    assert load_yaml(ONLY_THE_FAST_READER) == load_yaml(blanks) == load_unique(blanks)
    assert {name for name, _tag, _digest in built_images(ONLY_THE_FAST_READER)} == {"web"}
    assert [node.value for _labels, _key, node in script_nodes(ONLY_THE_FAST_READER, True)] == ["make\ta"]
    assert document(ONLY_THE_FAST_READER) is not None
    assert len(merged_entries(b"- rule: a\t# b\n")) == 1


@pytest.mark.parametrize(
    ("refusal", "expected"),
    [(RecursionError(), TooLarge), (yaml.constructor.ConstructorError(), yaml.constructor.ConstructorError)],
    ids=["too deep", "no document"],
)
def test_a_text_one_reader_takes_is_asked_of_no_other(refusal, expected):
    asked = []

    def read(_text, loader):
        asked.append(loader)
        raise refusal

    with pytest.raises(expected):
        by_either(read, b"a: 1\n", (yaml.SafeLoader, YAML_LOADER))
    assert asked == [yaml.SafeLoader]


def test_many_brackets_side_by_side_are_not_deep():
    assert oversize(b"[" + b"[1], " * 10 * DEEPEST + b"]") is None


@pytest.mark.parametrize("content", HOSTILE.values(), ids=HOSTILE)
@pytest.mark.parametrize("name", READERS)
def test_a_file_no_reader_takes_holds_nothing(name, content):
    assert list(READERS[name](content)) == []
    assert (composed(content), document(content), workflows.quick_document(content)) == ([], None, None)
    assert (files.composed(content), workflows.composed(content)) == (None, None)


@pytest.mark.parametrize("content", [*HOSTILE.values(), b"x: 2026-13-45\n"], ids=[*HOSTILE, "no such date"])
@pytest.mark.parametrize("name", SETTINGS)
def test_a_settings_file_no_reader_takes_is_refused_by_name(name, content):
    with pytest.raises(QualityError):
        SETTINGS[name](content)


@pytest.mark.parametrize("read", [load_yaml, load_unique])
def test_an_impossible_date_is_no_valid_yaml(read):
    with pytest.raises(yaml.YAMLError, match="ValueError"):
        read(b"x: 2026-13-45\n")


@pytest.mark.parametrize("content", HOSTILE.values(), ids=HOSTILE)
def test_a_file_no_reader_takes_is_a_finding(content):
    assert yaml_error(content)[0]


@pytest.mark.parametrize(("value", "cancels"), [("true", True), ('"["', True), ("${{ github.ref }}", True), ("false", False), ("False", False)])
def test_a_workflow_cancels_unless_it_says_false(value, cancels):
    root = workflows.composed(f"concurrency:\n  group: a\n  cancel-in-progress: {value}\n".encode())
    assert workflows.cancels(root) is cancels


def test_a_job_and_its_aliases_share_what_was_read():
    jobs = workflows.jobs_of(workflows.composed(b"jobs:\n  a: &a {runs-on: x}\n  b: *a\n  c: 5\n"))
    assert set(jobs) == {"a", "b"}
    assert jobs["a"] is jobs["b"]


@pytest.mark.parametrize("shape", ["sequences", "dashes"])
def test_the_depth_is_counted_in_linear_time(shape):
    def beside(size: int) -> bytes:
        return b"\n".join(b"- " + SHAPES[shape](DEEPEST // 2).strip() for _ in range(size))

    assert min(slowdowns(oversize, 20, beside)) < SLOWDOWN_LIMIT


def test_a_chain_of_aliases_is_measured_in_linear_time():
    def chain(size: int) -> list:
        return list(yaml.compose_all(chained(size), Loader=yaml.SafeLoader))

    assert min(slowdowns(height, 500, chain)) < SLOWDOWN_LIMIT
