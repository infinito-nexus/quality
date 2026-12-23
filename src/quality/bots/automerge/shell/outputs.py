import re
from contextlib import contextmanager
from itertools import takewhile

from quality.bots.automerge.calls import program
from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.scope import (
    ANYTHING,
    ENV_FILE,
    OUTPUT_FILE,
    TEXT_LIMIT,
    UNWRITTEN,
    Scope,
)
from quality.bots.automerge.shell.words import APPENDING, EMPTYING, USUAL

FILES = re.compile(rf"\b(?:{ENV_FILE}|{OUTPUT_FILE})\b")
UNREAD_WRITES = {
    ENV_FILE: re.compile(rf"\b(?:{ENV_FILE}|exportVariable)\b"),
    OUTPUT_FILE: re.compile(rf"\b(?:{OUTPUT_FILE}|setOutput)\b"),
}
SET_LINE = re.compile(r"([A-Za-z_][\w-]*)(=|<<)(.*)")
ECHO_OPTION = re.compile(r"-[neE]+")
SLOT = re.compile(r"%(%|[-+ #0-9.]*[A-Za-z])")
LINE_BREAK = ("\\n", "\n")
TEE = "tee"
TEE_APPENDS = re.compile(r"-\w*a\w*|--append")


def unread_writes(text: str) -> dict:
    """
    Args:
        text: Code nobody follows.

    Returns:
        What it may write to the files of GitHub, in the form of
        Outputs.result().
    """
    return {name: {ANYTHING: [""]} for name, pattern in UNREAD_WRITES.items() if pattern.search(text)}


def perhaps_written(written: dict) -> dict:
    """
    Args:
        written: The Outputs.result() of a step.

    Returns:
        The same for a step that can be skipped or fail before it writes.
    """
    return {sink: {name: list(dict.fromkeys([UNWRITTEN, *texts])) for name, texts in names.items()} for sink, names in written.items()}


def formatted(form: str, values: list) -> str:
    """
    Args:
        form: The format of a `printf`.
        values: What it fills in, with the format again for those left over.

    Returns:
        The text it prints.
    """
    slots = sum(kind != "%" for kind in SLOT.findall(form))
    rounds = max(1, -(-len(values) // slots)) if slots else 1
    if rounds * len(form) > TEXT_LIMIT:
        raise Unreadable
    given = iter(values)
    return SLOT.sub(lambda hit: "%" if hit.group(1) == "%" else next(given, ""), form.replace(*LINE_BREAK) * rounds)


def printed(name: str, words: list, read: list) -> str | None:
    """
    Args:
        name: The program a command runs.
        words: The words behind it.
        read: The texts it reads from here-documents.

    Returns:
        The text it prints, None when nobody can tell.
    """
    if name == "echo":
        flags = list(takewhile(ECHO_OPTION.fullmatch, words))
        text = " ".join(words[len(flags) :])
        return text.replace(*LINE_BREAK) if "e" in "".join(flags) else text
    if name == "printf":
        given = words[1:] if words[:1] == ["--"] else words
        return formatted(given[0], given[1:]) if given and given[0][:1] != "-" else None
    return "\n".join(read) if name == "cat" and read and not words else None


class Outputs:
    def __init__(self):
        self.written = {}
        self.ends = {}
        self.sure = True
        self.sinks = frozenset()

    @contextmanager
    def only(self, sure: bool):
        """
        Args:
            sure: False while commands run that the script can leave out and
                still end well.
        """
        outer = self.sure
        self.sure = outer and sure
        yield
        self.sure = outer

    @contextmanager
    def into(self, sinks: frozenset):
        """
        Args:
            sinks: The names of the files of GitHub that the commands print
                to.
        """
        outer, self.sinks = self.sinks, sinks
        yield
        self.sinks = outer

    def opened(self, files: tuple, scope: Scope) -> frozenset:
        """
        Args:
            files: The redirections of a command.
            scope: What the variables hold.

        Returns:
            The files of GitHub it prints to. One that it opens for anything
            else than what it prints can get lines nobody knows.
        """
        sinks = self.sinks
        for sign, word in files:
            texts = scope.text(word) if sign.endswith(EMPTYING) else ()
            names = frozenset(name for text in texts for name in FILES.findall(text))
            if sign not in (EMPTYING, APPENDING):
                self.doubt({name: {ANYTHING: [""]} for name in names})
            elif texts != (USUAL[EMPTYING],):
                sinks = names
            if sign == EMPTYING:
                self.empty(names)
        return sinks

    def copied(self, words: tuple, scope: Scope) -> frozenset:
        """
        Args:
            words: The words of a simple command.
            scope: As in opened().

        Returns:
            The files of GitHub to which it copies what it reads, being a
            `tee`.
        """
        found = frozenset()
        for given in scope.called(words):
            names = FILES.findall(" ".join(given)) if program(given) == TEE else []
            if not any(map(TEE_APPENDS.fullmatch, given)):
                self.empty(names)
            found = found.union(names)
        return found

    def empty(self, names) -> None:
        """
        Args:
            names: Files of GitHub that lose what they hold.
        """
        self.written.update(perhaps_written({name: self.written[name] for name in names if name in self.written}))

    def write(self, text: str | None) -> None:
        """
        Args:
            text: What a command prints, None when nobody can tell.
        """
        for sink in self.sinks:
            for line in [None] if text is None else filter(None, text.splitlines()):
                self.add(line, sink)

    def add(self, line: str | None, sink: str) -> None:
        """
        Args:
            line: A line for a file of GitHub, None for lines nobody knows.
                All of them between `name<<DELIMITER` and the delimiter are
                the value of that name.
            sink: The name of the file.
        """
        known = self.written.setdefault(sink, {})
        found = SET_LINE.fullmatch(line or "")
        if sink in self.ends:
            if line == self.ends[sink]:
                del self.ends[sink]
        elif found is None:
            known[ANYTHING] = [""]
        elif found.group(2) == "=":
            self.put(known, found.group(1), found.group(3))
        else:
            self.ends[sink] = found.group(3)
            self.put(known, found.group(1), "")

    def put(self, known: dict, name: str, text: str) -> None:
        texts = known.setdefault(name, [UNWRITTEN])
        if self.sure and texts[0] == UNWRITTEN:
            del texts[0]
        texts.append(text)

    def doubt(self, written: dict) -> None:
        """
        Args:
            written: The unread_writes() of a program the script runs.
        """
        for sink, names in written.items():
            self.written.setdefault(sink, {}).update(names)

    def result(self) -> dict:
        """
        Returns:
            Per file of GitHub the texts of each name set in it, UNWRITTEN
            first among them when it may not be set, and ANYTHING among the
            names when a write is unknown or a value never ends.
        """
        self.doubt({sink: {ANYTHING: [""]} for sink in self.ends})
        return self.written
