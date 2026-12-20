import ast

import pytest
import yaml

from quality.embedded import program, recipes, workflow, yamlscripts
from tests.unit.test_pytaint_memo import Counting, analyzer

SIZE = 300


class Visits(list):
    visits = 0

    def __iter__(self):
        for entry in super().__iter__():
            Visits.visits += 1
            yield entry


class Spans(str):
    spans = 0

    def count(self, sub, *span):
        Spans.spans += len(self[slice(*span, None)])
        return super().count(sub, *span)


def test_aliased_sequence_items_read_their_mapping_once(monkeypatch):
    keys = "".join(f"  k{number}: v\n" for number in range(SIZE))
    data = ("base: &a\n" + keys + "items:\n" + "  - *a\n" * SIZE).encode()
    total = {"keys": 0}
    original = workflow.mapping_items

    def counting(node):
        found = original(node)
        total["keys"] += len(found)
        return found

    monkeypatch.setattr(workflow, "mapping_items", counting)
    monkeypatch.setattr(yamlscripts, "mapping_items", counting)
    yamlscripts.script_nodes(data, keyed=False)
    assert total["keys"] <= 4 * (SIZE + SIZE)


def test_script_values_are_recorded_without_scanning_the_found_list():
    data = ("steps:\n" + "  - run: a\n" * SIZE).encode()
    root = next(yaml.compose_all(data, Loader=yaml.SafeLoader))
    found = Visits()
    Visits.visits = 0
    yamlscripts.walk_scripts(root, (), set(), found, False)
    assert len(found) == SIZE
    assert Visits.visits <= 2 * SIZE


def test_a_script_node_under_two_keys_is_recorded_once():
    data = b"a: &s echo\nb:\n  run: *s\nc:\n  run: *s\n"
    found = yamlscripts.script_nodes(data, keyed=False)
    assert [entry[0] for entry in found] == [("b", "run")]


class Strips(str):
    strips = 0

    def strip(self, *chars):
        Strips.strips += 1
        return super().strip(*chars)


class Dockerfile(str):
    def split(self, *args):
        return [Strips(line) for line in super().split(*args)]


def test_unterminated_heredocs_with_distinct_names_strip_each_line_once():
    Strips.strips = 0
    text = Dockerfile("FROM a\n" + "".join(f"RUN cat <<d{number}\n" for number in range(SIZE)))
    runs = recipes.run_bodies(text)
    assert len(runs) == SIZE
    assert Strips.strips <= 4 * SIZE


def test_an_unterminated_heredoc_repeated_is_scanned_for_once():
    Strips.strips = 0
    runs = recipes.run_bodies(Dockerfile("FROM a\n" + "RUN cat <<X\n" * SIZE))
    assert len(runs) == SIZE
    assert Strips.strips <= 4 * SIZE


def test_a_terminator_found_after_a_miss_is_still_found():
    text = "RUN cat <<A\nRUN cat <<B\nb\nB\nRUN cat <<A\n"
    assert recipes.run_bodies(text) == [(1, " cat <<A"), (2, "b"), (5, " cat <<A")]


def test_javascript_calls_find_their_line_without_counting_from_the_start():
    text = Spans("".join(f"execa('sh', ['-c', 'echo {number}'])\n" for number in range(SIZE)))
    Spans.spans = 0
    found = program.javascript_bodies(text)
    assert [row[0] for row in found] == list(range(1, SIZE + 1))
    assert Spans.spans <= 10 * len(text)


def test_javascript_line_numbers_follow_the_newlines():
    text = "a\n\nexec('sh -c \"echo 1\"')\nexeca('sh', ['-c', 'echo 2'])\n"
    assert program.javascript_bodies(text) == [(4, "sh", 1), (3, "sh", 1)]


def nested_list(depth: int) -> ast.expr:
    source = "x"
    for _ in range(depth):
        source = f"[[i for i in y], *{source}]"
    return ast.parse(source, mode="eval").body


def nested_dict(depth: int) -> ast.expr:
    source = "x"
    for _ in range(depth):
        source = f"{{'k': [i for i in y], **{source}}}"
    return ast.parse(source, mode="eval").body


def nested_fstring(depth: int) -> ast.expr:
    node = ast.parse("x", mode="eval").body
    for _ in range(depth):
        comprehension = ast.parse("[i for i in y]", mode="eval").body
        values = [ast.FormattedValue(ast.parse("x", mode="eval").body, -1, None), ast.Constant("\n"), ast.FormattedValue(node, -1, None), ast.FormattedValue(comprehension, -1, None)]
        node = ast.JoinedStr(values)
    return ast.fix_missing_locations(ast.Expression(node)).body


@pytest.mark.parametrize("build", [nested_list, nested_dict, nested_fstring])
def test_a_sibling_comprehension_does_not_make_nested_displays_evaluate_twice(build):
    depth = 12
    Counting.names = 0
    analyzer({"x": frozenset(), "y": frozenset()}).taint(build(depth))
    assert Counting.names <= 6 * depth + 6
