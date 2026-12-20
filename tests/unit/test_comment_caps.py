import re

import pytest
import yaml

from quality.comment_patterns import comment_patterns
from tests.unit.deep.support import RULES

PATTERNS = comment_patterns(yaml.safe_load((RULES / "comments.yml").read_text(encoding="utf-8")))
WIDE = "x" * 100


def passes(placeholder: str, text: str) -> bool:
    return re.fullmatch(PATTERNS[placeholder], text) is not None


@pytest.mark.parametrize(
    "text",
    [
        '"""Resolve the bundle directory."""',
        f'"""{WIDE}"""',
        '"""\n    Resolve the bundle directory.\n    """',
        '"""Resolve the bundle directory.\n\n    Args:\n        a: value.\n    """',
        '"""\n    Resolve the bundle directory.\n\n    Args:\n        a: value.\n\n    Returns:\n        The path.\n    """',
        '"""\n    Args:\n        a: value.\n    """',
        '"""Exception: the loader calls it by name."""',
        '"""\n    Run the task."""',
    ],
)
def test_a_function_docstring_may_hold_one_summary_line(text):
    assert passes("@docstring", text)


@pytest.mark.parametrize(
    "text",
    [
        f'"""{WIDE}x"""',
        '"""\n    Resolve the bundle.\n    Then copy the legacy one.\n    """',
        '"""Resolve the bundle.\n\n    More prose here.\n    """',
        '"""\n    Resolve the bundle.\n    Args:\n        a: value.\n    """',
        '"""\n    - read the file\n    """',
        '"""\n    Args:\n        a: value.\n\n    Narration after the sections.\n    """',
        '"""\n    Run the task.\n    Then copy the legacy one."""',
        f'"""\n    {WIDE}x"""',
    ],
)
def test_a_function_docstring_refuses_more_than_one_summary_line(text):
    assert not passes("@docstring", text)


@pytest.mark.parametrize(
    "text",
    [
        '"""Vulnerability bundle location, legacy copy and self-heal."""',
        '"""\nVulnerability bundle location.\nLegacy copy.\nSelf-heal.\n"""',
        '"""Vulnerability bundle location.\n\nArgs:\n    --db: the bundle.\n"""',
        '"""\nVulnerability bundle location.\nLegacy copy.\nSelf-heal."""',
    ],
)
def test_a_module_docstring_may_hold_a_header_of_up_to_three_lines(text):
    assert passes("@header-docstring", text)


@pytest.mark.parametrize(
    "text",
    [
        '"""\nOne.\nTwo.\nThree.\nFour.\n"""',
        '"""\n1. read the file\n2. write the report\n"""',
        f'"""\n{WIDE}x\n"""',
        '"""\nOne.\nTwo.\nThree.\nFour."""',
        '"""\n- read the file"""',
    ],
)
def test_a_module_docstring_refuses_a_longer_header_or_a_step_list(text):
    assert not passes("@header-docstring", text)


@pytest.mark.parametrize(
    ("text", "header"),
    [
        ("# Vulnerability bundle location.", True),
        (f"#{WIDE[1:]}", True),
        (f"#{WIDE}", False),
        ("/*\n * Bundle location.\n */", True),
        ("/*\n * One.\n * Two.\n * Three.\n */", True),
        ("/*\n * One.\n * Two.\n * Three.\n * Four.\n */", False),
    ],
)
def test_a_leading_comment_is_a_header_within_the_line_caps(text, header):
    assert (re.search(PATTERNS["@header-text"], text) is not None) == header


@pytest.mark.parametrize(
    ("text", "listed"),
    [
        ("# 1. read the file", True),
        ("// - read the file", True),
        ("/*\n * - read the file\n */", True),
        ("/*\n- read the file\n*/", True),
        ("/*\n2) write the report\n*/", True),
        ("/*\n * Bundle location.\n */", False),
        ("/*\nBundle location -1 offset.\n*/", False),
        ("/**\n * Bundle location.\n * Legacy copy.\n */", False),
        ("# Bundle location, 2. edition", False),
    ],
)
def test_a_step_list_in_a_leading_comment_is_found(text, listed):
    assert (re.search(PATTERNS["@header-list"], text) is not None) == listed
