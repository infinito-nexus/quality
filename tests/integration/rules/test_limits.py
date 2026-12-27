import json
import os
import subprocess

import pytest

from tests.integration.support import branchy, report
from tests.unit.deep.support import binding

CLONES = "clean.clones"


def findings(result) -> list:
    return [(item["rule"], item["path"], item["value"]) for item in report(result)["findings"]]


def lines_of(text: str, count: int) -> str:
    return "".join(f"{text}{index}\n" for index in range(count))


def test_size_limits(target, mode):
    target.write("seed.py", "x = 1\n")
    target.start_feature(mode)
    target.write("run.sh", "#!/bin/bash\n" + lines_of("echo ", 500))
    target.write("tests/long.sh", "#!/bin/bash\n" + lines_of("printf ", 500))
    target.write("data.json", "[\n" + "".join(f"{index},\n" for index in range(500)) + "0]\n")
    target.write("yarn.lock", lines_of("x", 501))
    target.write("package-lock.json", "{\n" + lines_of('  "x', 501).replace("\n", '": 0,\n') + '  "y": 0\n}\n')
    target.write("locales/de.js", lines_of("export const a = ", 501))
    target.write("generated/api.ts", lines_of("export const a = ", 501))
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1, result.stderr
    assert sorted(findings(result)) == [("clean.file-lines", "run.sh", 501), ("clean.file-lines", "tests/long.sh", 501)]


def test_folder_limit(target, mode):
    for index in range(11):
        target.write(f"pkg/m{index}.txt", "x\n")
    for index in range(20):
        target.write(f"wide/m{index}.txt", "x\n")
    target.start_feature(mode)
    target.write("pkg/m11.txt", "x\n")
    target.write("wide/m0.txt", "y\n")
    target.advance(mode)
    assert findings(target.judge(mode, "--json")) == []
    target.write("pkg/m12.txt", "x\n")
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1, result.stderr
    assert findings(result) == [("clean.folder-items", "pkg", 13)]


def test_a_folder_nocheck_waives_the_size_of_its_own_folder(target):
    for index in range(13):
        target.write(f"pkg/m{index}.txt", "x\n")
        target.write(f"wide/m{index}.txt", "x\n")
    target.write("pkg/.nocheck", "# nocheck: clean.folder-items -- the loader reads one flat folder\n")
    target.commit()
    result = target.check("--all", "--rule", "clean.folder-items", "--json")
    assert result.returncode == 1, result.stderr
    assert findings(result) == [("clean.folder-items", "wide", 13)]
    assert [item["paths"] for item in report(result)["ignored"]] == [["/pkg/"]]


TOOL_FILES = (".gitignore", ".github/workflows/ci.yml", "Dockerfile", "README.md", "pyproject.toml", "requirements.lock", "requirements-dev.txt")


def test_folder_limit_skips_dotfiles_and_files_a_tool_requires(target, mode):
    for index in range(11):
        target.write(f"pkg/m{index}.txt", "x\n")
    target.start_feature(mode)
    for name in TOOL_FILES:
        target.write(f"pkg/{name}", "x\n")
    target.write("pkg/m11.txt", "x\n")
    target.advance(mode)
    assert folder_findings(target.judge(mode, "--json")) == []
    target.write("pkg/dockerfile", "x\n")
    target.advance(mode)
    assert folder_findings(target.judge(mode, "--json")) == [("clean.folder-items", "pkg", 13)]


def folder_findings(result) -> list:
    return [item for item in findings(result) if item[0] == "clean.folder-items"]


def test_folder_limit_counts_a_new_folder_in_its_parent(target, mode):
    for index in range(12):
        target.write(f"pkg/m{index}.txt", "x\n")
    target.start_feature(mode)
    target.write("pkg/sub/deep/a.txt", "x\n")
    target.advance(mode)
    assert findings(target.judge(mode, "--json")) == [("clean.folder-items", "pkg", 13)]


def test_folder_limit_counts_symlinks(target, mode):
    for index in range(12):
        target.write(f"pkg/m{index}.txt", "x\n")
    target.start_feature(mode)
    (target.path / "pkg" / "link").symlink_to("m0.txt")
    target.advance(mode)
    assert findings(target.judge(mode, "--json")) == [("clean.folder-items", "pkg", 13)]


