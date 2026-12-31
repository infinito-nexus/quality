import re
from contextlib import contextmanager

from quality.bots.automerge.calls import program
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.commits import EVENT, HARMLESS_VALUE
from quality.bots.automerge.shell.signature.verdict import (
    VERDICT,
    opened,
    unheeded,
    unmarked,
)
from quality.bots.automerge.shell.syntax.names import TEE
from quality.bots.automerge.shell.syntax.words import (
    APPENDING,
    EMPTYING,
    USUAL,
)
from quality.bots.automerge.shell.texts import (
    ANYTHING,
    ENV_FILE,
    FAILURE,
    FOREIGN,
    OUTPUT_FILE,
    REST,
    UNSURE,
    UNWRITTEN,
)

FILES = re.compile(rf"\b(?:{ENV_FILE}|{OUTPUT_FILE})\b")
UNREAD_WRITES = {
    ENV_FILE: re.compile(rf"\b(?:{ENV_FILE}|exportVariable)\b"),
    OUTPUT_FILE: re.compile(rf"\b(?:{OUTPUT_FILE}|setOutput)\b"),
}
KNOWN = r"\$\{?(?:(?:GITHUB|RUNNER)_\w+|0\b)\}?"
NAME = rf"[\"']?(?:[\w./~]|{KNOWN})(?:[\w./~^-]|{KNOWN})*[\"']?"
STEPS = r"(?:\.\w+|\.?\[\d+\])*"
FIELD = rf"{STEPS}\.(?:number|sha|merge_commit_sha|oid|(?:head|base)RefOid|id|node_id|databaseId|url|html_url|login|total_count|totalCount)"
ASKED = rf"\0(?:--jq|-q)[\0=](?:{FIELD}|'{FIELD}'|\"{FIELD}\")"
REPOSITORY = r"(?:[\w-]+/(?!\.\.)[\w.-]+|\$\{?GITHUB_REPOSITORY\}?|\{owner\}/\{repo\})"
ENDPOINT = rf"[\"']?/?(?:user|repos/{REPOSITORY}/(?:pulls|issues|commits)/(?:\w+|\$\{{?GITHUB_SHA\}}?))[\"']?"
PRINTING = "|".join(
    (
        r"date(?![^()]*\0-(?:\w*f|-f))(?:[\"'\w.,:/+=\0@-]|%[-_0^#]*[a-mo-zA-DF-NP-Z%])*",
        rf"mktemp(?:\0-{{1,2}}[\w=-]+|\0{NAME})*",
        rf"git\0rev-parse(?![^()]*(?:\.\.|\^[@!-]))(?:\0--(?:short(?:=\d+)?|verify|abbrev-ref|quiet))*\0(?:--show-toplevel|{NAME})",
        rf"wc(?:\0-\w+)*(?:\0<?\0?{NAME})?",
        rf"basename\0{NAME}(?:\0{NAME})?",
        rf"dirname\0{NAME}",
        r"nproc(?:\0--(?:all|ignore=\d+))?",
        r"hostname(?:\0-[fsdi])?",
        rf"gh\0(?:pr|issue|run|release|repo)\0(?:view|list)(?:(?!\0#)[^()|;&\n])*{ASKED}",
        rf"gh\0api\0{ENDPOINT}{ASKED}",
    )
)
OWN_LINE = rf"(?:github\.(?:(?:head_|base_)?ref|ref_name|event_name|run_number|run_attempt)|{EVENT}\.(?:ref|draft|state)|runner\.(?:os|arch))"
ONE_LINE = re.compile(
    rf"{HARMLESS_VALUE.pattern}|{re.escape(VERDICT)}|{re.escape(FAILURE)}|\$\{{\{{\0?{OWN_LINE}\0?\}}\}}"
    rf"|\$\((?:{PRINTING})\)"
)
OPEN_TEXT = re.compile(r"[$\0\\]")
SET_LINE = re.compile(r"([A-Za-z_][\w-]*)(=|<<)(.*)")
TEE_APPENDS = re.compile(r"-(?=\w*a)\w+|--append")


def unread_writes(text: str) -> dict:
    """
    Args:
        text: Code nobody follows.

    Returns:
        What it may write to the files of GitHub, in the form of
        Outputs.result().
    """
    return {name: {ANYTHING: [""]} for name, pattern in UNREAD_WRITES.items() if pattern.search(text)}


def one_line(text: str) -> bool:
    """
    Args:
        text: A line a script writes to a file of GitHub.

    Returns:
        Whether nothing in it can hold a line break, which would begin
        another line there. The answer of GitHub has none.
    """
    return opened(text) is not None or OPEN_TEXT.search(ONE_LINE.sub("", unmarked(text))) is None


def perhaps_written(written: dict) -> dict:
    """
    Args:
        written: The Outputs.result() of a step.

    Returns:
        The same for a step that can be skipped or fail before it writes.
    """
    return {sink: {name: list(dict.fromkeys([UNWRITTEN, *texts])) for name, texts in names.items()} for sink, names in written.items()}


def without_rest(written: dict) -> dict:
    """
    Args:
        written: The Outputs.closed() of a step.

    Returns:
        Only what it names, as Outputs.result().
    """
    named = {sink: {name: texts for name, texts in names.items() if name != REST} for sink, names in written.items()}
    return {sink: names for sink, names in named.items() if names}


