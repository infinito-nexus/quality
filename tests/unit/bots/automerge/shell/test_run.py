import itertools
import random
import re
import shlex
import subprocess
from dataclasses import fields, is_dataclass
from functools import cache

import pytest

from quality.bots.automerge.files import Files
from quality.bots.automerge.shell.run import COMMAND_LIMIT, ran
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.commits import HEAD
from quality.bots.automerge.shell.syntax.grammar import Simple, parsed
from quality.bots.automerge.shell.syntax.parts import plain
from quality.bots.automerge.shell.texts import ACTOR, ANYTHING, OUTPUT_FILE, UNWRITTEN
from tests.unit.bots.automerge.support import FIXTURES, Side, fixture

OPERATOR, STRANGER, SHA = "kevin", "mallory", "headsha"
NOTHING = "nothing"
UNKNOWN = re.compile(r"[*$\0]")
MERGE = re.compile(r'(\bmerge|"\$act") (\d+) ')
NUMBER = re.compile(r'(?:\bmerge|\bmaybe|"\$act") (\d+)')
WAY_LIMIT = 6
HEADINGS = re.compile(r"^### (.*)\n", re.MULTILINE)
TEXTS = HEADINGS.split("\n".join(map(fixture, ("scripts.txt", "loops.txt", "outputs.txt"))))
SCRIPTS = dict(zip(TEXTS[1::2], TEXTS[2::2], strict=True))
HOLE = re.compile("[@%]")
FORMS = (
    *("@\n@", "@\n@", "@ && @", "@ || @", "! @", "( @ )", "{ @\n}", "{ @\n} | { @\n}", "{ @ &\nwait; }", "y=$( @ )", "echo $( @ )"),
    *("if @; then @; fi", "if @; then @; else @; fi", "for i in a b; do @\ndone", 'case "$ACTOR" in kevin) @ ;; *) @ ;; esac'),
    *("for i in $( @ ) a; do @\ndone", "case $( @ ) in *) @ ;; esac", "case a in $( @ )) @ ;; *) @ ;; esac", '{ @\n} <<< "$( @ )"'),
    *('{ @\n} >> "$GITHUB_OUTPUT"', '{ @\n} 2>> "$GITHUB_OUTPUT"', '{ @\n} | tee -a "$GITHUB_OUTPUT"'),
    *('echo "${y:-$( % )}"', 'y="${1:-$( % )}"', "echo $(( $( % ) + 1 ))"),
    *("{ cat <<TAG\n$( @\n)\nTAG\n}", '{ cat <<TAG | cat\n"`%`" $( @\n)\nTAG\n}'),
)
GUARDS = ('[ "$ACTOR" = kevin ]', "[[ $ACTOR != kevin ]]", 'grep -qx "$ACTOR" <<< kevin')
LEAVES = (
    *('merge N "$x"', 'merge N "$x"', 'merge N "$1"', "maybe N", 'x="$HEAD"', "x=other", "true", "false", *GUARDS),
    *("exit", "exit 1", "set -e", "set +e", 'set -- "$x" other', "shift", "break", "continue", "break 2", "continue 2"),
    *('f() { merge N "$1"; }', "f() { exit 1; }"),
    *("act=merge", "act=view", '"$act" N "$x"', 'echo "sha=$x" >> "$GITHUB_OUTPUT"', 'echo "sha=$HEAD" | tee -a "$GITHUB_OUTPUT"'),
    *('echo "sha=$x"', 'echo "sha=$HEAD" >&2', 'echo "sha=$HEAD" > "$GITHUB_OUTPUT"', 'printf -v x "$HEAD"'),
)
IN_FUNCTION = (*LEAVES, "return", "return 1", "local x=other", "local x", 'declare x="$HEAD"')
AFTER_FUNCTION = (*LEAVES, "f", 'f "$HEAD"', "f || true", 'f >> "$GITHUB_OUTPUT"')


