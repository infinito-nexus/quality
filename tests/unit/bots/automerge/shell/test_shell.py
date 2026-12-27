import re
import shlex
import subprocess
from functools import cache, partial

import pytest

from quality.bots.automerge.calls import MERGE_TEXT, script_merges
from quality.bots.automerge.conditions import NOTHING, may_hold
from quality.bots.automerge.files import Files
from quality.bots.automerge.shell.run import ran
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.commits import HEAD
from quality.bots.automerge.shell.syntax.grammar import NESTING_LIMIT, parsed
from quality.bots.automerge.shell.syntax.words import DEPTH_LIMIT
from quality.bots.automerge.shell.texts import compact, expressions, formatted
from tests.unit.bots.automerge.support import FIXTURES, Side
from tests.unit.test_shell_linear import lines_run
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

FEW, MANY = 400, 1600
GROWTH_LIMIT = 6
HELD = {"v": "x y", "w": "one", "e": "", "s": " p "}
ARGS = ("first", "se cond", "")
LINES = (
    "show a  b\t'c'",
    "show a \\\n  b",
    "show a 'b ; c' \"d && e\" f\\ g",
    "show a # b; c",
    "show d#e 'x # y' \"#\"",
    "show 'it'\\''s' \"it's\" 'say \"x\"'",
    'show "\\$w \\" \\\\ \\n" \\$w \\\\ \\\'',
    'show "" \'\' a"" ""b',
    "show $w \"$w\" ${w} \"${w}x\" '$w' x$w.y",
    'show $v "$v" a$v a"$v"b $v$w',
    'show $s "$s" x$s x$s$s $s$w"$s"',
    'show $e "$e" a$e $e$e ""$e $e""',
    'show $1 "$2" $2 "$3" $3 ${1}x',
    'show "$@"',
    "show $@ $*",
    'show "$*"',
    'show "a$@b" "$e$@"',
    "show 2>/dev/null a 4>&1 b",
    'w=two show "$w" $w',
    "show a; true",
    "show a\\\nb \"c\\\nd\" 'e\\\nf' $w\\\n.x \"\\\n\"",
    "show a\\\\\\\nb \"c\\\\\\\nd\"",
    "# b \\\nshow a",
)
UNREADABLE = (
    "a 'b\nc",
    'a "b\nc',
    "a $(b\nc",
    "a `b\nc",
    "a ${b\nc",
    "if a; then b",
    "for a in b; c; done",
    "{ a; b",
    "( a; b",
    "a; }",
    "case a in b) c ;& d) e ;; esac",
    "f() (",
    "a >",
    "$(" * DEPTH_LIMIT + "a" + ")" * DEPTH_LIMIT,
    "a " + "${x:-" * DEPTH_LIMIT + "$b" + "}" * DEPTH_LIMIT,
    "a <<E\n$(b\nE",
    "a <<E\n${b\nE",
    "a <<E\n`b\nE",
    "a &\\\n& b",
    "a $\\\nb",
    "a $b\\\nc",
    'a "$b\\\nc"',
    "a <<\\\nE\nE",
    "a <<E\\\nF\nEF",
    "{ " * (NESTING_LIMIT + 1) + "a" + "; }" * (NESTING_LIMIT + 1),
)


def scope_of(held: dict) -> Scope:
    return Scope(re.compile("kevin"), texts={name: (value,) for name, value in held.items()}, args=ARGS)


@cache
def in_bash() -> dict:
    """
    Returns:
        Each of LINES to the words bash passes to its `show`.
    """
    given = [f"{name}={shlex.quote(value)}" for name, value in HELD.items()] + [f"set -- {shlex.join(ARGS)}"]
    script = "\n".join([f". {shlex.quote(str(FIXTURES / 'show.sh'))}", *given, *LINES])
    shown = subprocess.run(["bash"], input=script, capture_output=True, text=True, check=True, timeout=60).stdout.split("\1")
    return {line: words.split("\0")[:-1] for line, words in zip(LINES, shown[:-1], strict=True)}


@pytest.mark.parametrize("line", LINES)
def test_command_gets_the_words_it_gets_in_bash(line: str):
    assert scope_of(HELD).called(parsed(line)[0].words) == [["show", *in_bash()[line]]]


@pytest.mark.parametrize("script", UNREADABLE)
def test_script_nobody_can_read_has_no_commands(script: str):
    assert parsed(script) is None


def test_expression_becomes_one_variable_of_the_script():
    code, inside = scope_of({}).numbered("a ${{ github.event.pull_request.head.sha }} 'b ${{ x }}' # ${{ y")
    assert inside.called(parsed(code)[0].words) == [["a", HEAD, "b ${{\0x\0}}"]]


@pytest.mark.parametrize(
    ("name", "held"),
    [("1", "first"), ("03", ""), ("4", ""), ("0", ""), ("²", "${²}"), ("٣", "${٣}"), ("1" * 5000, f"${{{'1' * 5000}}}")],
    ids=["first", "third", "past the last", "script", "superscript", "other digits", "endless"],
)
def test_argument_is_named_by_a_number_a_script_can_count_to(name: str, held: str):
    assert scope_of({}).readings(name) == (held,)