class Outputs:
    def __init__(self, following: bool):
        """
        Args:
            following: True while the job is followed for a commit, when a
                value over several lines must not count as an empty one.
        """
        self.following = following
        self.written = {}
        self.replaced = {}
        self.ends = {}
        self.sure = True
        self.sinks = frozenset()
        self.complete = True
        self.waiting = False
        self.named, self.pending, self.earlier = set(), set(), set()

    @contextmanager
    def late(self):
        """
        Returns:
            A block whose commands run at a time nobody knows, or never. What
            they write may come last, so nothing written behind them takes
            its place.
        """
        outer, self.waiting = self.waiting, True
        with self.only(False):
            yield
        self.waiting = outer

    @contextmanager
    def together(self):
        """
        Returns:
            A block for the stages of a pipe, which run at the same time.
        """
        outer, self.earlier = self.earlier, set(self.earlier)
        yield
        self.earlier = outer

    @contextmanager
    def stage(self):
        """
        Returns:
            A block for one stage. What it writes may come after all that the
            stages behind it write.
        """
        outer, self.named = self.named, set()
        yield
        self.earlier |= self.named
        self.named |= outer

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
        self.note(ANYTHING if names else None)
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
            self.between(known, line, sink)
        elif found is None:
            self.note(ANYTHING)
            known[ANYTHING] = [""]
        elif found.group(2) == "=":
            self.put(sink, found.group(1), found.group(3))
            known.update({ANYTHING: [""]} if self.breaking(found.group(3)) else {})
        else:
            self.ends[sink] = found.group(3)
            self.put(sink, found.group(1), UNSURE if self.following else "")

    def between(self, known: dict, line: str | None, sink: str) -> None:
        """
        Args:
            known: What the script has written to the file.
            line: A line of a value that ends with a delimiter, as in add().
            sink: The name of the file.
        """
        end = self.ends[sink]
        if line == end:
            del self.ends[sink]
        elif not self.breaking(end) and self.breaking(line or UNSURE):
            known[ANYTHING] = [""]

    def breaking(self, text: str) -> bool:
        """
        Returns:
            Whether the text may hold a line break, which counts while the
            job is followed for a commit.
        """
        return self.following and not one_line(text)

    def note(self, name: str | None) -> None:
        """
        Args:
            name: The name a command sets now, ANYTHING when nobody can tell
                or when it empties the file, None for no name. It counts
                while the job is followed for a commit.
        """
        found = {name} if name is not None and self.following else set()
        self.named |= found
        self.pending |= found if self.waiting else set()

    def last(self, name: str) -> bool:
        """
        Args:
            name: The name a command sets now.

        Returns:
            Whether its value surely takes the place of the older ones, and
            nothing written late or beside it can come behind.
        """
        return self.sure and all({name, ANYTHING}.isdisjoint(names) for names in (self.pending, self.earlier))

    def put(self, sink: str, name: str, text: str) -> None:
        """
        Args:
            sink: The file of GitHub it writes to. In what is known of it
                the names it surely sets after ANYTHING stand behind that.
            name: The name it sets.
            text: The value.
        """
        known = self.written[sink]
        texts = known.setdefault(name, [UNWRITTEN])
        self.note(name)
        last = self.last(name)
        if last:
            self.replaced.setdefault((sink, name), {}).update(dict.fromkeys(texts))
            del texts[: None if self.following else texts[0] == UNWRITTEN]
        texts.extend(unheeded((text,)))
        if last and self.following and ANYTHING in known:
            known[ANYTHING] = [*known[ANYTHING], name]

    def doubt(self, written: dict) -> None:
        """
        Args:
            written: The unread_writes() of a program the script runs.
        """
        self.note(ANYTHING if written.keys() - {FOREIGN} else None)
        for sink, names in written.items():
            self.written.setdefault(sink, {}).update(names)

    def foreign(self) -> None:
        self.doubt({FOREIGN: {ANYTHING: [""]}})

    def result(self) -> dict:
        """
        Returns:
            Per file of GitHub the texts of each name set in it, UNWRITTEN
            first among them when it may not be set, and ANYTHING among the
            names when a write is unknown or a value never ends, as put()
            tells.
        """
        self.doubt({sink: {ANYTHING: [""]} for sink in self.ends})
        return self.written

    def closed(self) -> dict:
        """
        Returns:
            As result(), with the empty text of REST for every output it does
            not name when no program ran that may write one unseen.
        """
        written = self.result()
        outputs = written.setdefault(OUTPUT_FILE, {})
        if self.complete and ANYTHING not in outputs:
            outputs[REST] = [""]
        return written

    def partly(self, written: dict) -> dict:
        """
        Args:
            written: The result() or closed() of this script.

        Returns:
            The same for one that can end well behind each of its commands,
            which leaves there what a later command replaces.
        """
        found = {}
        for sink, names in written.items():
            earlier = {name: self.replaced[sink, name] for name in names if (sink, name) in self.replaced}
            found[sink] = {**names, **{name: [*texts, *names[name]] for name, texts in earlier.items()}, **({ANYTHING: [""]} if ANYTHING in names else {})}
        return perhaps_written(found)
