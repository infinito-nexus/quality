import pytest
import yaml

from tests.integration.hardening.decisions.support import judged, places
from tests.integration.support import RULES, report

COMMENT = "clean.comment"
DECLARATION = ".quality/comments.yml"
EMBEDDED = "clean.embedded-code"
GAP = "coding.parse-incomplete"
LOGIC = "clean.inline-shell-logic"
STYLE = "clean.inline-style"
UNUSED = "clean.unused-nocheck"
UNUSED_IMPORT = "coding.unused-import"
CALL = "bash -c '\n  a\n  b'\n"
LONG_STYLE = "<style>" + "".join(f".c{index}{{color:red}}" for index in range(60)) + "</style>\n"
STEP = "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n      - name: a\n"
GAP_LINES = "".join(f"{line} // nocheck: {GAP} -- grammar gap\n" for line in ("export function run( {", "  go();", "}"))


def applied(document: dict) -> list:
    return [(item["path"], item["line"]) for item in document["nocheck"]]


def test_a_nocheck_reaches_the_line_below_only_from_a_line_of_its_own(target):
    files = {
        "behind.sh": f"#!/bin/bash\necho a  # nocheck: {EMBEDDED} -- behind a command\n{CALL}",
        "blanks.sh": f"#!/bin/bash\necho a\n# nocheck: {EMBEDDED} -- blanks follow   \n{CALL}",
        "group.sh": f"#!/bin/bash\n# nocheck: clean -- the whole group\n{CALL}",
        "other.sh": f"#!/bin/bash\n# nocheck: coding.shell-lint -- another rule\n{CALL}",
        "page.html": f"<!-- nocheck: {STYLE} -- this block only -->{LONG_STYLE}{LONG_STYLE}",
        ".github/workflows/w.yml": f"{STEP}        # nocheck: {LOGIC} -- above\n        run: a | b  # nocheck: {LOGIC} -- own\n",
    }
    document = judged(target, "staged", {}, files)
    assert places(document, EMBEDDED) == [("behind.sh", 3), ("other.sh", 3)]
    assert places(document, STYLE) == [("page.html", 2)]
    assert places(document, LOGIC) == []
    assert places(document, UNUSED) == [(".github/workflows/w.yml", 7), ("behind.sh", 2), ("other.sh", 2)]
    assert sorted(applied(document)) == [(".github/workflows/w.yml", 8), ("blanks.sh", 3), ("group.sh", 2), ("page.html", 1)]


def test_a_nocheck_counts_wherever_a_comment_starts(target):
    files = {
        "bom.yml": f"\N{ZERO WIDTH NO-BREAK SPACE}# nocheck: {UNUSED_IMPORT} -- idle\na: 1\n",
        "tight.js": "debugger;// nocheck: coding.structural -- no blank before\n",
        "escape.sh": '#!/bin/bash\necho "a\\\\" $1  # nocheck: coding.shell-lint -- an escaped backslash\n',
        "quoted.sh": '#!/bin/bash\necho $1  # nocheck: coding.shell-lint -- prints "a"\n',
        "hidden.py": f"# coding: undefined\nimport os  # nocheck: {UNUSED_IMPORT} -- no reader decodes this\n",
    }
    document = judged(target, "staged", {}, files)
    assert [(item["rule"], item["path"], item["line"]) for item in document["findings"]] == [
        (UNUSED, "bom.yml", 1),
        (UNUSED_IMPORT, "hidden.py", 2),
    ]
    assert sorted(applied(document)) == [("escape.sh", 2), ("quoted.sh", 2), ("tight.js", 1)]


def test_a_file_without_a_nocheck_is_judged_without_its_comments(target):
    assert judged(target, "staged", {}, {"a.py": "# coding: rot13\nx = 1\n"})["findings"] == []


def test_a_nocheck_is_no_narration_only_when_it_names_a_rule_or_a_group(target):
    names = (UNUSED_IMPORT, "coding", "", "coding.no-such-rule")
    source = "".join(f"x = {index}\n# nocheck: {name} -- reason\n" for index, name in enumerate(names))
    assert places(judged(target, "staged", {}, {"a.py": f"{source}y = 1\n"}), COMMENT) == [("a.py", 6), ("a.py", 8)]


def test_a_nocheck_is_unused_only_where_no_other_run_can_need_it(target):
    files = {
        "app.js": "f(); // nocheck: security.static-analysis -- deep\ng(); // nocheck: security -- a deep member\nh(); // nocheck: security.eval-exec -- ran\n",
        "deploy.sh.j2": "#!/bin/bash\necho a  # nocheck: coding.env-unquoted-words -- reads env templates only\n",
    }
    document = judged(target, "staged", {}, files, "--rules", str(RULES))
    assert places(document, UNUSED) == [("app.js", 3), ("deploy.sh.j2", 2)]


