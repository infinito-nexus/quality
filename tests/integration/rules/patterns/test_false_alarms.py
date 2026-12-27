import pytest

from tests.integration.support import findings_of_rule

DEFAULT_VALUE = "clean.default-value"
SHELL_LINT = "coding.shell-lint"
UNUSED_IMPORT = "coding.unused-import"
LIBRARY = "#!/bin/bash\n# greet and colour stand in this comment alone\ninstall() {\n  fetch\n  echo \"${MODE}\"\n}\n"
SOURCING = "#!/bin/bash\n. {source}\nfetch() {{ echo canned; }}\nMODE=fast\ninstall\nexit 0\n"


def hits(target, rule: str, files: dict) -> list:
    """
    Args:
        target: Repository the files go into.
        rule: Rule to read.
        files: Path to content.

    Returns:
        The path and line of each finding of that rule on a commit of the
        files.
    """
    for path, text in files.items():
        target.write(path, text)
    target.commit()
    return findings_of_rule(target.check("--all", "--json"), rule)


@pytest.mark.parametrize("source", ["../lib/tool.sh", "lib/tool.sh", '"$HERE/../lib/tool.sh"'])
def test_a_name_the_sourced_script_uses_is_not_reported_unused(target, source):
    files = {"lib/tool.sh": LIBRARY, "check/run.sh": SOURCING.format(source=source)}
    assert hits(target, SHELL_LINT, files) == []


MENTIONS = {
    "message": 'echo "cannot read mode"',
    "option": "build --mode fast",
    "comment": "echo ready # sets the $mode",
    "escaped": 'echo "set \\$mode first"',
    "assignment": "mode=slow",
    "own-local": 'show() {\n  local mode=$1\n  echo "$mode"\n}',
}


@pytest.mark.parametrize("name", sorted(MENTIONS))
def test_a_variable_the_sourced_script_does_not_read_is_reported_unused(target, name):
    library = f"#!/bin/bash\n{MENTIONS[name]}\n"
    script = "#!/bin/bash\n. ../lib/tool.sh\nmode=fast\n"
    assert ("check/run.sh", 3) in hits(target, SHELL_LINT, {"lib/tool.sh": library, "check/run.sh": script})


def test_the_target_path_of_a_sourced_link_uses_no_name(target):
    (target.path / "lib").mkdir()
    (target.path / "lib" / "tool.sh").symlink_to("$mode/tool.sh")
    assert hits(target, SHELL_LINT, {"check/run.sh": "#!/bin/bash\n. ../lib/tool.sh\nmode=fast\n"}) == [("check/run.sh", 3)]


@pytest.mark.parametrize(
    "line",
    [
        'echo "greet done"',
        "greet() { echo hello; }",
        "echo ready # greet",
        "cat <<HELP\n  greet   say hello\nHELP",
        'case "$1" in\n  stop|greet) echo known ;;\nesac',
        'names=(\n  greet\n)\necho "${names[@]}"',
        "docker compose run \\\n  greet",
    ],
)
def test_a_function_the_sourced_script_does_not_call_is_reported_unused(target, line):
    script = "#!/bin/bash\n. ../lib/tool.sh\ngreet() { echo hi; }\nexit 0\n"
    found = hits(target, SHELL_LINT, {"lib/tool.sh": f"#!/bin/bash\n{line}\n", "check/run.sh": script})
    assert found == [("check/run.sh", 3)]


CALLING = {
    "trap": "trap 'greet' EXIT",
    "trap-options-end": "trap -- 'greet' EXIT",
    "trap-options-end-double": 'trap -- "greet" EXIT',
    "trap-options-end-bare": "trap -- greet EXIT",
    "trap-options-end-group": "trap -- '{ greet; }' EXIT",
    "sh-c": "sh -c 'greet'",
    "bash-ec": "bash -ec 'greet'",
    "bash-euxc": 'bash -euxc "greet"',
    "bash-Eec": "bash -Eec 'greet'",
}
NOT_CALLING = {
    "trap-message": "trap -- 'echo greet' EXIT",
    "trap-signal": "trap -- '' greet",
    "bundle-without-c": "bash -eu 'greet'",
    "bundle-message": "bash -ec 'echo greet'",
    "long-option": "bash --exec 'greet'",
}