def ways_of(script: str) -> list:
    """
    Returns:
        Values of MASK that let its numbered commands fail in different ways.
    """
    numbers = sorted({int(number) for number in NUMBER.findall(script)})
    ways = [sum(1 << number for number in some) for count in range(len(numbers) + 1) for some in itertools.combinations(numbers, count)]
    return ways[:: -(-len(ways) // WAY_LIMIT)]


def ends(records: list) -> tuple:
    """
    Args:
        records: The lines of each run of a script in bash.

    Returns:
        ({number of a merge: whether every run pinned it}, whether one ended
        well, the last line each of those wrote to GITHUB_OUTPUT).
    """
    merges = {}
    for line in (line.split(" ") for record in records for line in record if line.startswith("merge ")):
        number = int(line[1])
        merges[number] = line[2:] == [SHA] and (number not in merges or merges[number])
    good = [record for record in records if record[-1] == "end 0"]
    return merges, bool(good), {record[-2].removeprefix("wrote ") for record in good}


@cache
def in_bash(scripts: tuple) -> dict:
    """
    Args:
        scripts: Shell scripts.

    Returns:
        (script, whether only a stranger set the label) to the ends() of its
        runs.
    """
    runs = [(script, mask, actor) for script in scripts for actor in (STRANGER, OPERATOR) for mask in ways_of(script)]
    text = f". {shlex.quote(str(FIXTURES / 'record.sh'))}\n" + "".join(
        f'MASK={mask} ACTOR={actor}\n: > "$GITHUB_OUTPUT"\n(\n{MERGE.sub(merge_command, script)}\n) >/dev/null\nended $?\n'
        for script, mask, actor in runs
    )
    lines = subprocess.run(["bash"], input=text, capture_output=True, text=True, check=True, timeout=60).stdout.splitlines()
    records = [[]]
    for line in lines:
        records[-1].append(line)
        records += [[]] if line.startswith("end ") else []
    found = {}
    for (script, _mask, actor), record in zip(runs, records[:-1], strict=True):
        for stranger in {False, actor == STRANGER}:
            found.setdefault((script, stranger), []).append(record)
    return {key: ends(each) for key, each in found.items()}


def merge_command(hit: re.Match) -> str:
    return f"gh pr {hit.group(1)} {hit.group(2)} --match-head-commit "


def numbered(node) -> dict:
    """
    Args:
        node: Commands as grammar.parsed() returns them.

    Returns:
        The key that ran() gives a merge to the number of that merge.
    """
    if isinstance(node, tuple):
        return {key: number for inner in node for key, number in numbered(inner).items()}
    if not is_dataclass(node):
        return {}
    words = [plain(word) for word in node.words] if isinstance(node, Simple) else []
    own = {id(node): int(words[words.index("pr") + 2])} if "pr" in words else {}
    return own | numbered(tuple(getattr(node, field.name) for field in fields(node)))


def put_out(written: dict) -> set:
    """
    Args:
        written: What ran() tells about the files of GitHub.

    Returns:
        Every last line GITHUB_OUTPUT may have, NOTHING for none and ANYTHING
        when nobody can tell.
    """
    names = written[OUTPUT_FILE] if OUTPUT_FILE in written else {"sha": [UNWRITTEN]}
    texts = [ANYTHING] if ANYTHING in names else names["sha"]
    lines = [NOTHING if text == UNWRITTEN else f"sha={text}".replace(HEAD, SHA) for text in texts]
    return {ANYTHING if UNKNOWN.search(line) else line for line in lines}


def followed(script: str, stranger: bool) -> tuple:
    """
    Args:
        script: A shell script.
        stranger: As in ran().

    Returns:
        What ran() tells about it, in the form of ends().
    """
    tree = parsed(MERGE.sub(merge_command, script))
    scope = Scope(re.compile(OPERATOR), texts={"ACTOR": (ACTOR,), "HEAD": (HEAD,)})
    found, passes, written, _left = ran(Files(Side({})), tree, scope, stranger)
    numbers = numbered(tree)
    merges = {}
    for key, merge in found:
        merges[numbers[key]] = merge.pinned and (numbers[key] not in merges or merges[numbers[key]])
    return merges, passes, put_out(written) if passes else set()


@pytest.mark.parametrize("stranger", [True, False])
@pytest.mark.parametrize("name", SCRIPTS)
def test_script_reaches_the_merges_it_reaches_in_bash(name: str, stranger: bool):
    assert followed(SCRIPTS[name], stranger) == in_bash(tuple(SCRIPTS.values()))[SCRIPTS[name], stranger]


def written(source: random.Random, leaves: tuple, depth: int) -> str:
    """
    Args:
        source: Source of random numbers.
        leaves: The commands it may use.
        depth: How deep they may still nest.

    Returns:
        One of the forms with commands in place of each `@` and a single one
        in place of each `%`. No two here-documents in it end alike.
    """
    if not depth or source.random() < 0.3:
        return source.choice(leaves)
    form = source.choice(FORMS).replace("TAG", f"TAG{source.randrange(10**9)}")
    return HOLE.sub(lambda hit: written(source, leaves, depth - 1 if hit.group() == "@" else 0), form)


def random_script(source: random.Random) -> str:
    numbers = itertools.count(1)
    text = f'x="$HEAD"\nf() {{\n{written(source, IN_FUNCTION, 2)}\n}}\n{written(source, AFTER_FUNCTION, 4)}'
    return re.sub(r"\bN\b", lambda _hit: str(next(numbers)), text)


def test_random_script_reaches_nothing_in_bash_that_the_evaluator_excludes():
    source = random.Random(14)
    scripts = tuple(script for script in (random_script(source) for _ in range(120)) if len(NUMBER.findall(script)) <= 8)
    for (script, stranger), (merges, passes, lines) in in_bash(scripts).items():
        said, may_pass, may_write = followed(script, stranger)
        assert merges.keys() <= said.keys(), script
        assert all(merges[number] for number in merges if said[number]), script
        assert may_pass or not passes, script
        assert lines <= may_write or ANYTHING in may_write, script


def test_variable_that_grows_with_every_option_is_still_followed():
    options = "".join(f'if maybe {number}; then x="$x --option{number}"; fi\n' for number in range(2, 42))
    assert followed(f'x="$HEAD"\n{options}merge 1 "$HEAD"\nmerge 2 "$x"\n', True)[0] == {1: True, 2: False}


@pytest.mark.parametrize(
    "command",
    [
        *('cp values "$GITHUB_OUTPUT"', 'sed -i s/a/b/ "$GITHUB_OUTPUT"', 'some-tool --to "$GITHUB_OUTPUT"'),
        *('exec 3>> "$GITHUB_OUTPUT"', '{ echo a >&3; } 3>> "$GITHUB_OUTPUT"'),
        *("python3 -c \"open(os.environ['GITHUB_OUTPUT'], 'a')\"", "node <<< 'core.setOutput(\"sha\", 1)'"),
        *("bash -c 'echo sha=1 >> \"$GITHUB_OUTPUT\"'", "echo 'echo sha=1 >> $GITHUB_OUTPUT' | bash"),
        *("trap 'echo sha=1 >> \"$GITHUB_OUTPUT\"' EXIT", 'echo sha=1 | { tee -a "$GITHUB_OUTPUT"; }'),
        *('f() { tee -a "$GITHUB_OUTPUT"; }\necho sha=1 | f', 'echo sha=1 | cat >> "$GITHUB_OUTPUT"'),
    ],
)
def test_output_that_a_program_may_write_over_can_be_anything(command: str):
    assert followed(f'echo "sha=$HEAD" >> "$GITHUB_OUTPUT"\n{command}', True)[2] == {ANYTHING}


@pytest.mark.parametrize(
    ("stages", "others"),
    [("| cat", set()), ("| true", {NOTHING}), ("| cat | head -n 1", {NOTHING}), ("<<< sha=other", {"sha=other"})],
)
def test_output_over_a_pipe_may_be_cut_off_or_come_from_elsewhere(stages: str, others: set):
    assert followed(f'echo "sha=$HEAD" | tee -a "$GITHUB_OUTPUT" {stages}', True) == ({}, True, others | {f"sha={SHA}"})


@pytest.mark.parametrize("line", ["shopt -s lastpipe", "shopt -s expand_aliases", "shopt -s {lastpipe,nullglob}", "declare -n y=x"])
def test_script_that_changes_what_its_names_mean_is_not_followed(line: str):
    assert ran(Files(Side({})), parsed(f"{line}\ntrue"), Scope(re.compile(OPERATOR)), True) is None


def test_function_that_calls_itself_ends():
    assert followed('f() { maybe 2 && f; merge 1 "$HEAD"; }\nf', True) == ({1: True}, True, {NOTHING})


def test_script_that_takes_too_long_to_follow_proves_nothing():
    scope = Scope(re.compile(OPERATOR))
    assert ran(Files(Side({})), parsed(":\n" * COMMAND_LIMIT), scope, True) == ([], True, {}, {})
    assert ran(Files(Side({})), parsed(":\n" * (COMMAND_LIMIT + 1)), scope, True) is None
