import ast
import time
from collections import Counter

import pytest

from quality.adapters import builtin
from quality.embedded import inline, workflow, yamlscripts
from quality.embedded.markup import (
    block_size,
    declarations,
    elements,
    handler,
    measured,
    structure,
)
from quality.embedded.program import javascript_bodies, python_bodies
from quality.embedded.recipes import make_recipes, run_bodies
from quality.embedded.shell import embedded_bodies
from quality.legal.index import license_of
from quality.legal.spdx import allowed
from tests.unit.deep.support import bound_of, snapshot_of

PERMISSIVE = {"MIT", "ISC", "Apache-2.0"}
WORKFLOW_HEAD = "on: push\njobs:\n  build:\n    runs-on: ubuntu-24.04\n    steps:\n      - name: s\n        run: |\n"
SHELL_HEREDOC = "#!/bin/bash\nset -e\npython3 - <<'EOF'\nimport sys\nprint(sys.argv)\nEOF\necho done\n"
NESTED = "#!/bin/bash\nbash -c \"\nset -e\nsh -c '\n  a\n  b'\n\"\n"
ANSIBLE = (
    "- name: wrapped\n  ansible.builtin.shell: |\n    bash -lc '\n      a\n      b'\n"
    "- name: plain\n  ansible.builtin.shell: |\n    echo a\n    echo b\n"
)
ANSIBLE_ARGV = '- name: argv\n  ansible.builtin.command:\n    argv: [sh, -c, "a\\nb"]\n'
COMPOSE_ARGV = 'services:\n  app:\n    image: busybox:1.37\n    entrypoint: ["sh", "-c", "a\\nb"]\n'
MAKEFILE = 'run:\n\tpython3 -c "import sys; \\\n\tprint(sys.argv)"\nshort:\n\tpython3 -c "import sys"\n'
DOCKERFILE = "FROM python:3.12\nRUN <<EOF\npython3 - <<PY\nprint(1)\nprint(2)\nPY\nEOF\n"
PYTHON = 'import subprocess\n\nsubprocess.run(["sh", "-c", "a\\nb"])\nsubprocess.run(["sh", "-c", "a"])\n'
JAVASCRIPT = 'import { execa } from "execa";\n\nawait execa("sh", ["-c", "a\\nb"]);\nawait execa("sh", ["-c", "a"]);\n'
INTERPRETER_CALLS = ["sh -c", "bash -lc", "dash -c", "zsh -c", "python3 -c", "node -e", "php -r", "perl -e", "ruby -e"]
JOB = "    runs-on: ubuntu-latest\n    steps:\n      - &step\n        name: s\n        run: echo 1\n"
REFERENCES = 200
MEBIBYTE = 1 << 20
BOUND_SECONDS = 10


def counting(calls: Counter, name: str, original):
    def counted(*arguments):
        calls[name] += 1
        return original(*arguments)

    return counted


@pytest.fixture
def scans(monkeypatch):
    calls = Counter()
    for name in ("mapping_items", "sequence_items"):
        monkeypatch.setattr(workflow, name, counting(calls, name, getattr(workflow, name)))
    return calls


def mapping_scans(scans: Counter, document: str) -> int:
    scans.clear()
    assert len(workflow.workflow_scripts(document.encode())) == 1
    return scans["mapping_items"]


def aliased_jobs(count: int) -> str:
    return f"on: push\njobs:\n  a: &job\n{JOB}" + "".join(f"  j{index}: *job\n" for index in range(count))


def aliased_steps(count: int) -> str:
    return f"on: push\njobs:\n  a:\n{JOB}" + "".join("      - *step\n" for _ in range(count))


@pytest.mark.parametrize("build", [aliased_jobs, aliased_steps], ids=["jobs", "steps"])
def test_aliases_are_scanned_once(scans, build):
    assert mapping_scans(scans, build(REFERENCES)) == mapping_scans(scans, build(2 * REFERENCES))


def test_shared_step_lists_are_scanned_once(scans):
    lists = "".join(f"  j{index}:\n    steps: *steps\n" for index in range(REFERENCES))
    document = (
        "on: push\njobs:\n  a:\n    steps: &steps\n      - name: s\n        run: echo 1\n"
        f"{lists}"
    )
    assert len(workflow.workflow_scripts(document.encode())) == 1
    assert scans["sequence_items"] == 1