def beside_library(target, line: str) -> list:
    """
    Args:
        target: Repository the files go into.
        line: What the sourced library does.

    Returns:
        The findings on a script that defines greet and sources that library.
    """
    script = "#!/bin/bash\n. ../lib/tool.sh\ngreet() { echo hi; }\nexit 0\n"
    return hits(target, SHELL_LINT, {"lib/tool.sh": f"#!/bin/bash\n{line}\n", "check/run.sh": script})


@pytest.mark.parametrize("name", sorted(CALLING))
def test_a_function_the_sourced_script_runs_from_a_text_is_called(target, name):
    assert beside_library(target, CALLING[name]) == []


@pytest.mark.parametrize("name", sorted(NOT_CALLING))
def test_a_function_only_named_in_such_a_text_is_reported_unused(target, name):
    assert ("check/run.sh", 3) in beside_library(target, NOT_CALLING[name])


@pytest.mark.parametrize("source", ["./missing.sh", '"$1"', "/etc/os-release"])
def test_an_unused_name_beside_a_source_outside_the_repository_is_reported(target, source):
    found = hits(target, SHELL_LINT, {"lib/tool.sh": LIBRARY, "run.sh": SOURCING.format(source=source)})
    assert {("run.sh", 3), ("run.sh", 4)} <= set(found)


SETTING = {
    "plain": "plain=1",
    "added": "added+=x",
    "item": "item[1]=x",
    "exported": "export exported",
    "listed": "readonly other=1 listed=2",
    "asked": "IFS= read -r first \\\n  asked",
    "rows": "mapfile -t rows <list",
    "looped": "for looped in a b; do :; done",
    "printed": "printf -v printed x",
    "option": 'while getopts "ab:" option; do :; done',
    "missing": ': "${missing:=1}"',
    "counted": "((counted += 1))",
    "opened": "exec {opened}>log",
}
READING = "#!/bin/bash\n. \"$HERE/../lib/near.sh\"\n" + "".join(f'echo "${name}"\n' for name in [*SETTING, "nobody"])


def test_a_name_a_sourced_script_sets_is_known_whatever_lies_between_the_two(target):
    files = {
        "check/run.sh": READING,
        "lib/near.sh": "#!/bin/bash\nif true; then . ./far.sh; fi\n",
        "lib/far.sh": "#!/bin/bash\n" + "\n".join(SETTING.values()) + "\n",
    }
    alone = hits(target, SHELL_LINT, files)
    unset = ("check/run.sh", len(READING.splitlines()))
    assert [found for found in alone if found[0] == "check/run.sh"] == [unset]
    between = {f"{folder}/{row}.sh": "#!/bin/bash\necho ready\n" for folder in ("d", "lib/g") for row in range(25)}
    assert hits(target, SHELL_LINT, between) == alone


@pytest.mark.parametrize("line", ["printf 'cannot read mode'", "build --mode=fast", "echo mode", "# mode=fast", "for word in mode; do :; done"])
def test_a_name_the_sourced_script_only_mentions_is_reported_unassigned(target, line):
    script = "#!/bin/bash\n. ../lib/tool.sh\necho \"$mode\"\n"
    assert ("check/run.sh", 3) in hits(target, SHELL_LINT, {"lib/tool.sh": f"#!/bin/bash\n{line}\n", "check/run.sh": script})


