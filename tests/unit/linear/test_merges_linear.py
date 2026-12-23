import contextlib

import pytest
import yaml

from quality import QualityError, uniqueyaml
from quality.architecture import contract
from quality.ignorefile import entry_lines
from quality.suppress import declaration
from quality.uniqueyaml import (
    Merged,
    composed,
    document,
    load_unique,
    load_yaml,
)
from tests.unit.linear.test_taint_linear import GROWTH_LIMIT
from tests.unit.test_shell_linear import lines_run

LEVELS = 4


def doubled(levels: int) -> bytes:
    lines = ["- &a0 {rule: x}", *(f"- &a{number} {{<<: [*a{number - 1}, *a{number - 1}]}}" for number in range(1, levels))]
    return "\n".join(lines).encode()


def entries(content: bytes) -> list:
    merged = Merged("a.yml")
    return [merged.entries(node) for node in yaml.compose(content, Loader=yaml.SafeLoader).value]


def refused(read):
    def call(content: bytes) -> None:
        with contextlib.suppress(QualityError):
            read(content)

    return call


READERS = {
    "load_yaml": load_yaml,
    "load_unique": load_unique,
    "waivers": entry_lines,
    "directives": refused(lambda content: declaration(content, None, 1)),
    "contract": refused(contract.parse),
}


@pytest.mark.parametrize("name", READERS)
def test_a_mapping_that_merges_the_one_before_twice_costs_one_mapping(name):
    read = READERS[name]
    small, large = doubled(LEVELS), doubled(4 * LEVELS)
    assert lines_run(lambda: read(large)) < GROWTH_LIMIT * lines_run(lambda: read(small))


@pytest.mark.parametrize(("read", "refusal"), [(load_yaml, yaml.YAMLError), (load_unique, yaml.YAMLError), (entries, QualityError)])
def test_merges_past_the_bound_are_refused(monkeypatch, read, refusal):
    content = b"- &a {b: 1, c: 2}\n- {<<: *a}\n- {<<: *a}\n"
    monkeypatch.setattr(uniqueyaml, "MERGED_PAIRS", 8)
    assert len(read(content)) == 3
    monkeypatch.setattr(uniqueyaml, "MERGED_PAIRS", 3)
    with pytest.raises(refusal, match="merge keys expand to more than 3 pairs"):
        read(content)


@pytest.mark.parametrize(("read", "refusal"), [(load_yaml, yaml.YAMLError), (load_unique, yaml.YAMLError), (entries, QualityError)])
@pytest.mark.parametrize(
    "content",
    [b"- &a {}\n- {<<: [*a, *a, *a, *a]}\n", b"&l\n- {<<: *l}\n- {<<: *l}\n- {<<: *l}\n"],
    ids=["one-mapping-again", "every-mapping-in-each"],
)
def test_a_named_mapping_counts_though_it_brings_nothing(monkeypatch, read, refusal, content):
    monkeypatch.setattr(uniqueyaml, "MERGED_PAIRS", 3)
    with pytest.raises(refusal, match="merge keys expand to more than 3 pairs"):
        read(content)


@pytest.mark.parametrize("content", [b"a: [", b"a: " + b"[" * 5000, b"a: !!int x\n---\n*b\n", b"\xff\x00"], ids=["open", "deep", "alias", "bytes"])
def test_a_text_that_does_not_parse_holds_no_document(content):
    assert (composed(content), document(content)) == ([], None)


def test_only_a_single_document_is_one():
    assert document(b"a: 1\n").value[0][1].value == "1"
    assert document(b"a: 1\n---\nb: 2\n") is None
    assert len(composed(b"a: 1\n---\nb: 2\n")) == 2


@pytest.mark.parametrize("read", [load_yaml, load_unique, entries])
def test_the_own_key_wins_then_the_mapping_named_first(read):
    content = b"- &a {k: 1, m: 1}\n- &b {k: 2, n: 2}\n- &c {<<: [*a, *b], m: 3}\n- {<<: *c, o: 4}\n"
    merged = [{key: value.value if isinstance(value, yaml.Node) else value for key, value in item.items()} for item in read(content)]
    assert [{key: int(value) for key, value in item.items()} for item in merged[2:]] == [{"k": 1, "n": 2, "m": 3}, {"k": 1, "n": 2, "m": 3, "o": 4}]


@pytest.mark.parametrize("read", [load_yaml, load_unique])
def test_equal_keys_written_differently_keep_the_last_value(read):
    assert read(b"- &a {1: a}\n- &b {1.0: b}\n- {<<: [*a, *b, *a]}\n- {<<: [*b, *a]}\n")[2:] == [{1: "a"}, {1: "b"}]


@pytest.mark.parametrize("read", [load_yaml, load_unique])
def test_a_merge_key_that_names_no_mapping_is_refused(read):
    with pytest.raises(yaml.YAMLError, match="expected a mapping for merging"):
        read(b"- {<<: 5}\n")
