import os

import pytest

from quality.generic.source.scripts import interpreter, own_path_lines
from quality.generic.source.testfile import empty_test_file

SUITE = "import unittest\nclass TestA(unittest.TestCase):\n"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("#!/usr/bin/python3.12", "python"),
        ("#! /usr/bin/env python3 -u", "python"),
        ("#!/usr/bin/env -S A=1 python3", "python"),
        ("#!/usr/bin/env -S uv run --script", "uv"),
        ("#!/usr/bin/env project-python", "project-python"),
        ("#!/bin/sh", "sh"),
        ("#!", ""),
        ("# python", ""),
    ],
)
def test_interpreter(line, expected):
    assert interpreter(line) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# a/b.py\nx\n./a/b.py and a/b.py\n", [1, 3]),
        ("https://host/repo/blob/main/a/b.py\n", [1]),
        ("$ROOT/a/b.py", [1]),
        ("other/a/b.py\n", []),
        ("deep/other/a/b.py\n", []),
        ("xa/b.py a/b.pyc a/b.py.j2 a/b.py/c -a/b.py\n", []),
        ("Run a/b.py.\n", [1]),
        ("# covers: a/b.py, a/b.py\nx = 1\n# a/b.py\n", [3]),
        ("b.py\n", []),
    ],
    ids=["own", "url", "variable", "other-file", "folder-above", "longer-name", "sentence-end", "covers", "base-name"],
)
def test_own_path_lines(text, expected):
    assert own_path_lines(text.encode(), "a/b.py", {"a/b.py", "other/a/b.py"}) == expected


@pytest.mark.parametrize(
    "text",
    [
        "def test_a():\n    pass\n",
        "async def test_a():\n    pass\n",
        "if ready:\n    def test_a():\n        pass\n",
        f"{SUITE}    def test_a(self):\n        pass\n",
        "class TestA:\n    def test_a(self):\n        pass\n",
        "class CartTest(Case):\n    def test_a(self):\n        pass\n",
        "from shared import Contract\nclass TestA(Contract):\n    size = 1\n",
        "from shared import *\n",
        "from shared import TestContract\n",
        "TestA = build()\n",
        "test_a = build()\n",
        "from shared import register\nregister(globals(), 'A')\n",
        "def load_tests(loader, tests, pattern):\n    return tests\n",
        "def test_a(:\n",
        f"{SUITE}    def runTest(self):\n        pass\n",
        "from pytest_bdd import scenarios\nscenarios('cart.feature')\n",
        "test_a: object = build()\n",
        "import sys\nsetattr(sys.modules[__name__], 'test_a', build())\n",
    ],
    ids=["function", "async", "block", "unittest", "class", "imported-base", "inherited", "star", "imported-class", "built-class", "built-function", "namespace", "loader", "syntax-error", "whole-test", "features", "annotated", "set-by-name"],
)
def test_a_file_with_tests_is_not_empty(text):
    assert empty_test_file(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "",
        "import unittest\n",
        f"{SUITE}    pass\n",
        f"{SUITE}    def check(self):\n        pass\nclass TestB(TestA):\n    pass\n",
        "class Helper:\n    def test_connection(self):\n        pass\n",
        "from fastapi import TestClient\nclient = TestClient(app)\n",
        "def outer():\n    def test_a():\n        pass\n",
        "from unittest import TestCase\n",
    ],
    ids=["empty", "import", "bare-class", "inherits-nothing", "helper", "client", "nested", "base-only"],
)
def test_a_file_without_tests_is_empty(text):
    assert empty_test_file(text) == [1]


def test_a_path_that_is_no_text_is_found():
    assert own_path_lines(b"x\nbad\xff/x.md\n", os.fsdecode(b"bad\xff/x.md"), set()) == [2]


def test_a_base_behind_many_attributes_is_read():
    assert empty_test_file(f"class TestA({'a.' * 3000}Contract):\n    size = 1\n") == []
    assert empty_test_file(f"class TestA({'a.' * 3000}TestCase):\n    size = 1\n") == [1]


@pytest.mark.parametrize("piece", ["-", "not ", "lambda: ", "("])
def test_python_too_deep_to_parse_is_no_finding(piece):
    assert empty_test_file(piece * 50_000 + "a") == []
