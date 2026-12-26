import pytest

from tests.integration.rules.patterns.support import assert_hit_and_control
from tests.integration.support import findings_of_rule

CASES = [
    ("coding.make-missing-target", "Makefile", ".PHONY: a\na:\n\t$(MAKE) gone\n", ".PHONY: a b\na:\n\t$(MAKE) b\nb:\n\techo\n", 3),
    ("coding.make-phony", "Makefile", "a:\n\techo\n", ".PHONY: a\na:\n\techo\n", 1),
    ("coding.make-phony", "rules.mk", ".PHONY: a gone\na:\n\techo\n", ".PHONY: a\na:\n\techo\n", 1),
    ("convention.make-target-order", "Makefile", "a:\nc:\nb:\n", "a:\nb:\nc:\n", 3),
    ("convention.make-comment-schema", "Makefile", "# Does a.\n# And more.\na:\n", "# Does a.\n# Note: more.\na:\n", 2),
    ("coding.env-file-syntax", "web.env", "A=1\nB: 2\n", "A=1\nB=2\n", 2),
    ("coding.env-file-syntax", ".env.production", "A=1 # one\n", "# one\nA=1\n", 1),
    ("coding.env-file-syntax", "roles/a/templates/env.j2", "A={{ a }}\nB: {{ b }}\n", "A={{ a }}\nB={{ b }}\n", 2),
    ("convention.env-key-order", "web.env", "B=1\nA=2\n", "A=2\nB=1\n", 2),
    ("convention.env-comment-lines", "web.env", "# one\n# two\nA=1\n", "# one\nA=1\n", 3),
    ("convention.env-comment-lines", "env/web.env", "A=1\n", "# one\nA=1\n", 1),
    ("coding.unused-global", "app.py", "__all__ = ['run']\nLIMIT = 3\n", "__all__ = ['run', 'LIMIT']\nLIMIT = 3\n", 2),
    ("coding.unused-import", "app.py", "from shared import mask as mask\n", "from shared import mask as mask\n\nmask()\n", 1),
    ("coding.unused-local", "app.py", "def f():\n    _name = g()\n", "def f():\n    _name = g()\n    return _name\n", 2),
    ("coding.python-shebang", "tools/run", "#!/usr/bin/python3\nx = 1\n", "#!/usr/bin/env python3\nx = 1\n", 1),
    ("coding.python-shebang", "library/ping.py", "#!/usr/bin/env python3\nimport ansible\n", "#!/usr/bin/python\nimport ansible\n", 1),
    ("coding.css-split-var-fallback", "app.css", "a {\n  color: var(--a, 0 0 ) red;\n}\n", "a {\n  color: var(--a, 0 0 red);\n  left: var(--b,);\n}\n", 2),
    ("coding.css-split-var-fallback", "wide.css", "a { width: calc(var(--a, 1px ) 2px); }\n", "a { width: calc(var(--a, 1px ) + 2px); color: var(--a, red ); }\n", 1),
    ("coding.css-split-var-fallback", "app.scss", "a { color: var(--a, ) red; }\n", "a { color: var(--a, rgba(var(--b), 0.3)); }\n", 1),
    ("coding.css-vendor-pseudo-list", "app.css.j2", "a {}\n.b, ::-moz-selection { color: {{ c }}; }\n", "a {}\n.b { color: {{ c }}; }\n", 2),
    ("coding.jinja-leaked-expression", "app.css.j2", "{{ a }}\n:where(' ~ scope ~ ') {}\n", "{{ a }}\n:where({{ '.' ~ scope ~ '-x' }}) {}\n", 2),
    ("coding.syntax-error", "app.conf.j2", "a {{ b }}\n{% if b %}\n{{ c | }}\n{% endif %}\n", "a {{ b }}\n{% if b %}\n{{ c | d }}\n{% endif %}\n", 3),
    ("coding.syntax-error", "web.env.jinja2", "A={{ a }\n", "A={{ a }}\n", 1),
    ("coding.env-empty-fallback", "app.js", "const base = process.env.BASE || '';\n", "const base = process.env.BASE || '';\nif (!base) throw new Error('BASE');\n", 1),
    ("coding.env-empty-fallback", "app.ts", "const base: string = process.env.BASE ?? '';\n", "const base: string = need(process.env.BASE);\n", 1),
    ("coding.playwright-ignored-timeout", "app.js", "const a = await page\n  .locator('b')\n  .isVisible({ timeout: 5 });\n", "await a.isChecked({ timeout: 5 });\nawait a.isVisible({ strict: true });\n", 3),
    ("coding.playwright-ignored-timeout", "app.ts", "await a.isHidden({ timeout });\n", "await a.isHidden();\n", 1),
    ("clean.static-template", "roles/app/templates/site.conf.j2", "listen 80;\n", "listen {{ port }};\n", None),
    ("coding.sh-pipefail", "app.py", "ARGV = ['sh', '-c', 'set -o pipefail; a | b']\n", "ARGV = ['bash', '-c', 'set -o pipefail; a | b']\n", 1),
    ("coding.sh-pipefail", "tasks/main.yml", "- command:\n    argv: [sh, -c, 'set -o pipefail; a | b']\n", "- command:\n    argv: [bash, -c, 'set -o pipefail; a | b']\n", 1),
    ("coding.dnf-no-assume-yes", "tasks/main.yml", "- name: a\n  command: dnf install a\n", "- name: a\n  command: dnf install -y a\n", 2),
    ("coding.shell-not-executable", "scripts/run.sh", "#!/bin/sh\necho\n", "echo\n", None),
    ("clean.self-path-reference", "docs/setup.md", "# Setup\n\nSee docs/setup.md.\n", "# Setup\n\nSee docs/start.md.\n", 3),
    ("test.empty-test-file", "tests/unit/test_app.py", "import app\n", "def test_app():\n    pass\n", None),
    ("test.empty-test-file", "roles/app/tests/unit/python/test_app.py", "import app\n", "def test_app():\n    pass\n", None),
]


