import re
from dataclasses import replace
from itertools import islice, product
from math import prod

from quality.bots.automerge.conditions import reference
from quality.bots.automerge.shell.held import READING_LIMIT, Held
from quality.bots.automerge.shell.signature.arguments import (
    ALL_OF_THEM,
    at_place,
    listed,
)
from quality.bots.automerge.shell.signature.commits import event_field
from quality.bots.automerge.shell.signature.results import certain, settable
from quality.bots.automerge.shell.signature.streams.speech import CARRIED, spoken
from quality.bots.automerge.shell.signature.verdict import (
    BARE,
    bared,
    handed_on,
    pasted,
    unheeded,
)
from quality.bots.automerge.shell.syntax.arithmetic import MOVING
from quality.bots.automerge.shell.syntax.parts import (
    COMMANDS,
    ENCLOSED,
    TEXT,
    VARIABLE,
    WORDS,
    Part,
    assigned,
    behind_assigned,
    marked,
)
from quality.bots.automerge.shell.texts import (
    ENV_FILE,
    FOREIGN,
    OUTPUT_FILE,
    UNSURE,
    UNWRITTEN,
    cased,
    checked,
    expressions,
    number,
)

ENV_NAME = re.compile(r"\$\{\{\s*env\.(\w+)\s*\}\}")
PARAMETER = re.compile(r"(\0\d+\0|\w+|[@*#?$!-])(\[[@*]\])?(.*)", re.DOTALL)
DEFAULT_SIGN = re.compile(r":?([-=+?])")
SPREAD = re.compile(r"@|\w+\[@\]")
BLANKS = re.compile(r"\s+")
SAME = frozenset({"", ",", ",,", "^", "^^"})
INNER = re.compile(r"\$\{?(\w+)\}?")
QUOTES = str.maketrans("", "", "\"'")
OWN_VALUES = re.compile(r"\b(?:steps|inputs)\b")
NEW_FILE = "mktemp"
BREAKING = "IFS"
FIXED = ("GITHUB_", "RUNNER_")