def test_a_rule_selection_without_the_check_judges_no_nocheck(target):
    files = {"a.py": f"import os\nx = 1  # nocheck: {UNUSED_IMPORT} -- idle\n"}
    document = judged(target, "staged", {}, files, "--rule", UNUSED_IMPORT)
    assert [(item["rule"], item["line"]) for item in document["findings"]] == [(UNUSED_IMPORT, 1)]


def test_the_check_alone_judges_only_a_nocheck_no_rule_answers_to(target):
    files = {
        "a.py": f"x = 1  # nocheck: coding.no-such-rule -- idle\ny = 2  # nocheck: {UNUSED_IMPORT} -- not run\n",
        "app.env.j2": "A={{ a }} # nocheck: coding.env-unquoted-words -- not run\n",
    }
    document = judged(target, "staged", {}, files, "--rule", UNUSED)
    assert places(document, UNUSED) == [("a.py", 1)]


def test_a_waived_gap_stays_waived_in_a_file_the_change_only_renames(target, mode):
    document = judged(target, mode, {"old.js": GAP_LINES}, {"old.js": None, "new.js": GAP_LINES})
    assert document["findings"] == []
    assert applied(document) == [("new.js", 1), ("new.js", 2), ("new.js", 3)]


def test_a_declared_directive_counts_only_in_its_place(target):
    files = {
        DECLARATION: (
            "directives:\n"
            "  - spellings: ['nocheck:\\s*tail']\n"
            "    position: trailing\n"
            "  - spellings: ['nocheck:\\s*edge']\n"
            "    position: {first: 1, last: 1}\n"
        ),
        "a.py": (
            "# nocheck: edge -- first line\n"
            "x = 1  # nocheck: tail -- behind code\n"
            "# nocheck: tail -- alone\n"
            "y = 2  # nocheck: edge -- in the middle\n"
            "z = 3\n"
            "# nocheck: edge -- last line\n"
        ),
        "latin.py": "# coding: latin-1\n# nocheck: tail -- gr\N{LATIN SMALL LETTER U WITH DIAERESIS}n\nx = 1\n",
    }
    document = judged(target, "staged", {}, files)
    assert places(document, UNUSED) == [("a.py", 3), ("a.py", 4), ("latin.py", 2)]


def test_a_declared_group_may_set_every_key(target):
    shared = yaml.safe_load((RULES / "ast-grep" / "shared.yml").read_text(encoding="utf-8"))
    group = {
        "tool": "own tool",
        "spellings": ["own-mark"],
        "languages": sorted(shared["languages"]),
        "marker": "/\\*",
        "tight": True,
        "position": "trailing",
    }
    files = {
        DECLARATION: yaml.safe_dump({"directives": [group]}),
        "a.js": "f(); /*own-mark*/\nf(); /* own-mark */\nf(); //own-mark\n/*own-mark*/\nf();\n",
        "deploy.sh.j2": "#!/bin/bash\necho {{ a }}\n",
    }
    assert places(judged(target, "staged", {}, files), COMMENT) == [("a.js", 2), ("a.js", 3), ("a.js", 4)]


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        ("- x\n", "top level must be a mapping"),
        ("e: 1\nb: 1\nd: 1\na: 1\nc: 1\n", "top level has unknown keys ['a', 'b', 'c', 'd', 'e']"),
        ("directives: x\n", "directives must be a list of groups"),
        ("directives: [x]\n", "directives[0] must be a mapping"),
        ("directives: [{spellings: [x], e: 1, b: 1, d: 1, a: 1, c: 1}]\n", "directives[0] has unknown keys ['a', 'b', 'c', 'd', 'e']"),
        ("directives: [{spellings: [x], languages: {python: 1}}]\n", "directives[0] languages must be a list of ["),
        ("pragmas_allowed: x\n", "pragmas_allowed must be a non-empty list of regexes"),
        ("pragmas_allowed: [3]\n", "pragmas_allowed must hold regex strings"),
        ("pragmas_allowed: ['(']\n", "pragmas_allowed holds a regex that does not compile: "),
    ],
)
def test_a_malformed_declaration_is_refused_by_name(target, content, problem):
    target.write(DECLARATION, content)
    target.stage()
    result = target.check("--staged")
    assert result.returncode == 2
    assert f"{DECLARATION}: {problem}" in result.stderr


def test_an_encoding_that_is_no_text_does_not_stop_the_check(target):
    text = f"# coding: rot13\nimport os  # nocheck: {UNUSED_IMPORT} -- reason\n"
    document = judged(target, "staged", {}, {"a.py": text})
    assert places(document, UNUSED_IMPORT) == [("a.py", 2)]


def test_a_nocheck_counts_in_a_file_with_another_encoding(target):
    target.write(DECLARATION, "directives:\n  - spellings: ['nocheck:\\s*tail']\n    position: trailing\n")
    text = "# coding: latin-1\nx = 1  # nocheck: tail -- gr\xfcn\ny = 2  # nocheck: other -- gr\xfcn\n"
    (target.path / "a.py").write_bytes(text.encode("latin-1"))
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert places(document, UNUSED) == [("a.py", 3)]