def test_steps_shared_by_jobs_of_distinct_shells_yield_one_run_each():
    jobs = "".join(
        f"  j{index}:\n    defaults:\n      run:\n        shell: shell{index}\n    steps: *steps\n" for index in range(1, REFERENCES)
    )
    steps = "".join(f"      - run: echo {index}\n" for index in range(REFERENCES))
    document = f"on: push\njobs:\n  j0:\n    defaults:\n      run:\n        shell: shell0\n    steps: &steps\n{steps}{jobs}"
    assert len(workflow.workflow_runs(document.encode())) == REFERENCES


def test_invalid_yaml_yields_nothing():
    assert workflow.workflow_scripts(b"jobs: [unclosed\n") == []


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("echo 1\necho 2\n", 2),
        ("\n# note\n  \necho 1\n", 1),
        ("echo a \\\n  b \\\n  c\necho d\n", 2),
        ("# comment \\\necho 1\n", 1),
    ],
)
def test_logical_lines(script, expected):
    assert builtin.logical_lines(script) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("report_a.txt", "report"),
        ("report-b.txt", "report"),
        ("__init__.py", None),
        ("2026_a.md", None),
        ("test_a.py", None),
        ("-a.txt", None),
        ("plain.txt", None),
    ],
)
def test_name_prefix(name, expected):
    assert builtin.name_prefix(name, ["test"]) == expected


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("MIT", True),
        ("GPL-3.0-only", False),
        ("MIT OR GPL-3.0-only", True),
        ("MIT AND GPL-3.0-only", False),
        ("GPL-3.0-only AND (MIT OR ISC)", False),
        ("(GPL-3.0-only AND MIT) OR ISC", True),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("mit or isc", False),
        ("MIT OR", None),
        ("(MIT", None),
        ("MIT ISC", None),
        ("", None),
    ],
)
def test_allowed_evaluates_the_spdx_expression(expression, expected):
    assert allowed(expression, PERMISSIVE) == expected


def test_license_of_prefers_the_release_then_the_shared_licence():
    packages = {"npm": {"a": {"1.0.0": "GPL-3.0-only", "*": "MIT"}, "b": {"2.0.0": "ISC"}, "c": {"*": 7}}}
    assert license_of(packages, "npm", "a", "1.0.0") == "GPL-3.0-only"
    assert license_of(packages, "npm", "a", "2.0.0") == "MIT"
    assert license_of(packages, "npm", "a", "") == "MIT"
    assert license_of(packages, "npm", "b", "") is None
    assert license_of(packages, "npm", "c", "") is None
    assert license_of(packages, "PyPI", "a", "1.0.0") is None
    assert license_of(None, "npm", "a", "1.0.0") is None


def multi_line(found: list) -> list:
    return [(line, name) for line, name, count in found if count > 1]


def workflow_run(body: list) -> bytes:
    script = "".join(f"          {line}\n" for line in ["bash -lc '", *body, "'"])
    return (WORKFLOW_HEAD + script).encode()


@pytest.mark.parametrize(("body", "expected"), [(["a", "b"], [(8, "bash")]), (["a"], [])])
def test_a_workflow_run_holding_bash_lc_is_one_finding_from_two_lines(body, expected):
    assert multi_line(builtin.yaml_bodies(workflow_run(body))) == expected


def test_a_python_heredoc_in_a_shell_script_names_python3():
    assert multi_line(embedded_bodies(SHELL_HEREDOC, 1, 1)) == [(3, "python3")]


def test_a_shell_body_nested_in_a_shell_body_is_one_finding_per_level():
    assert multi_line(embedded_bodies(NESTED, 1, 1)) == [(2, "bash"), (4, "sh")]


def test_an_ansible_shell_task_is_scanned_and_one_without_an_interpreter_is_clean():
    assert multi_line(builtin.yaml_bodies(ANSIBLE.encode())) == [(3, "bash")]


@pytest.mark.parametrize(("text", "line"), [(ANSIBLE_ARGV, 3), (COMPOSE_ARGV, 4)])
def test_an_argv_list_carrying_sh_c_is_a_finding(text, line):
    assert multi_line(builtin.yaml_bodies(text.encode())) == [(line, "sh")]


def test_a_makefile_recipe_continuing_python3_c_is_one_finding():
    assert multi_line(embedded_bodies(make_recipes(MAKEFILE), 1, 1)) == [(2, "python3")]


def test_make_recipes_keep_only_recipe_lines_and_name_make_variables():
    assert make_recipes("x = 1\nall:\n\t$(PYTHON) -c 'a' $$HOME\n") == "\n\n\tpython -c 'a' $HOME\n"


