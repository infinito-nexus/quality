import re
from types import SimpleNamespace

import pytest

from quality import snapshot as snapshot_module
from quality.adapters import yamlkeys
from quality.adapters.yamlkeys import repeated_rows
from quality.embedded.workflow import first_visit
from quality.snapshot import Snapshot

LAUGHS = "a: &a [x, x, x, x, x, x, x, x, x, x]\n" + "".join(
    f"{chr(98 + level)}: &{chr(98 + level)} [{', '.join([f'*{chr(97 + level)}'] * 10)}]\n" for level in range(9)
)
EDGE_BOUND = 200


@pytest.mark.parametrize(
    ("source", "rows"),
    [
        pytest.param('"a \\"x\\" b": 1\n"c \\"y\\" d": 2\n', [], id="distinct-escaped-keys"),
        pytest.param('"a \\"x\\"": 1\n"a \\"x\\"": 2\n', [2], id="identical-escaped-keys"),
        pytest.param("\"a \\\"x\\\"\": 1\n'a \"x\"': 2\n", [2], id="escaped-and-single-quoted-spelling"),
        pytest.param('"\\x41": 1\nA: 2\n', [2], id="hex-escape-and-plain-spelling"),
        pytest.param('"q": 1\n"q": 2\n', [2], id="double-quoted"),
        pytest.param("a: 1\nb: 2\na: 3\n", [3], id="plain"),
        pytest.param("a: 1\n'a': 2\n\"a\": 3\n", [2, 3], id="plain-and-quoted"),
        pytest.param("{a: 1, b: 2, a: 3}\n", [1], id="flow-mapping"),
        pytest.param("a:\n  b: 1\n  b: 2\n", [3], id="nested-mapping"),
        pytest.param("- a: 1\n  a: 2\n", [2], id="mapping-in-sequence"),
        pytest.param("a: 1\nb:\n  a: 2\n", [], id="same-key-in-another-mapping"),
        pytest.param("1: a\n'1': b\n", [], id="int-and-string-key"),
        pytest.param("a: !vault |\n  x\na: 2\n", [3], id="unknown-tag-value"),
    ],
)
def test_repeated_rows_compares_decoded_keys(source, rows):
    assert repeated_rows(source.encode()) == rows


@pytest.mark.parametrize(
    ("source", "rows"),
    [
        pytest.param("base: &b\n  a: 1\nderived:\n  <<: *b\n  a: 2\n", [], id="merge-key-overridden"),
        pytest.param("x: &x {a: 1}\ny: &y {b: 1}\nz:\n  <<: [*x, *y]\n  a: 2\n", [], id="merge-sequence"),
        pytest.param("x: &m\n  k: 1\n  k: 2\ny: *m\nz: *m\n", [3], id="aliased-mapping-once"),
        pytest.param("a: 1\n---\na: 2\n", [], id="same-key-in-two-documents"),
        pytest.param("a: 1\n---\nb: 1\nb: 2\n", [4], id="second-document"),
        pytest.param("", [], id="empty-file"),
        pytest.param("---\n...\n", [], id="empty-document"),
    ],
)
def test_repeated_rows_handles_anchors_merges_and_documents(source, rows):
    assert repeated_rows(source.encode()) == rows


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"a: [1, 2\na: 3\n", id="unclosed-flow"),
        pytest.param(b"a: *missing\na: 1\n", id="undefined-alias"),
        pytest.param(b"a: 1\na: 2\n---\nb: [\n", id="broken-later-document"),
        pytest.param(b"a: 1\na: \xff\n", id="no-utf-8"),
    ],
)
def test_invalid_yaml_yields_no_row(data):
    assert repeated_rows(data) == []


def test_aliases_are_walked_once(monkeypatch):
    visits = []

    def counted(seen: set, node) -> bool:
        visits.append(node)
        return first_visit(seen, node)

    monkeypatch.setattr(yamlkeys, "first_visit", counted)
    assert repeated_rows(LAUGHS.encode()) == []
    assert len(visits) <= EDGE_BOUND


def test_repeats_on_one_line_compute_the_source_key_once(monkeypatch, tmp_path):
    repeats = 400
    (tmp_path / "a.yml").write_text("{" + ", ".join(["k: 1"] * (repeats + 1)) + "}\n")
    scans = []

    class Counting:
        def sub(self, replacement, text):
            scans.append(len(text))
            return re.sub(r"\s+", replacement, text)

    monkeypatch.setattr(snapshot_module, "BLANKS", Counting())
    held = Snapshot(tmp_path, {"a.yml": None}, [], set(), None, set(), {}, None, {})
    item = SimpleNamespace(binding=SimpleNamespace(rule=SimpleNamespace(file_level=False)), files=["a.yml"])
    hits = yamlkeys.duplicate_keys(item, held)
    assert len(hits) == repeats
    assert len(scans) <= 1