class Scope(Held):
    """
    Args:
        As Held takes them.
    """

    def inside(self, values: dict) -> "Scope":
        """
        Args:
            values: The variables of an `env:`.

        Returns:
            The scope the steps below it run in.
        """
        given = {name: self.filled(value) for name, value in values.items()}
        found = replace(self, texts={**self.texts, **given}, exported=self.exported | given.keys())
        found.doubt(MOVING & given.keys() if self.unsigned else ())
        return found

    def after(self, step: str, written: dict) -> "Scope":
        """
        Args:
            step: The `id` of a step, empty without one.
            written: What it wrote to the files of GitHub, as run.ran() tells.

        Returns:
            The scope the next step of the job runs in.
        """
        variables, outputs = (written[file] if file in written else {} for file in (ENV_FILE, OUTPUT_FILE))
        scope = self.copy()
        for name, texts in variables.items():
            scope.texts[name] = self.limited([*self.left(name, texts), *(text for text in texts if text != UNWRITTEN)])
        scope.doubt(settable(scope, variables, bool(self.unsigned) and FOREIGN in written))
        contexts = {f"steps.{step}.outputs.{name}".lower(): self.output(texts, certain(name, outputs)) for name, texts in outputs.items()}
        return replace(scope, contexts={**self.contexts, **contexts}, exported=self.exported | variables.keys())

    def left(self, name: str, texts: list) -> tuple:
        """
        Args:
            name: A variable a step writes.
            texts: The texts it writes.

        Returns:
            What the variable may still hold of before. While the job is
            followed for a commit that is nothing once it is surely written,
            unless it is pinned or GitHub sets it anew for each step.
        """
        return self.held(name) if UNWRITTEN in texts or name in self.pinned or name.startswith(FIXED) or (name in self.texts and not self.unsigned) else ()

    def output(self, texts: list, sure: bool) -> tuple:
        """
        Args:
            texts: The texts a step writes for one of its outputs.
            sure: False when something nobody knows may set it too.

        Returns:
            Every text the output may be, the empty one when it is not
            written.
        """
        found = self.limited("" if text == UNWRITTEN else text for text in texts)
        if sure:
            return found
        return (f"{self.unsure(found)} {UNSURE}" if self.unsigned else self.unsure(found),)

    def child(self, given: dict, args: tuple | None, strict: bool) -> "Scope":
        """
        Args:
            given: Variables set for this one call.
            args: The arguments of the call, None when unknown.
            strict: True when it starts under `-e`.

        Returns:
            The scope of a script that a command of this one starts.
        """
        seen = {name: texts for name, texts in self.texts.items() if name in self.exported or (self.unsigned and name.startswith(CARRIED))}
        return replace(self, texts={**seen, **given}, exported=self.exported | given.keys(), functions={}, args=args, strict=strict)

    def resolved(self, expression: str) -> tuple:
        variable = ENV_NAME.fullmatch(expression)
        if variable is not None:
            return self.held(variable.group(1))
        path = reference(expression)
        found = self.context(path) if path else ()
        return found if found else ("\0".join(expression.split()) + (self.action if OWN_VALUES.search(expression) else ""),)

    def numbered(self, text: str) -> tuple:
        """
        Args:
            text: The code of a step.

        Returns:
            (code, scope): the code with `\\0<n>\\0` for its n-th expression,
            and the scope in which that name holds the expression's texts.
        """
        found = expressions(text)
        marks = [f"\0{place}\0" if expression else "" for place, (_before, expression) in enumerate(found)]
        code = "".join(before.replace("\0", "") + mark for (before, _), mark in zip(found, marks, strict=True))
        texts = {mark: self.resolved(expression) for mark, (_, expression) in zip(marks, found, strict=True) if mark}
        return code, replace(self, texts={**self.texts, **texts})

    def filled(self, value: str) -> tuple:
        """
        Returns:
            Every text a value of the workflow may be.
        """
        code, inside = self.numbered(value)
        return inside.whole(tuple(marked(code)))

    def readings(self, name: str) -> tuple:
        """
        Returns:
            Every text that `$name` may stand for: an argument, all of them,
            or what a variable holds.
        """
        if self.args is None:
            return self.held(name)
        if name in (ALL_OF_THEM, "*"):
            torn = name == "*" and bool(self.unsigned) and BREAKING in self.texts
            return (" ".join([*self.args, *[UNSURE] * torn]),)
        found = at_place(self.args, number(name), bool(self.unsigned))
        return found if found else self.held(name)

    def reading(self, name: str) -> str:
        texts = self.readings(name)
        return texts[0] if len(texts) == 1 else self.unsure(texts)

    def parameter(self, inside: str) -> tuple:
        """
        Args:
            inside: What stands in a `${ }`.

        Returns:
            Every text it may stand for: with a default the value and the
            default, with `?` the value, since the script ends without one.
        """
        found = PARAMETER.fullmatch(inside)
        if found is None:
            return (UNSURE,)
        name, _all, rest = found.groups()
        sign = DEFAULT_SIGN.match(rest)
        kind = sign.group(1) if sign else ""
        if rest in SAME or kind == "?":
            return tuple(cased(rest, text) if self.unsigned else text for text in self.readings(name))
        other = INNER.sub(lambda hit: self.reading(hit.group(1)), (rest[sign.end() :] if sign else rest).translate(QUOTES))
        if not kind:
            return (self.unsure((f"{self.reading(name)} {other}{UNSURE * bool(self.unsigned)}",)),)
        return self.preset(name, kind, other)

    def preset(self, name: str, sign: str, other: str) -> tuple:
        """
        Args:
            name: A variable or an argument.
            sign: What stands in front of its default.
            other: The default, which it gets by `=`.
        """
        texts = (*(("",) if sign == "+" else self.readings(name)), other)
        if sign == "=" and self.unsigned:
            self.hold(name, texts)
        return texts

    def texts_of(self, part: Part) -> tuple:
        if part.kind in (VARIABLE, ENCLOSED):
            return self.parameter(part.text)
        if part.kind == WORDS:
            listed = [[text for word in way for text in self.split(word)] for way in self.ways(part.inner)]
            return self.limited(" ".join([*words, *[UNSURE] * (bool(self.unsigned) and len(words) > 1)]) for words in listed)
        if part.kind == COMMANDS:
            return self.substituted(part)
        return (part.text,)

    def substituted(self, part: Part) -> tuple:
        """
        Args:
            part: A substitution.

        Returns:
            Every text it may stand for, a line for each of its lines. Each
            `mktemp` of a script is another file while the job is followed for
            a commit.
        """
        said = spoken(part, self) if self.unsigned else ()
        if said:
            return self.limited(said)
        place = f"\0{id(part)}" if self.unsigned and NEW_FILE in part.text else ""
        found = event_field(part.text.translate(QUOTES).strip())
        lines = ["\0".join(line.split()) for line in part.text.strip().splitlines()]
        return (found if found else "$(" + "\n".join(lines) + place + ")",)

    def ways(self, words: tuple) -> list:
        """
        Args:
            words: Words of a script.

        Returns:
            Per way to read them the words, each as (Part, its text) pairs.
            Every choice among the texts of the Parts is a way; past
            READING_LIMIT only one is left, in which each Part has all its
            texts as one.
        """
        parts = [part for word in words for part in word]
        options = [self.texts_of(part) for part in parts]
        if prod(map(len, options)) > READING_LIMIT:
            options = [texts if len(texts) == 1 else (self.unsure(texts),) for texts in options]
        found = []
        for choice in product(*options):
            pairs = zip(parts, choice, strict=True)
            found.append([list(islice(pairs, len(word))) for word in words])
        return found

    def whole(self, word: tuple) -> tuple:
        return self.limited("".join(text for _part, text in read) for [read] in self.ways((word,)))

    def text(self, word: tuple) -> tuple:
        """
        Returns:
            Every text the word may be where the shell does not split it.
        """
        return checked(self.whole(word))

    def one_word(self, part: Part) -> bool:
        """
        Returns:
            Whether its value stays in the word it stands in. What closes the
            quotes around it is for pasted() to tell.
        """
        whole = part.quoted or (part.kind == ENCLOSED and bool(self.unsigned))
        return part.kind == TEXT or (whole and SPREAD.fullmatch(part.text) is None)

    def pieces(self, part: Part, text: str) -> list:
        """
        Returns:
            What the part adds to its word: the first item belongs to what
            stands before it, each further one starts a new word, and an
            empty one adds nothing.
        """
        if self.one_word(part):
            return [[pasted(text) if part.kind == ENCLOSED else text]]
        if part.quoted and part.text == "@" and self.args:
            return [[arg] for arg in self.args]
        return [[UNSURE]] if self.torn(text) else [[piece] if piece else [] for piece in BLANKS.split(bared(text))]

    def torn(self, text: str) -> bool:
        """
        Returns:
            Whether a sign the script put into BREAKING, and no blank, splits
            the text.
        """
        signs = "".join(self.texts[BREAKING]) if self.unsigned and BREAKING in self.texts else ""
        return not {*text}.isdisjoint(BLANKS.sub("", signs))

    def split(self, word: list) -> list:
        """
        Args:
            word: One of the words of ways().

        Returns:
            The words the shell makes of it: a value outside of quotes is
            split at its blanks and makes no word when it is empty.
        """
        fields = [[]]
        for part, text in word:
            first, *others = self.pieces(part, text)
            fields[-1] += first
            fields += others
        return checked(["".join(pieces) for pieces in fields if pieces])

    def called(self, words: tuple) -> list:
        """
        Args:
            words: The words of a simple command.

        Returns:
            Per way to read them the program it runs and its arguments,
            without the assignments before them.
        """
        ways = [[text for word in way for text in self.split(word)] for way in self.ways(behind_assigned(words))]
        return [[*unheeded(given)] for way in ways for given in handed_on(way)] if self.unsigned else ways

    def listed(self, words: tuple, given: list) -> list:
        """
        Args:
            words: As in called().
            given: One of the ways it found.

        Returns:
            As arguments.listed(), while the job is followed for a commit.
        """
        return listed(behind_assigned(words), given, self) if self.unsigned else given

    def assignment(self, word: tuple) -> tuple | None:
        """
        Returns:
            (variable, texts) when the word assigns one, the texts after an
            append with what the variable held before; None for other words.
        """
        found = assigned(word)
        if found is None:
            return None
        name, sign = found.groups()
        rest = (replace(word[0], text=word[0].text[found.end() :]), *word[1:])
        texts = self.text(rest)
        if sign is None:
            return name, texts
        blank = " " if sign != "+=" or any(part.kind == WORDS for part in rest) else ""
        blank, last = (blank, blank + UNSURE) if self.unsigned and blank else (blank, "")
        return name, self.limited(f"{before}{blank}{text}{last}" for before in self.readings(name) for text in texts)

    def gather(self, name: str, words: tuple) -> None:
        """
        Args:
            name: The variable of a `for`, empty for another loop.
            words: The values it goes through, none for the arguments.
        """
        if name:
            texts = [text.replace(BARE, "") for way in self.ways(words) for word in way for text in self.split(word)]
            texts = texts if texts else self.args
            self.hold(name, texts if texts else (UNSURE,))