def test_structure_under_all(target):
    for index in range(13):
        target.write(f"pkg/m{index}.txt", "x\n")
    target.write("report_a.txt", "x\n")
    target.write("report_b.txt", "x\n")
    target.commit()
    result = target.check("--all", "--json")
    assert sorted(findings(result)) == [
        ("clean.folder-items", "pkg", 13),
        ("clean.prefix-groups", ".", 2),
    ]


def test_prefix_groups(target, mode):
    target.write("old_a.txt", "x\n")
    target.write("old_b.txt", "x\n")
    target.start_feature(mode)
    target.write("report_a.txt", "x\n")
    target.write("report-b.txt", "x\n")
    target.write("ok/__init__.py", "")
    target.write("ok/__main__.py", "")
    target.write("ok/2026_a.md", "x\n")
    target.write("ok/2026_b.md", "x\n")
    target.write("ok/test_a.txt", "x\n")
    target.write("ok/test_b.txt", "x\n")
    target.write("ok/-a.txt", "x\n")
    target.write("ok/-b.txt", "x\n")
    target.write("ok/web-app-a/x.txt", "x\n")
    target.write("ok/web-app-b/x.txt", "x\n")
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1, result.stderr
    assert findings(result) == [("clean.prefix-groups", ".", 2)]
    target.write("old_c.txt", "x\n")
    target.advance(mode)
    assert sorted(findings(target.judge(mode, "--json"))) == [
        ("clean.prefix-groups", ".", 2),
        ("clean.prefix-groups", ".", 3),
    ]


def test_the_prefixes_workflow_files_need_form_no_group_there(target):
    prefixes = binding("convention.workflow-file-prefix", "builtin").settings["prefixes"].values()
    for folder in (".github/workflows", "jobs"):
        for prefix in prefixes:
            target.write(f"{folder}/{prefix}a.yml", "on: push\n")
            target.write(f"{folder}/{prefix}b.yml", "on: push\n")
    target.write(".github/workflows/report-a.yml", "on: push\n")
    target.write(".github/workflows/report-b.yml", "on: push\n")
    target.commit()
    found = [finding for finding in findings(target.check("--all", "--json")) if finding[0] == "clean.prefix-groups"]
    assert sorted(found) == [("clean.prefix-groups", ".github/workflows", 2), *[("clean.prefix-groups", "jobs", 2)] * len(prefixes)]


def workflow(*steps: tuple) -> str:
    body = "on: push\njobs:\n  build:\n    runs-on: ubuntu-24.04\n    steps:\n"
    for name, script in steps:
        indented = "".join(f"          {line}\n" for line in script)
        body += f"      - name: 🔧 {name}\n        run: |\n{indented}"
    return body


SHELL_LOGIC = "clean.inline-shell-logic"
ELEVEN = [*(f"echo {index}" for index in range(10)), "echo a \\", "  b", "# note", ""]
TWELVE = [f"echo {index}" for index in range(12)]


def test_inline_script_limit(target, mode):
    target.write("seed.py", "x = 1\n")
    target.start_feature(mode)
    target.write(".github/workflows/entry-w.yml", workflow(("short", ELEVEN)))
    target.advance(mode)
    assert findings(target.judge(mode, "--json")) == []
    target.write(".github/workflows/entry-w.yml", workflow(("short", ELEVEN), ("long", TWELVE)))
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1, result.stderr
    long_run = 7 + len(ELEVEN) + 2
    assert [(item["rule"], item["line"], item["value"]) for item in report(result)["findings"]] == [
        ("clean.inline-script", long_run, 12)
    ]