def test_a_dockerfile_run_heredoc_holding_a_python_heredoc_is_one_finding():
    assert multi_line(embedded_bodies(DOCKERFILE, 1, 1)) == [(3, "python3")]


def test_dockerfile_run_bodies_are_the_heredoc_bodies_or_the_instruction():
    text = "FROM debian:12\nRUN apt-get update \\\n  && apt-get install -y curl\nRUN <<EOF\na\nb\nEOF\nCMD [\"x\"]\n"
    assert run_bodies(text) == [(2, " apt-get update \\\n  && apt-get install -y curl"), (4, "a\nb")]


@pytest.mark.parametrize("opener", ["RUN cat <<<word", "RUN echo '<<word'"])
def test_a_dockerfile_run_without_a_closed_heredoc_keeps_the_later_instructions(opener):
    text = f"FROM debian:12\n{opener}\nRUN a \\\n  b\n"
    assert run_bodies(text)[1:] == [(3, " a \\\n  b")]


def test_a_comment_line_inside_a_continued_dockerfile_run_is_dropped():
    text = "FROM debian:12\nRUN a \\\n  # note\n  && b \\\n  && c\nRUN d\n"
    assert run_bodies(text) == [(2, " a \\\n  && b \\\n  && c"), (6, " d")]
    assert builtin.logical_lines(run_bodies(text)[0][1]) == 1


def test_an_empty_line_inside_a_continued_dockerfile_run_keeps_its_heredoc():
    text = "FROM debian:12\nRUN cat \\\n\n  <<EOF\na\nb\nEOF\n"
    assert run_bodies(text) == [(2, "a\nb")]


def test_a_run_inside_a_copy_heredoc_is_data_and_a_later_run_is_found():
    text = "FROM debian:12\nCOPY <<'DATA' /example.txt\nRUN <<SCRIPT\na\nSCRIPT\nDATA\nRUN b\n"
    assert run_bodies(text) == [(7, " b")]


def test_an_exec_form_dockerfile_run_is_decoded_into_its_words():
    text = 'FROM debian:12\nRUN ["sh", "-c", "echo a\\necho b"]\nRUN ["sh", "-c", "echo a"]\n'
    assert multi_line(builtin.dockerfile_bodies(text)) == [(2, "sh")]


def test_a_makefile_recipe_after_the_target_line_semicolon_is_kept():
    text = "x := a; b\nrun: ; python3 -c 'print(1); \\\n\tprint(2)'\n"
    assert multi_line(embedded_bodies(make_recipes(text), 1, 1)) == [(2, "python3")]


def test_an_anchor_first_reached_under_another_key_is_reported_under_its_script_key():
    text = "x-cmd: &cmd \"bash -c 'a'\"\nservices:\n  app:\n    command: *cmd\n    shell: *cmd\n"
    assert [labels for labels, _, _ in yamlscripts.script_nodes(text.encode(), keyed=False)] == [("services", "app", "command")]


def test_python_and_javascript_argument_lists_carrying_sh_c_are_one_finding_each():
    assert multi_line(python_bodies(ast.parse(PYTHON))) == [(3, "sh")]
    assert multi_line(javascript_bodies(JAVASCRIPT)) == [(3, "sh")]


def test_a_python_shell_string_is_scanned_one_level_down():
    source = "import os\n\nos.system(\"bash -c '\\na\\nb'\")\n"
    assert multi_line(python_bodies(ast.parse(source))) == [(3, "bash")]


@pytest.mark.parametrize("call", INTERPRETER_CALLS)
def test_every_interpreter_flags_a_body_from_two_lines(call):
    name = call.split()[0]
    assert multi_line(embedded_bodies(f"{call} '\na\nb'\n", 1, 1)) == [(1, name)]
    assert multi_line(embedded_bodies(f"{call} '\na'\n", 1, 1)) == []


@pytest.mark.parametrize(
    ("script", "name"),
    [
        ("python3 - <<'EOF'\na\nb\nEOF\n", "python3"),
        ("bash <<EOF\na\nb\nEOF\n", "bash"),
        ("php <<-EOF\n\ta\n\tb\n\tEOF\n", "php"),
        ('bash <<< "a\nb"\n', "bash"),
        ("bash -euo pipefail -c '\na\nb'\n", "bash"),
        ("docker exec app sh -c '\na\nb'\n", "sh"),
    ],
)
def test_fed_and_wrapped_interpreters_are_found(script, name):
    assert multi_line(embedded_bodies(script, 1, 1)) == [(1, name)]


