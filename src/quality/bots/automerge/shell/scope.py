import re
from dataclasses import dataclass, field, replace
from itertools import islice, pairwise, product
from math import prod

from quality.bots.automerge.conditions import Unreadable, reference
from quality.bots.automerge.shell.words import (
    ASSIGNED,
    COMMANDS,
    TEXT,
    VARIABLE,
    WORDS,
    Part,
    marked,
)

HEAD, ACTOR, UNSURE = "\0head\0", "\0actor\0", "\0unsure\0"
ANY_OF, UNWRITTEN = "\0anyof\0", "\0unwritten\0"
ENV_FILE, OUTPUT_FILE = "GITHUB_ENV", "GITHUB_OUTPUT"
ANYTHING = "*"
UNDEFINED = ()
CONTEXTS = {
    "github.event.pull_request.head.sha": (HEAD,),
    "github.event.sender.login": (ACTOR,),
    "github.actor": (ACTOR,),
    "github.env": (ENV_FILE,),
    "github.output": (OUTPUT_FILE,),
}
ENV_NAME = re.compile(r"\$\{\{\s*env\.(\w+)\s*\}\}")
EVENT_FIELDS = {".pull_request.head.sha": HEAD, ".sender.login": ACTOR}
EVENT_READ = re.compile(r"jq\s+(?:-[\w-]+\s+)*(\.pull_request\.head\.sha|\.sender\.login)\s+(?:<\s*)?\$\{?GITHUB_EVENT_PATH\}?")
ACTOR_TEXT = re.compile(r"\0actor\0|(?<!\w)\.sender\.login\b")
PARAMETER = re.compile(r"(\0\d+\0|\w+|[@*#?$!-])(\[[@*]\])?(.*)", re.DOTALL)
DEFAULT_SIGN = re.compile(r":?([-=+?])")
SPREAD = re.compile(r"@|\w+\[@\]")
NUMBER = re.compile(r"[0-9]{1,9}")
BLANKS = re.compile(r"\s+")
SAME = frozenset({"", ",", ",,", "^", "^^"})
INNER = re.compile(r"\$\{?(\w+)\}?")
QUOTES = str.maketrans("", "", "\"'")
OPEN, CLOSE = "${{", "}}"
READING_LIMIT = 8
TEXT_LIMIT = 20000


def expressions(text: str) -> list:
    """
    Args:
        text: A value of a workflow.

    Returns:
        (text before it, expression) per `${{ }}` in it, then the rest of the
        text with an empty expression.
    """
    found = []
    pos = 0
    while (start := text.find(OPEN, pos)) >= 0 and (end := text.find(CLOSE, start)) >= 0:
        found.append((text[pos:start], text[start : end + len(CLOSE)]))
        pos = end + len(CLOSE)
    return [*found, (text[pos:], "")]


def number(text: str) -> int | None:
    """
    Returns:
        The number the text is, None for any other text and for one past
        every number a script counts to.
    """
    return int(text) if NUMBER.fullmatch(text) else None


def compact(text: str) -> str:
    """
    Args:
        text: Values a variable may hold, one behind the other.

    Returns:
        The text with every pair of neighbouring words in it once, so that a
        variable a script adds to again and again does not double each time.
    """
    words = text.split(" ")
    seen = set()
    found = words[:1]
    for pair in pairwise(words):
        if pair not in seen:
            seen.add(pair)
            found += pair[1:] if found[-1] == pair[0] else pair
    return " ".join(found)


def checked(texts):
    """
    Returns:
        The texts. Raises Unreadable when they are too long to follow.
    """
    if sum(map(len, texts)) > TEXT_LIMIT:
        raise Unreadable
    return texts


def assigned(word: tuple) -> re.Match | None:
    """
    Returns:
        The match of ASSIGNED when the word assigns a variable.
    """
    first = word[0]
    return ASSIGNED.match(first.text) if first.kind == TEXT and not first.quoted else None


def alternatives(words: list) -> list:
    """
    Returns:
        The words, and in place of one with ANY_OF every word inside it.
    """
    return [piece for word in words for piece in (word.split() if ANY_OF in word else [word])]