def test_inline_script_nocheck(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    text = workflow(("long", TWELVE)).replace(
        "run: |", "run: |  # nocheck: clean.inline-script -- vendored step"
    )
    target.write(".github/workflows/entry-w.yml", text)
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert document["findings"] == []
    assert [item["rule"] for item in document["nocheck"]] == ["clean.inline-script"]


def test_inline_script_aliases_counted_once(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    script = "".join(f"          echo {index}\n" for index in range(12))
    text = (
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps: &steps\n"
        f"      - name: 🔧 long\n        run: |\n{script}"
        "  b:\n    runs-on: ubuntu-24.04\n    steps: *steps\n"
    )
    target.write(".github/workflows/entry-w.yml", text)
    target.stage()
    assert [item["rule"] for item in report(target.check("--staged", "--json"))["findings"]] == [
        "clean.inline-script"
    ]


def test_shell_logic_in_a_workflow_run_is_a_finding_on_its_line(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    plain = ("plain", ["make build", "make test"])
    target.write(".github/workflows/entry-w.yml", workflow(plain))
    target.stage()
    assert rule_findings(target.check("--staged", "--json"), SHELL_LOGIC) == []
    logic = ("logic", ["set -e", 'if [ -f x ]; then make; fi'])
    target.write(".github/workflows/entry-w.yml", workflow(plain, logic))
    target.stage()
    assert rule_findings(target.check("--staged", "--json"), SHELL_LOGIC) == [(".github/workflows/entry-w.yml", 13, None)]


WAIVED_TEXTS = {
    "above-its-line": workflow(("waived", ["# nocheck: clean.inline-shell-logic -- vendored step", "a | b"])),
    "folded-header": workflow(("folded", ["make", "a | b"])).replace(
        "run: |", "run: >-  # nocheck: clean.inline-shell-logic -- vendored step"
    ),
}


@pytest.mark.parametrize("name", sorted(WAIVED_TEXTS))
def test_shell_logic_nocheck_waives_it(target, name):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(".github/workflows/entry-w.yml", WAIVED_TEXTS[name])
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert [item["rule"] for item in document["findings"]] == []
    assert [item["rule"] for item in document["nocheck"]] == [SHELL_LOGIC]


def indented(lines: list, indent: str) -> str:
    return "".join(f"{indent}{line}\n" for line in lines)


SCRIPT_FILES = {
    "tasks/main.yml": ("- name: long\n  ansible.builtin.shell: |\n", "    ", "", 2),
    "compose.yml": ("services:\n  app:\n    image: busybox:1.37\n    command: |\n", "      ", "", 4),
    "Dockerfile": ("FROM busybox:1.37\nRUN <<EOF\n", "", "EOF\n", 2),
}
INLINE = "clean.inline-script"
EMBEDDED = "clean.embedded-code"


def rule_findings(result, rule: str) -> list:
    return [(item["path"], item["line"], item["value"]) for item in report(result)["findings"] if item["rule"] == rule]


@pytest.mark.parametrize("path", sorted(SCRIPT_FILES))
def test_inline_script_limit_beyond_workflows(target, path):
    head, indent, tail, line = SCRIPT_FILES[path]
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(path, head + indented(ELEVEN, indent) + tail)
    target.stage()
    assert rule_findings(target.check("--staged", "--json"), INLINE) == []
    target.write(path, head + indented(TWELVE, indent) + tail)
    target.stage()
    assert rule_findings(target.check("--staged", "--json"), INLINE) == [(path, line, 12)]


def test_embedded_code_in_a_workflow_run(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(".github/workflows/entry-w.yml", workflow(("one", ["bash -lc '", "  a'"]), ("two", ["bash -lc '", "  a", "  b'"])))
    target.stage()
    assert rule_findings(target.check("--staged", "--json"), EMBEDDED) == [(".github/workflows/entry-w.yml", 12, 2)]


def test_embedded_code_nocheck_above_the_call_waives_that_call_only(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    script = "#!/bin/bash\n# nocheck: clean.embedded-code -- vendored installer\nbash -c '\n  a\n  b'\nsh -c '\n  c\n  d'\n"
    target.write("run.sh", script)
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert [(item["line"], item["value"]) for item in document["findings"] if item["rule"] == EMBEDDED] == [(6, 2)]
    assert document["nocheck"] == [{"path": "run.sh", "line": 2, "rule": EMBEDDED}]
    assert [item for item in document["findings"] if item["rule"] == "clean.unused-nocheck"] == []


def function_of_length(name: str, nloc: int) -> str:
    body = "".join(f"    total += {index}\n" for index in range(nloc - 3))
    return f"def {name}():\n    total = 0\n{body}    return total\n"


def test_function_limits(target, mode):
    target.write("seed.py", "x = 1\n")
    target.start_feature(mode)
    source = "\n\n".join(
        [
            branchy("ccn_ok", 9),
            branchy("ccn_over", 10),
            function_of_length("length_ok", 50),
            function_of_length("length_over", 51),
            "def params_ok(a, b, c, d, e):\n    return a + b + c + d + e\n",
            "def params_over(a, b, c, d, e, f):\n    return a + b + c + d + e + f\n",
        ]
    )
    target.write("limits.py", source)
    target.advance(mode)
    result = target.judge(mode, "--json")
    assert result.returncode == 1, result.stderr
    metric = [item for item in report(result)["findings"] if item["rule"] != CLONES]
    assert sorted((item["rule"], item["value"]) for item in metric) == [
        ("clean.complexity", 11),
        ("clean.function-length", 51),
        ("clean.parameters", 6),
    ]


def sum_function(name: str, parameters: str, terms: int) -> str:
    """
    Args:
        name: Function name.
        parameters: Parameter list text.
        terms: Number of added literals.

    Returns:
        A function of 8 + 2 * terms jscpd tokens with one parameter, one fewer without.
    """
    total = " + ".join(str(term) for term in range(1, terms + 1))
    return f"def {name}({parameters}):\n    return a + {total}\n"


@pytest.mark.deep("jscpd")
def test_clone_limit(target, tmp_path):
    fifty = sum_function("first", "a", 21)
    forty_nine = sum_function("second", "", 21)
    target.write("seed.py", "x = 0\n")
    target.start_feature("base")
    target.write("one.py", f"{fifty}\n\nx = 0\n\n\n{forty_nine}")
    target.write("two.py", f"y = 1\n\n\n{fifty}\n\nz = 2\n\n\n{forty_nine}")
    target.write(".jscpd.json", '{"ignore": ["**/*.py"]}\n')
    target.write("package.json", '{"jscpd": {"ignore": ["**/*.py"]}}\n')
    target.advance("base")
    expected = [("one.py", 1), ("two.py", 4)]
    for flags in (("--base", "main"), ("--all",)):
        found = report(target.check(*flags, "--json"))["findings"]
        assert sorted((i["path"], i["line"]) for i in found if i["rule"] == CLONES) == expected
    output = tmp_path / "raw"
    home = tmp_path / "home"
    home.mkdir()
    control = subprocess.run(
        ["jscpd", "--reporters", "json", "--output", str(output), "one.py", "two.py"],
        cwd=target.path,
        env={"PATH": os.environ["PATH"], "HOME": str(home)},
        capture_output=True,
        check=False,
    )
    assert control.returncode == 0
    raw = json.loads((output / "jscpd-report.json").read_text(encoding="utf-8"))
    assert raw["duplicates"] == []


MARKUP_RULES = ("clean.inline-script", "clean.inline-style", "clean.inline-handler")
MARKUP_FORMATS = [
    "page.html",
    "page.htm",
    "page.xhtml",
    "page.html.j2",
    "page.html.twig",
    "page.php",
    "page.phtml",
    "page.svg",
    "page.md",
    "page.mdx",
    "page.vue",
    "page.svelte",
]
ISLANDS = (
    f'<script type="application/json">{{"a": "{"x" * 700}"}}</script>\n'
    + '<script type="importmap">\n' + "{}\n" * 20 + "</script>\n"
    + '<script src="app.js"></script>\n'
)


def style_block(lines: int, opening: str) -> str:
    return opening + "\n" + "".join(f".c{index} {{ color: red; }}\n" for index in range(lines)) + "</style>\n"


def markup_page(style_lines: int, script_characters: int, declarations: int, handler: str) -> str:
    inline = ";".join(f"p{index}:1" for index in range(declarations))
    return (
        f'<button{handler} style="{inline}">go</button>\n'
        + style_block(style_lines, "<style>")
        + f"<script>{'x' * script_characters}</script>\n"
    )


def markup_findings(result) -> list:
    return sorted(
        (item["rule"], item["path"], item["line"], item["value"])
        for item in report(result)["findings"]
        if item["rule"] in MARKUP_RULES
    )


def markup_check(target) -> list:
    return markup_findings(target.check("--all", "--json", *(flag for rule in MARKUP_RULES for flag in ("--rule", rule))))


def test_markup_blocks_and_attributes_alike_in_every_format(target):
    for path in MARKUP_FORMATS:
        target.write(f"hit/{path}", markup_page(12, 601, 4, ' onclick="x()"'))
        target.write(f"clean/{path}", markup_page(11, 600, 3, "") + ISLANDS)
    target.write("hit/notes.j2", markup_page(12, 601, 4, ' onclick="x()"'))
    target.commit()
    expected = [("clean.inline-handler", 1, None), ("clean.inline-style", 1, 4), ("clean.inline-style", 2, 12), ("clean.inline-script", 16, 601)]
    assert markup_check(target) == sorted((rule, f"hit/{path}", line, value) for path in MARKUP_FORMATS for rule, line, value in expected)


@pytest.mark.parametrize(("lines", "expected"), [(12, [("clean.inline-style", "page.html", 1, 12)]), (11, [])])
def test_a_html_style_of_twelve_logical_lines_is_one_finding_and_eleven_none(target, lines, expected):
    target.write("page.html", style_block(lines, "<style>"))
    target.commit()
    assert markup_check(target) == expected


@pytest.mark.parametrize(("lines", "size", "expected"), [(12, 601, [("clean.inline-script", "page.html", 15, 601), ("clean.inline-style", "page.html", 1, 12)]), (11, 600, [])])
def test_a_comment_mark_in_a_string_hides_neither_a_style_nor_a_script(target, lines, size, expected):
    script = "const glob = 'src/**';"
    target.write("page.html", style_block(lines - 1, '<style>\n.a::before { content: "/*"; }') + f"<script>{script}{'x' * (size - len(script))}</script>\n")
    target.commit()
    assert markup_check(target) == expected


def script_block(lines: int, opening: str) -> str:
    return opening + "\n" + "".join(f"call{index}();\n" for index in range(lines)) + "</script>\n"


def test_a_page_with_the_measured_skills_index_blocks_flags_the_three_large_ones(target):
    page = (
        style_block(543, '<style nonce="{{ nonce }}">')
        + script_block(189, '<script nonce="{{ nonce }}">')
        + script_block(103, '<script nonce="{{ nonce }}">')
        + script_block(11, '<script nonce="{{ nonce }}">')
        + script_block(2, '<script nonce="{{ nonce }}">')
    )
    target.write("orchestrator/templates/index.html.j2", page)
    target.commit()
    path = "orchestrator/templates/index.html.j2"
    assert markup_check(target) == [
        ("clean.inline-script", path, 546, 189),
        ("clean.inline-script", path, 737, 103),
        ("clean.inline-style", path, 1, 543),
    ]


def test_a_jinja_page_measures_its_blocks_with_template_tags_as_text(target):
    includes = "".join(f'{{% include "part{index}.js" %}}\n\n' for index in range(12))
    page = (
        style_block(12, '<style nonce="{{ nonce }}">')
        + '<script nonce="{{ nonce }}" type="application/json">{{ state | tojson }}</script>\n'
        + f'<script nonce="{{{{ nonce }}}}">\n{includes}</script>\n'
        + '<script nonce="{{ nonce }}">\n' + "a();\n" * 11 + "</script>\n"
    )
    target.write("templates/index.html.j2", page)
    target.commit()
    assert markup_check(target) == [
        ("clean.inline-script", "templates/index.html.j2", 16, 12),
        ("clean.inline-style", "templates/index.html.j2", 1, 12),
    ]


def test_inline_style_nocheck_above_the_tag_waives_that_block_only(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    style = style_block(12, "<style>")
    target.write("page.html", "<!-- nocheck: clean.inline-style -- vendored widget theme -->\n" + style + style)
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert [(item["rule"], item["line"]) for item in document["findings"]] == [("clean.inline-style", 16)]
    assert document["nocheck"] == [{"path": "page.html", "line": 1, "rule": "clean.inline-style"}]
