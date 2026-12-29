import pytest

from tests.integration.support import findings_of_rule

RULE = "coding.shell-lint"
HEAD = "#!/bin/bash\n"
OTHER = f"{HEAD}mode=fast\nexport mode\n"
READING = [
    "local n=${#mode}",
    "local n=$((mode + 1))",
    "export n=$(cat mode)",
    "declare n=${!mode}",
    'local text="usage: mode=fast"',
    'export text="mode=1"',
    'local n; echo "mode=1"',
    'echo "$mode"',
    'echo "$((mode + 1))"',
    "(( mode > 1 ))",
    "(( 1 + + mode ))",
    "(( 1 - - mode ))",
    'export copy="$mode"',
    "export copy=$mode",
    '[ -f "$mode" ]',
    '[ "$mode" = x ]',
    'echo "${mode%x}"',
]
MENTIONING = [
    "printf '%s\\n' 'mode=fast'",
    'echo "mode=fast"',
    'echo "set mode=$1 first"',
    "echo '${mode:=1}'",
    'echo "\\${mode:=1}"',
    'echo "looking for mode"',
    "echo 'export mode=1' >>\"$1\"",
]
CHECKING = [': "${mode:?}"', 'echo "${mode:-none}"', '[ -n "$mode" ] && echo set', '[[ $mode && $1 ]]', '[ -z "${mode}" ]']
SETTING = [
    ': "${mode:=1}"',
    ': "${mode=1}"',
    "echo \"it's ${mode:=1} isn't\"",
    'echo "$((mode = 1))"',
    "((mode++))",
    "(( ++mode ))",
    "(( ++ mode ))",
    "(( -- mode ))",
    "(( n = 1, --\tmode ))",
    'export "mode=$1"',
    'eval "mode=$1"',
    'let "mode=1"',
    "trap 'mode=1' EXIT",
    "text='a'; mode=1; rest='b'",
    'text="$(cat "$1")"; mode="x"',
    "awk '{\n  print }' \"$1\"; mode='b'",
    "read -rp 'name: ' mode",
    'while getopts "ab:" mode; do :; done',
    'while getopts "$1" mode; do :; done',
    'getopts ":ab:${1}" mode',
    'case $1 in a) export "mode=$1" ;; esac',
    'if ! eval "mode=$1"; then exit 1; fi',
    'command eval "mode=$1"',
    "IFS=' ' eval 'mode=$1'",
    '\\eval "mode=$1"',
    'export "text=1" "mode=2"',
    "awk '{\n  print }' \"$1\"; mode=1; awk '{\n  print }' \"$1\"",
]


def unassigned(target, libraries: list) -> list:
    """
    Args:
        target: Repository the files go into.
        libraries: What a script does that is committed before the one that
            sources it, so the check of the staged change does not read it.

    Returns:
        Those of them whose script reads `mode` as unassigned.
    """
    for index, line in enumerate(libraries):
        target.write(f"lib/{index}.sh", f"{HEAD}{line}\n")
    target.commit()
    for index in range(len(libraries)):
        target.write(f"run/{index}.sh", f'{HEAD}. "$HERE/../lib/{index}.sh"\necho "$mode"\n')
    target.stage()
    found = findings_of_rule(target.check("--staged", "--rule", RULE, "--json"), RULE)
    return [line for index, line in enumerate(libraries) if (f"run/{index}.sh", 3) in found]


def test_a_name_a_script_outside_the_change_only_reads_or_mentions_is_unassigned(target):
    assert unassigned(target, READING + MENTIONING) == READING + MENTIONING


def test_a_name_a_script_outside_the_change_sets_or_checks_is_assigned(target):
    assert unassigned(target, CHECKING + SETTING) == []


@pytest.mark.parametrize(
    ("line", "found"),
    [
        (". ./lib.sh # ./other.sh", [3]),
        (". ./lib.sh ./other.sh", [3]),
        ("# shellcheck source=lib.sh disable=SC1090 # ./other.sh", [3]),
        (". ./other.sh # ./lib.sh", []),
        (". ./lib.sh; . ./other.sh", []),
        ('. "$(dirname "$0")/other.sh"', []),
        ('. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"/other.sh >/dev/null', []),
        (". -- ./other.sh", []),
        ("# shellcheck source=./other.sh", []),
        (". `dirname $0`/other.sh", []),
        ('. "`dirname "$0"`/other.sh"', []),
        (". ${DIR:-/a b}/other.sh", []),
    ],
)
def test_only_the_file_name_of_a_source_command_is_sourced(target, line, found):
    target.write("lib.sh", f"{HEAD}echo ready\n")
    target.write("other.sh", OTHER)
    target.commit()
    target.write("run.sh", f'{HEAD}{line}\necho "$mode"\n')
    target.stage()
    hits = findings_of_rule(target.check("--staged", "--rule", RULE, "--json"), RULE)
    assert [row for path, row in hits if path == "run.sh" and row == 3] == found