@pytest.mark.parametrize(
    "script",
    [
        "echo bash -c '\na\nb'\n",
        "cat <<EOF > notes.txt\na\nb\nEOF\n",
        "x=$(( 1 << 2 ))\nbash -c 'a'\n",
        "# bash -c '\na\nb'\n",
        "bash script.sh '\na\nb'\n",
    ],
)
def test_text_no_interpreter_runs_is_clean(script):
    assert multi_line(embedded_bodies(script, 1, 1)) == []


def parsed(text: str, template: bool, prose: bool) -> list:
    return elements(text, structure(text, template, prose))


def bodies(text: str, template: bool, prose: bool) -> list:
    return [(element.name, element.line, block_size(element)) for element in parsed(text, template, prose) if measured(element)]


def flagged(text: str, template: bool, prose: bool) -> list:
    return [
        (attribute.name, attribute.line)
        for element in parsed(text, template, prose)
        for attribute in element.attributes
        if handler(attribute)
    ]


def test_blank_and_comment_only_lines_are_no_logical_lines_and_hold_no_characters():
    body = "\n  a {}\n\n  /* one\n  two */\n  // note\n  <!-- note -->\n  b {} /* tail */\n"
    assert bodies(f"<style>{body}</style>", False, False) == [("style", 1, (2, 8))]
    assert bodies(f"<script>{body}</script>", False, False) == [("script", 1, (2, 8))]


@pytest.mark.parametrize(
    "line",
    [
        """a('src/**');""",
        """a("it's /*");""",
        """a('\\'/*');""",
        """a(`/*`);""",
        """a(1); // don't /*""",
        """b = c.replace(/\\/*$/, '');""",
        """b = c.split(/[/*]/);""",
        """return /[/*]/.test(b);""",
        """return /`/.test(b);""",
        """case /[/*]/.test(b):""",
        """b = c => /\\/*$/.test(c);""",
        """/[/*]/.test(b);""",
        """/`/g,""",
        """a { background: url(img/*.png) }""",
    ],
)
def test_a_comment_mark_inside_a_literal_hides_no_line_after_it(line):
    assert bodies(f"<script>\n{line}\n/* note */\nd();\n</script>", False, False) == [("script", 1, (2, len(line) + 4))]


@pytest.mark.parametrize("line", ["a('src'); /* '", "/* don't", "b = c / 2; /* `", "b = (c) / 2; /* `", "/ 2; /* `", "a { b: c } /* url("])
def test_a_quote_inside_a_comment_opens_no_literal(line):
    code = line.split("/*", maxsplit=1)[0].strip()
    assert bodies(f"<script>\n{line}\nnote */\nd();\n</script>", False, False) == [("script", 1, (1 + bool(code), len(code) + 4))]


@pytest.mark.parametrize("piece", ["\\\"", "'\\", "=/[", "url(", "`\\", "= \t", "\n \t", "return ", "/*"])
def test_a_body_of_open_literals_is_measured_in_linear_time(piece):
    text = f"<script>{piece * 200_000}"
    start = time.perf_counter()
    assert [line for _name, line, _size in bodies(text, False, False)] == [1]
    assert time.perf_counter() - start < 10


@pytest.mark.parametrize("size", [600, 601])
def test_a_one_line_script_counts_its_characters_without_the_indentation(size):
    assert bodies(f"<script>\n    {'x' * size}\n</script>\n", False, False) == [("script", 1, (1, size))]


@pytest.mark.parametrize(
    "opening",
    [
        '<script type="application/json">',
        "<script type='application/ld+json'>",
        "<script type=importmap>",
        '<script type="speculationrules">',
        '<script src="app.js">',
        '<script type="module" src="app.js">',
    ],
)
def test_data_islands_and_loaded_scripts_are_never_measured(opening):
    assert bodies(f"{opening}{'x' * 700}\n" + "y\n" * 20 + "</script>", False, False) == []


@pytest.mark.parametrize(
    "opening",
    ["<script>", '<script type="module">', '<SCRIPT TYPE="Text/JavaScript; charset=utf-8">', '<script type="">'],
)
def test_executable_scripts_are_measured(opening):
    assert bodies(f"{opening}a()\n</script>", False, False) == [("script", 1, (1, 3))]