@dataclass
class Scope:
    """
    Args:
        operator: Matches text that names the operator.
        contexts: Context path of an expression to every text it may stand
            for.
        texts: Variable to every text it may hold, HEAD standing for the head
            commit of the labeled event and ACTOR for who set the label. Past
            READING_LIMIT they are one text behind ANY_OF.
        exported: The variables a program it starts sees too.
        functions: Shell function to every body it may have, UNDEFINED among
            them when it may have none.
        args: The arguments of the script or function, None when unknown.
        strict: True while the shell stops at a failing command.
    """

    operator: re.Pattern
    contexts: dict = field(default_factory=lambda: dict(CONTEXTS))
    texts: dict = field(default_factory=lambda: {"GITHUB_ACTOR": (ACTOR,)})
    exported: frozenset = frozenset({"GITHUB_ACTOR"})
    functions: dict = field(default_factory=dict)
    args: tuple | None = ()
    strict: bool = False

    def copy(self) -> "Scope":
        return replace(self, texts=dict(self.texts), functions=dict(self.functions))

    def inside(self, values: dict) -> "Scope":
        """
        Args:
            values: The variables of an `env:`.

        Returns:
            The scope the steps below it run in.
        """
        given = {name: self.filled(value) for name, value in values.items()}
        return replace(self, texts={**self.texts, **given}, exported=self.exported | given.keys())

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
            before = self.held(name) if name in self.texts or UNWRITTEN in texts else ()
            scope.texts[name] = self.limited([*before, *(text for text in texts if text != UNWRITTEN)])
        if ANYTHING in variables:
            scope.doubt(scope.texts)
        contexts = {f"steps.{step}.outputs.{name}".lower(): self.output(texts, ANYTHING not in outputs) for name, texts in outputs.items()}
        return replace(scope, contexts={**self.contexts, **contexts}, exported=self.exported | variables.keys())

    def output(self, texts: list, certain: bool) -> tuple:
        """
        Args:
            texts: The texts a step writes for one of its outputs.
            certain: False when it writes something nobody knows too.

        Returns:
            Every text the output may be, the empty one when it is not
            written.
        """
        found = self.limited("" if text == UNWRITTEN else text for text in texts)
        return found if certain else (self.unsure(found),)

    def child(self, given: dict, args: tuple | None, strict: bool) -> "Scope":
        """
        Args:
            given: Variables set for this one call.
            args: The arguments of the call, None when unknown.
            strict: True when it starts under `-e`.

        Returns:
            The scope of a script that a command of this one starts.
        """
        seen = {name: texts for name, texts in self.texts.items() if name in self.exported}
        return replace(self, texts={**seen, **given}, exported=self.exported | given.keys(), functions={}, args=args, strict=strict)

    def resolved(self, expression: str) -> tuple:
        variable = ENV_NAME.fullmatch(expression)
        if variable is not None:
            return self.held(variable.group(1))
        path = reference(expression)
        return self.contexts[path] if path in self.contexts else ("\0".join(expression.split()),)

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

    def unsure(self, texts: tuple) -> str:
        """
        Args:
            texts: The texts a value may be.

        Returns:
            All of them as one text in which nothing proves something, behind
            ANY_OF when there are several.
        """
        text = " ".join(texts if len(texts) == 1 else (ANY_OF, *texts))
        return compact(self.operator.sub(UNSURE, ACTOR_TEXT.sub(UNSURE, text.replace(HEAD, UNSURE))))

    def limited(self, texts) -> tuple:
        """
        Args:
            texts: The texts a value may be.

        Returns:
            Each of them once, or all of them as one past READING_LIMIT.
        """
        found = tuple(dict.fromkeys(texts))
        return found if len(found) <= READING_LIMIT else (self.unsure(found),)

    def held(self, name: str) -> tuple:
        """
        Returns:
            Every text the variable may hold, itself when nothing is known.
        """
        return self.texts[name] if name in self.texts else (f"${{{name}}}",)

    def bodies(self, name: str) -> tuple:
        return self.functions[name] if name in self.functions else (UNDEFINED,)

    def readings(self, name: str) -> tuple:
        """
        Returns:
            Every text that `$name` may stand for: an argument, all of them,
            or what a variable holds.
        """
        place = number(name)
        if place is not None and self.args is not None:
            return (self.args[place - 1] if 0 < place <= len(self.args) else "",)
        if name in ("@", "*") and self.args is not None:
            return (" ".join(self.args),)
        return self.held(name)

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
            return self.readings(name)
        other = INNER.sub(lambda hit: self.reading(hit.group(1)), (rest[sign.end() :] if sign else rest).translate(QUOTES))
        if not kind:
            return (self.unsure((f"{self.reading(name)} {other}",)),)
        return (*(("",) if kind == "+" else self.readings(name)), other)

    def texts_of(self, part: Part) -> tuple:
        if part.kind == VARIABLE:
            return self.parameter(part.text)
        if part.kind == WORDS:
            return self.limited(" ".join(text for word in way for text in self.split(word)) for way in self.ways(part.inner))
        if part.kind == COMMANDS:
            read = EVENT_READ.fullmatch(part.text.translate(QUOTES).strip())
            return (EVENT_FIELDS[read.group(1)] if read else "$(" + "\0".join(part.text.split()) + ")",)
        return (part.text,)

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

    def pieces(self, part: Part, text: str) -> list:
        """
        Returns:
            What the part adds to its word: the first item belongs to what
            stands before it, each further one starts a new word, and an
            empty one adds nothing.
        """
        if part.kind == TEXT or (part.quoted and SPREAD.fullmatch(part.text) is None):
            return [[text]]
        if part.quoted and part.text == "@" and self.args:
            return [[arg] for arg in self.args]
        return [[piece] if piece else [] for piece in BLANKS.split(text)]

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
        start = next((place for place, word in enumerate(words) if assigned(word) is None), len(words))
        return [[text for word in way for text in self.split(word)] for way in self.ways(words[start:])]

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
        return name, self.limited(f"{before}{blank}{text}" for before in self.readings(name) for text in texts)

    def hold(self, name: str, texts) -> None:
        self.texts[name] = checked(self.limited(texts))

    def gather(self, name: str, words: tuple) -> None:
        """
        Args:
            name: The variable of a `for`, empty for another loop.
            words: The values it goes through, none for the arguments.
        """
        if name:
            texts = [text for way in self.ways(words) for word in way for text in self.split(word)]
            texts = texts if texts else self.args
            self.hold(name, texts if texts else (UNSURE,))

    def forget(self, name: str) -> None:
        self.texts.pop(name, None)

    def doubt(self, names) -> None:
        """
        Args:
            names: Variables that may hold something nobody can follow.
        """
        doubtful = {name: self.unsure((" ".join((UNSURE, *self.texts[name])),)) for name in names if name in self.texts}
        self.texts.update({name: (text,) for name, text in doubtful.items()})

    def either(self, name: str, others: tuple) -> None:
        """
        Args:
            name: A variable.
            others: Texts it may hold besides its own.
        """
        self.hold(name, self.held(name) + others)

    def widen(self, other: "Scope") -> None:
        """
        Args:
            other: A scope that may be there instead: what a variable holds
                and a function runs in it, they may here too.
        """
        for name in other.texts.keys() | self.texts.keys():
            if name not in self.texts or self.texts[name] != other.held(name):
                self.either(name, other.held(name))
        for name in other.functions.keys() | self.functions.keys():
            known = self.bodies(name)
            self.functions[name] = known + tuple(body for body in other.bodies(name) if not any(body is each for each in known))


def joined(scopes: list) -> Scope:
    """
    Args:
        scopes: The scopes in which alternative ways through a script end.

    Returns:
        One scope for what follows them: a variable may hold what it holds in
        any of them, and only what is true in all of them is true.
    """
    first, *others = scopes
    if not others:
        return first
    found = first.copy()
    for scope in others:
        found.widen(scope)
    return replace(
        found,
        exported=frozenset.intersection(*(frozenset(scope.exported) for scope in scopes)),
        args=first.args if all(scope.args == first.args for scope in scopes) else None,
        strict=all(scope.strict for scope in scopes),
    )