WRITTEN_OUT = {
    "test-and-call": """printf '%s\\n' '[ -r "$HOME/.toolrc" ] && . "$HOME/.toolrc"' >> "$1"\n""",
    "exported": """echo 'export TOOL_HOME="$HOME/.tool"' >> "$1"\n""",
    "stub-script": """printf '%s' '#!/bin/sh\nfor word in "$@"; do\n  echo "$word"\ndone\nexit "${CODE:-0}"\n' > "$1"\n""",
    "markdown-quotes": """today="$(date)"\necho 'run `tool list` first' "$today"\n""",
}
FORGOTTEN = {
    "name": "name=$1\necho 'Hello $name'\n",
    "json": """name=$1\necho '{"name": "$name"}'\n""",
    "json-list": """name=$1\necho '{"names": [ "$name" ]}'\n""",
    "assignment": "name=$1\necho 'NAME=$name'\n",
    "substitution": "echo 'built on $(date)'\n",
    "usage": "echo 'Usage: $0 [ -v ] FILE'\n",
    "empty-column": "name=$1\necho '$name;;$name'\n",
    "sentence": "name=$1\necho 'Backup of $name done; then restart; do not wait; exit'\n",
    "status": "code=$1\necho 'exit $code'\n",
    "remote-test": "file=$1\nkubectl exec web -- sh -c '[ -f \"$file\" ] || touch \"$file\"'; echo 'at $file'\n",
    "remote-loop": "folder=$1\nsu - app -c 'for f in $folder/*; do rm \"$f\"; done'; echo 'at $folder'\n",
    "watched": "text=$1\nwatch -n 5 'echo \"$text\"'; echo 'at $text'\n",
    "remote-command": "folder=$1\nsu - deploy -c 'cd $folder && make'; echo 'at $folder'\n",
    "arithmetic": """n=$((1 + 2))\necho 'built on `date`' "$n"\n""",
    "backticks": "echo 'built on `date`'\n",
    "backtick-script": "day=`date`\necho 'built on `date`' \"$day\" \"$(id)\"\n",
}


@pytest.mark.parametrize("name", sorted(WRITTEN_OUT))
def test_shell_code_and_markdown_in_single_quotes_are_no_forgotten_expansion(target, name):
    assert hits(target, SHELL_LINT, {"run.sh": "#!/bin/bash\n" + WRITTEN_OUT[name]}) == []


@pytest.mark.parametrize("name", sorted(FORGOTTEN))
def test_a_message_that_misses_its_expansion_is_reported(target, name):
    script = "#!/bin/bash\n" + FORGOTTEN[name]
    line = 1 + next(row for row, text in enumerate(script.split("\n")) if "echo '" in text)
    assert ("run.sh", line) in hits(target, SHELL_LINT, {"run.sh": script})


CONDITIONS = [
    "port.open || 'tls' in port || 'quic' in port",
    "job.stopped || 3 === job.state",
    "size.free || 1 < size.used",
    "user.admin || ['owner', 'editor'].includes(user.role)",
    "box.closed || 'lid' in box && box.locked",
]
FALLBACKS = [
    "options.edge || 'top'",
    "options.wait || 2 * 45000",
    "options.label || ['a', 'b'].join(',')",
    "options.label || `size ${options.size === 1}`",
    "options.edge || 'top' || 'left' === edge",
]


@pytest.mark.parametrize("suffix", ["js", "ts", "tsx"])
def test_a_condition_behind_or_is_no_default_value(target, suffix):
    rows = [f"export const row{index} = {text};\n" for index, text in enumerate([*CONDITIONS, *FALLBACKS])]
    path = f"web.{suffix}"
    expected = [(path, len(CONDITIONS) + index) for index in range(1, len(FALLBACKS) + 1)]
    assert hits(target, DEFAULT_VALUE, {path: "".join(rows)}) == expected


LOOKUPS = (
    'page = client.get("/start", "https://shop.example")\n'
    'page = client.get(f"/item/{number}", f"http://{host}")\n'
    "owner = session.get(Owner, owner_id)\n"
    "owner = self.db.get(models.Owner, 7)\n"
    'if parser.has_option("mail", "sender"):\n'
    '    sender = parser.get("mail", "sender")\n'
    'elif parser.has_option("mail", "robot"):\n'
    '    sender = parser.get("mail", "robot")\n'
)
MAPPINGS = (
    'link = settings.get("link", "https://shop.example")\n'
    'visits = web.session.get("visits", 0)\n'
    "handler = handlers.get(Owner, fallback)\n"
    'mode = parser.get("mode", "fast")\n'
    'page = pages.get("/start", "home")\n'
    'link = redirects.get("/start", "https://shop.example/")\n'
    'theme = session.get(Keys.Theme, "light")\n'
    'if parser.has_option("mail", "sender"):\n    host = os.environ.get("MAIL_HOST", "localhost")\n'
)


def test_a_get_that_reads_no_mapping_has_no_default_value(target):
    assert hits(target, DEFAULT_VALUE, {"app.py": LOOKUPS}) == []