def test_a_script_body_ends_at_its_closing_tag_or_the_end_of_the_file():
    text = '<script>\na()\n</SCRIPT >\n<p onclick="x()">\n<script>\nb()\nc()\n'
    assert bodies(text, False, False) == [("script", 1, (1, 3)), ("script", 5, (2, 6))]
    assert flagged(text, False, False) == [("onclick", 4)]


def test_on_attributes_with_a_value_are_handlers_and_framework_directives_are_not():
    text = '<button\n  class="b"\n  onclick="go()"\n  on:click={go}\n  @click="go"\n  onload>\n<a ONMOUSEOVER=go()>'
    assert flagged(text, False, False) == [("onclick", 3), ("onmouseover", 7)]


@pytest.mark.parametrize(("value", "count"), [("a:1;b:2;c:3", 3), ("a:1;b:2;c:3;d:4", 4), ("a:1; ;b:2;", 2), ("", 0)])
def test_style_declarations_count_the_non_blank_pieces(value, count):
    assert declarations(value) == count


def test_a_comment_hides_its_tags():
    assert parsed("<!-- <script>a()</script> <p onclick='x()'> -->\n<p>", False, False)[0].name == "p"


@pytest.mark.parametrize("comment", ["<!-- a --!>", "<!-->", "<!--->"])
def test_a_comment_ends_where_the_html_parser_ends_it(comment):
    text = f'{comment}\n<p onclick="x()">\n<script>\n{comment} a()\nb()\n</script>\n<!-- -->'
    assert flagged(text, False, False) == [("onclick", 2)]
    assert bodies(text, False, False) == [("script", 3, (1, 3))]


@pytest.mark.parametrize("line", ["<!-- b() --> c()", "  --> b()", "--!> b()"])
def test_a_script_line_that_opens_or_closes_an_html_comment_is_a_comment(line):
    assert bodies(f"<script>\na()\n{line}\n</script>", False, False) == [("script", 1, (1, 3))]


def test_template_and_server_tags_inside_a_tag_do_not_end_it_and_count_as_text_in_a_body():
    text = '<p {% if a > b %}onclick="x()"{% endif %}>\n<?php if ($a > 1): ?>\n<i onclick="y()">\n<script>\n{{ a > b }}\n</script>'
    assert flagged(text, True, False) == [("onclick", 1), ("onclick", 3)]
    assert bodies(text, True, False) == [("script", 4, (1, 11))]


def test_markdown_code_blocks_and_spans_hold_no_markup():
    text = "Use `<script>` here.\n\n```html\n<script>\na()\n</script>\n```\n\n<style>\na {}\n</style>\n"
    assert bodies(text, False, True) == [("style", 9, (1, 4))]
    assert bodies(text, False, False)[0][:2] == ("script", 1)


def test_a_markdown_code_span_wraps_a_line_but_ends_at_a_blank_line():
    assert bodies("stops with `block: <script> exited\n<code>` first.\n", False, True) == []
    assert bodies("a `b\n\n<script>\nc()\n</script>`\n", False, True) == [("script", 3, (1, 3))]


@pytest.mark.parametrize(
    "text",
    [
        "<a" * (MEBIBYTE // 2),
        "<" + "a" * MEBIBYTE,
        '<a "' * (MEBIBYTE // 4),
        "<a \"'" * (MEBIBYTE // 5),
        "".join("`" * length + "a" for length in range(1, 1449)),
    ],
    ids=["tag-openings", "tag-name", "double-quotes", "mixed-quotes", "backtick-runs"],
)
def test_unclosed_tags_and_code_spans_take_linear_time(text):
    started = time.perf_counter()
    assert parsed(text, True, True) == []
    assert time.perf_counter() - started < BOUND_SECONDS


def test_the_markup_builtins_parse_a_file_once(tmp_path, monkeypatch):
    calls = Counter()
    monkeypatch.setattr(inline, "elements", counting(calls, "elements", inline.elements))
    snapshot = snapshot_of(tmp_path, {"page.html": '<p style="a:1;b:2;c:3;d:4" onclick="x()">\n'})
    found = [
        check(bound_of(rule_id, "builtin", {"page.html": "html"}), snapshot)
        for check, rule_id in [
            (inline.markup_scripts, "clean.inline-script"),
            (inline.inline_styles, "clean.inline-style"),
            (inline.inline_handlers, "clean.inline-handler"),
        ]
    ]
    assert [len(hits) for hits in found] == [0, 1, 1]
    assert calls["elements"] == 1