@pytest.mark.parametrize("case", CASES, ids=[f"{case[0]}-{index}" for index, case in enumerate(CASES)])
def test_a_source_rule_hits_its_line_and_not_the_control_nor_a_waived_line(target, case):
    assert_hit_and_control(target, case)
    rule, path, hit = case[:3]
    target.write(path, hit)
    target.write(".qualityignore.yml", f"- rule: {rule}\n  paths: [{path}]\n  reason: kept as it is\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), rule) == []


def test_make_goals_of_scripts_and_workflows_are_looked_up_in_the_makefile(target):
    target.write("Makefile", ".PHONY: build\nbuild:\n\techo\n")
    target.write("run.sh", "#!/bin/bash\nmake build\nmake gone\nmake gone # nocheck: coding.make-missing-target -- made by the next release\n")
    target.write(".github/workflows/ci.yml", "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: make build\n      - run: make gone\n")
    target.write("tools/makefile/helper.py", "def b():\n    return 1\n")
    target.write("tools/makefile/Makefile", "loose:\n\techo\n")
    target.write("Makefile.j2", "{{ name }}:\n\t$(MAKE) gone\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert findings_of_rule(result, "coding.make-missing-target") == [(".github/workflows/ci.yml", 7), ("run.sh", 3)]
    assert findings_of_rule(result, "coding.make-phony") == [("tools/makefile/Makefile", 1)]


def test_make_goals_an_agent_guide_names_are_looked_up_in_the_makefile(target):
    target.write("Makefile", "include more.mk\n.PHONY: build\nbuild:\n\techo\n")
    target.write("more.mk", ".PHONY: lint\nlint:\n\techo\n")
    text = "# Guide\n\nRun `make build`, `make lint` or `make <target>`, and make haste.\nNever run `make gone`.\n\n```bash\nmake lost\n```\n"
    guides = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
    for path in (*guides, "docs/guide.md"):
        target.write(path, text)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.make-missing-target") == [(path, line) for path in guides for line in (4, 7)]


def test_a_file_of_another_format_is_no_env_file(target):
    target.write(".env.json", '{"a": 1}\n')
    target.write("env.md", "# Env\n")
    target.write("roles/a/templates/virtualenv.j2", "pip install {{ name }}\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.env-file-syntax") == []


def test_a_name_another_module_takes_is_used(target):
    target.write("pkg/settings.py", "from shared import mask as mask\n\n__all__ = ['run']\nLIMIT = 3\nDEPTH = 4\nWIDTH = 5\nHEIGHT = 6\n")
    target.write("pkg/names.py", "from shared import cover as cover\n")
    target.write("pkg/app.py", "import settings\nfrom .settings import LIMIT, mask\nfrom .names import cover\nfrom other import HEIGHT\n\nprint(LIMIT, mask, cover, HEIGHT, settings.DEPTH)\n")
    target.write("tests/test_app.py", "from unittest.mock import patch\n\n\n@patch('pkg.settings.WIDTH', 1)\ndef test_app():\n    pass\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert findings_of_rule(result, "coding.unused-global") == [("pkg/settings.py", 7)]
    assert findings_of_rule(result, "coding.unused-import") == []


def test_a_name_taken_from_a_package_is_used(target):
    target.write("pkg/deep/__init__.py", "__all__ = ['run']\nDEPTH = 1\nWIDTH = 2\nHEIGHT = 3\n")
    target.write("pkg/deep/near.py", "from . import DEPTH\n\nprint(DEPTH)\n")
    target.write("far.py", "from pkg.deep import WIDTH\n\nprint(WIDTH)\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.unused-global") == [("pkg/deep/__init__.py", 4)]


def test_a_typed_package_hands_a_repeated_name_on(target):
    target.write("lib/typed/py.typed", "")
    target.write("lib/typed/api.py", "from ._impl import run as run\n")
    target.write("lib/plain/api.py", "from ._impl import run as run\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.unused-import") == [("lib/plain/api.py", 1)]


def test_an_object_a_program_looks_up_by_name_is_used(target):
    target.write("pkg/web.py", "__all__ = ['build']\napp = build()\nother = build()\nserved = build()\n")
    target.write("Dockerfile", 'CMD ["gunicorn", "pkg.web:served"]\n')
    target.write("run.py", "import uvicorn\n\nuvicorn.run('pkg.web:app')\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.unused-global") == [("pkg/web.py", 3)]


def test_python_names_its_interpreter_in_one_way(target):
    target.write("tools/unbuffered", "#!/usr/bin/env -S python3 -u\nx = 1\n")
    target.write("library/ping.py", "#!/usr/bin/python\nimport ansible\n")
    target.write("library/plain.py", "#!/usr/bin/python\nx = 1\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.python-shebang") == [("library/plain.py", 1)]


def test_only_a_script_in_a_program_folder_needs_the_execute_bit(target):
    for path in ("scripts/run.sh", "lib/run.sh", "scripts/ready.sh"):
        target.write(path, "#!/bin/sh\necho\n")
    target.write("scripts/run.sh.j2", "#!/bin/sh\n{{ body }}\n")
    (target.path / "scripts/ready.sh").chmod(0o755)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.shell-not-executable") == [("scripts/run.sh", None)]


def test_a_file_may_name_itself_where_it_has_to(target):
    target.write(".github/workflows/ci.yml", "# .github/workflows/ci.yml\non:\n  push:\n    paths:\n      - .github/workflows/ci.yml\n  pull_request:\n    paths: ['.github/workflows/ci.yml']\nenv:\n  KEY: ${{ hashFiles('.github/workflows/ci.yml') }}\n")
    target.write("docs/plan.yml", "paths:\n  - docs/plan.yml\n")
    target.write("docs/log.md", f"https://host/a/b/blob/{'0a' * 20}/docs/log.md\n")
    target.write(".github/CODEOWNERS", "* @owner\n.github/CODEOWNERS @owner\n")
    target.write("root.md", "See root.md.\n")
    (target.path / "docs/link.md").symlink_to("../docs/link.md")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "clean.self-path-reference") == [(".github/workflows/ci.yml", 1), ("docs/plan.yml", 2)]


def test_python_templates_and_own_delimiters_leak_nothing(target):
    target.write("app.py.j2", "A = 'a' if B else 'c'\n")
    target.write("app.conf.j2", "#jinja2: variable_start_string: '[%', variable_end_string: '%]'\n[% 'a' ~ b ~ 'c' %]\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.jinja-leaked-expression") == []