def test_a_get_that_reads_a_mapping_reports_its_default_value(target):
    found = hits(target, DEFAULT_VALUE, {"app.py": LOOKUPS + MAPPINGS})
    rows = [row for row, line in enumerate((LOOKUPS + MAPPINGS).split("\n"), 1) if row > LOOKUPS.count("\n") and ".get(" in line]
    assert found == [("app.py", row) for row in rows]


PASSING_ON = {
    "src/shop/__init__.py": "from .cart import Cart\n",
    "src/shop/pay/__init__.py": "from shop.pay.card import Card\n",
    "src/shop/pay/card.py": "class Card:\n    pass\n",
    "src/shop/cart.py": "class Cart:\n    pass\n",
    "src/shop/tax/__init__.py": 'from .about import __author__\nfrom .rate import rate\n\n__all__ = ["rate"]\n',
    "src/shop/tax/about.py": '__author__ = "Shop"\n',
    "src/shop/tax/rate.py": "rate = 1\n",
    "src/shop/portable.py": "from json import (\n    dumps,  # (compact)\n    loads as parse,\n)\n",
    "src/shop/order.py": "from .portable import dumps\n\nprint(dumps(1))\n",
    "tests/test_order.py": "from shop.portable import (\n    parse,  # (strict)\n)\n\nprint(parse(b'1'))\n",
}


def test_an_import_another_file_takes_from_there_is_used(target):
    assert hits(target, UNUSED_IMPORT, PASSING_ON) == []


def test_an_import_a_file_with_a_byte_order_mark_takes_is_used(target):
    order = "\ufeff" + PASSING_ON["src/shop/order.py"]
    assert hits(target, UNUSED_IMPORT, PASSING_ON | {"src/shop/order.py": order}) == []


def test_an_import_nobody_takes_from_there_is_reported(target):
    leftovers = {
        "src/shop/__init__.py": "import os\n\nfrom .cart import Cart\n",
        "src/shop/portable.py": "from json import dumps, load\n",
        "tools/portable.py": "from json import dumps\n",
        "tests/test_order.py": "from shop.missing import load\n\nprint(load)\n",
    }
    found = hits(target, UNUSED_IMPORT, PASSING_ON | leftovers)
    assert found == [("src/shop/__init__.py", 1), ("src/shop/portable.py", 1), ("tools/portable.py", 1)]


UNOFFERED = {
    "wrapper-package": {"app/__init__.py": "", "app/logging/__init__.py": "from logging import Handler\n"},
    "wrapper-module": {
        "app/__init__.py": "",
        "app/typing.py": "from typing import Any\n",
        "app/order.py": "from typing import Any\n\nprint(Any)\n",
    },
    "inside-a-function": {"shop/__init__.py": "def start():\n    from .routes import helper\n", "shop/routes.py": "helper = 1\n"},
    "stated-offer": {
        "shop/__init__.py": 'from .cart import Cart, helper\n\n__all__ = ["Cart"]\n',
        "shop/cart.py": "class Cart:\n    pass\n\n\nhelper = 1\n",
    },
    "wrapper-beside-its-user": {
        "api/celery.py": "from celery import Celery, shared_task\n\napp = Celery()\n",
        "api/tasks.py": "from celery import shared_task\n\nprint(shared_task)\n",
    },
    "from-the-parent": {"shop/__init__.py": "", "shop/pay/__init__.py": "from ..tools import helper\n", "shop/tools.py": "helper = 1\n"},
}


@pytest.mark.parametrize("name", sorted(UNOFFERED))
def test_an_import_that_offers_nothing_is_reported(target, name):
    assert len(hits(target, UNUSED_IMPORT, UNOFFERED[name])) == 1


@pytest.mark.parametrize("text", ['"""a\rb"""\nfrom json import load\n', "import os\r\r\nfrom json import load\r\r\n"])
def test_an_unused_import_behind_a_stray_carriage_return_is_reported(target, text):
    (target.path / "app.py").write_bytes(text.encode())
    found = hits(target, UNUSED_IMPORT, {"other.py": "from app import dump\n\nprint(dump)\n"})
    assert {path for path, _line in found} == {"app.py"}