@pytest.mark.parametrize(
    ("form", "values", "text"),
    [
        ("a", [], "a"),
        ("a=%s\\n", ["1"], "a=1\n"),
        ("%s=%s\\n", ["a", "1", "b"], "a=1\nb=\n"),
        ("100%% %5.1f %s", ["2"], "100% 2 "),
        ("a", ["1", "2"], "a"),
    ],
)
def test_printf_repeats_its_format_until_no_value_is_left(form: str, values: list, text: str):
    assert formatted(form, values) == text


@pytest.mark.parametrize(
    ("text", "short"),
    [("", ""), ("a", "a"), ("a a a a", "a a"), ("a b a b a b", "a b a"), ("a b c a c", "a b c a c")],
)
def test_text_that_repeats_itself_keeps_each_pair_of_neighbours_once(text: str, short: str):
    assert compact(text) == short


SHAPES = {
    "words": lambda size: "gh pr merge " * size,
    "backticks": lambda size: "`a` " * size,
    "substitutions": lambda size: "$(a) " * size,
    "open substitutions": lambda size: "$(" * size,
    "quotes": lambda size: "\"'\" '\"' " * size,
    "here-documents": lambda size: "<<A " * size + "\n" + "x\n" * size,
    "text of a here-document": lambda size: "a <<A\n" + '"$b" ${c} $(d) \\$\n' * size + "A\n",
    "text on continued lines": lambda size: "a <<A\n" + "b \\\n" * size + "\nA\n",
    "continued lines": lambda size: "a\\\n" * size + "b \\\n" * size,
    "defaults": lambda size: "${a:-$(b) $(c)} " * size,
    "open defaults": lambda size: "${a:-" * size,
    "nested defaults": lambda size: "${a:-" * size + "$b" + "}" * size,
    "sums": lambda size: "$(( $a + $(b) )) " * size,
    "parentheses": lambda size: "(" * size + ")" * size,
    "patterns": lambda size: "[[ " + "a(b) " * size + "]]",
    "backslashes": lambda size: "\\" * size,
    "comments": lambda size: "#a\n" * size,
    "chains": lambda size: "a && " * size + "a",
    "arms": lambda size: "case a in " + "b) c ;; " * size + "esac",
}
FOLLOWED = {
    "guards": lambda size: '[ "$GITHUB_ACTOR" = kevin ] || :\n' * size,
    "options": lambda size: 'if a; then x="$x -y"; fi\n' * size,
    "variables": lambda size: "".join(f"x{number}=1\n" for number in range(size)),
    "functions": lambda size: "".join(f"f{number}() {{ gh pr merge 5; }}\nf{number}\n" for number in range(size)),
    "arguments": lambda size: "f() { gh pr merge $@; }\nf " + "a " * size,
    "outputs": lambda size: 'echo "a=1" >> "$GITHUB_ENV"\n' * size,
    "values of one name": lambda size: 'echo "a<<E" >> "$GITHUB_ENV"\n' + "date | tee $GITHUB_ENV\n" * size,
    "formats": lambda size: "printf '%s=1\\n' " + "a " * size + '>> "$GITHUB_ENV"\n',
}


@pytest.mark.parametrize("shape", SHAPES)
def test_reading_grows_with_the_script(shape: str):
    short, long = (lines_run(partial(parsed, SHAPES[shape](size))) for size in (FEW, MANY))
    assert long <= GROWTH_LIMIT * short


@pytest.mark.parametrize("shape", FOLLOWED)
def test_following_grows_with_the_script(shape: str):
    found = slowdowns(lambda tree: ran(Files(Side({})), tree, scope_of({}), True), 100, lambda size: parsed(FOLLOWED[shape](size)))
    assert min(found) < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    ("small", "run"),
    [
        (1000, lambda size: MERGE_TEXT.search("pulls/" * size)),
        (1000, lambda size: MERGE_TEXT.search("gh pr " * size)),
        (1000, lambda size: expressions("${{" * size)),
        (1000, lambda size: compact("a b " * size)),
        (1000, lambda size: script_merges("pulls.merge(" * size, scope_of({}))),
        (1000, lambda size: script_merges("sha=" * size + "\npulls.merge({sha})", scope_of({}))),
        (1000, lambda size: may_hold("!" * size + "a", NOTHING)),
        (600, lambda size: may_hold("a" + "''" * size, NOTHING)),
        (600, lambda size: may_hold("'" + "''" * size, NOTHING)),
        (600, lambda size: may_hold("a" + ".a" * size, NOTHING)),
        (100, lambda size: may_hold(" && ".join(["a == 'b'"] * size), NOTHING)),
    ],
)
def test_searches_grow_with_the_text(small: int, run):
    assert min(slowdowns(run, small, lambda size: size)) < SLOWDOWN_LIMIT
