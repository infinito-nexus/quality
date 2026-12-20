import pytest

from tests.integration.support import findings_of_rule

HEADERS = {
    "head.py": (
        "#!/usr/bin/env python3\n"
        "# Vulnerability bundle location.\n"
        "# Copies a legacy bundle once.\n"
        "# Heals a missing bundle.\n"
        "x = 1\n"
        "# narration after code\n",
        [6],
    ),
    "long.py": (
        "# One.\n"
        "# Two.\n"
        "# Three.\n"
        "# Four.\n"
        "x = 1\n",
        [4],
    ),
    "steps.sh": (
        "#!/bin/bash\n"
        "# 1. read the file\n"
        "x=1\n",
        [2],
    ),
    "head.js": (
        "/*\n"
        " * Report page loader.\n"
        " */\n"
        "const x = 1;\n"
        "function f() {\n"
        "  // narration inside a body\n"
        "  return x;\n"
        "}\n",
        [6],
    ),
    "block.js": (
        "/*\n"
        " * One.\n"
        " * Two.\n"
        " * Three.\n"
        " * Four.\n"
        " */\n"
        "const x = 1;\n",
        [1],
    ),
    "crlf.js": (
        "/*\r\n * One.\r\n * Two.\r\n * Three.\r\n */\r\nconst x = 1;\r\n",
        [],
    ),
    "list.js": (
        "/*\n"
        "- read the file\n"
        "*/\n"
        "const x = 1;\n",
        [1],
    ),
    "wide.rs": (
        "// " + "x" * 98 + "\n"
        "fn f() {}\n",
        [1],
    ),
}


@pytest.mark.parametrize("name", sorted(HEADERS))
def test_a_file_header_is_no_narration_within_its_caps(target, name):
    source, narration = HEADERS[name]
    target.write(name, source)
    target.commit()
    result = target.check("--all", "--json")
    assert findings_of_rule(result, "clean.comment") == [(name, line) for line in narration]


DOCSTRINGS = (
    '"""\nVulnerability bundle location.\nCopies a legacy bundle once.\n"""\n\n\n'
    'def f(a):\n    """Resolve the bundle directory.\n\n    Args:\n        a: value.\n    """\n    return a\n\n\n'
    'def g():\n    """Return one."""\n    return 1\n\n\n'
    'def h():\n    """\n    Return two.\n    Then explain why at length.\n    """\n    return 2\n'
)


def test_a_docstring_may_carry_one_summary_line(target):
    target.write("doc.py", DOCSTRINGS)
    target.write("crlf.py", DOCSTRINGS.replace("\n", "\r\n"))
    target.write("module.py", '"""\nOne.\nTwo.\nThree.\nFour.\n"""\nx = 1\n')
    target.commit()
    result = target.check("--all", "--json")
    assert findings_of_rule(result, "clean.comment") == [("crlf.py", 22), ("doc.py", 22), ("module.py", 1)]
