import re
from bisect import bisect_left
from contextlib import suppress
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from itertools import accumulate
from operator import itemgetter

PLAIN = "plain"
TEXT = "text"
FOREIGN = "foreign"
FACT = "/fact/"
CANDIDATE = "candidate"
MANY = 10_000
SQUARED_LINES = 10**8
NESTED = 1_000
BRACKET = re.compile(rb"[()\[\]{}]")
ACTS = "acts"
CHANGED = "changed"
COUNTED = "counted"
ROOTED = "rooted"
OWN = "own"
CALLED = "called"
STIRRING = "stirring"
WORDY = frozenset({"name", "word", OWN, CALLED, STIRRING})
UNNAMED = frozenset({""})
WANTED = {"text": TEXT, "needle": PLAIN, "file": PLAIN}


@dataclass(frozen=True, slots=True)
class Fact:
    """
    Args:
        span: Start and end of the captured part, or of the whole match.
        row: The line it is reported at.
        text: The match itself where it is a name or a word, else empty.
        name: Start and end of the names it binds, None for no binding.
        value: Start and end of what it binds them to, None likewise.
    """

    span: tuple
    row: int
    text: str
    name: tuple | None
    value: tuple | None


def fact_of(kind: str, match: dict, row: int) -> Fact:
    """
    Args:
        kind: Name of the fact.
        match: The ast-grep match.
        row: The line it is reported at.

    Returns:
        The fact.
    """
    parts = {name: extent(node) for name, node in match["metaVariables"]["single"].items()} if "metaVariables" in match else {}
    text = match["text"] if kind in WORDY else ""
    return Fact(parts["PART"] if "PART" in parts else extent(match), row, text, parts.get("NAME"), parts.get("VALUE"))


def extent(node: dict) -> tuple:
    offsets = node["range"]["byteOffset"]
    return offsets["start"], offsets["end"]


def touches(spans: list, start: int, end: int) -> bool:
    """
    Args:
        spans: Start and end of syntax nodes, sorted.
        start: Start of another node of the same file.
        end: Its end.

    Returns:
        True where one of the nodes lies in the other one. Nodes nest, so a
        node that starts behind its start lies in it, and of those that
        share its start the shortest comes first.
    """
    first = bisect_left(spans, (start, 0))
    if first < len(spans) and spans[first][0] == start and spans[first][1] <= end:
        return True
    behind = bisect_left(spans, (start + 1, 0))
    return behind < len(spans) and spans[behind][0] < end


class Facts:
    """
    Args:
        facts: What one file gave for each kind of fact: its candidate
            tests, all tests, bindings, names, words, lists, texts a check searches,
            needles it searches for, files it reads, folders it enters,
            names from the root of the file system, nodes that read a
            file, plant text into another one, change a name, or do what no
            pattern knows, names imported from the project and names of
            calls that look like a path operation.
        spelling: The Spelling of the file.
    """

    def __init__(self, facts: dict, spelling):
        self.spelling = spelling
        self.names = sorted((*fact.span, fact.text) for fact in facts.get("name", ()))
        self.tests = outermost(sorted(fact.span for fact in facts.get("test", ())))
        self.spans = {kind: sorted(fact.span for fact in facts.get(kind, ())) for kind in ("read", "planted", "strange", "list", "path", CHANGED, COUNTED, ROOTED, *WANTED)}
        self.spans["strange"] = sorted(self.spans["strange"] + self.own_calls(facts, CALLED))
        self.stirred = bool(self.own_calls(facts, STIRRING))
        around = outermost(sorted(self.spans["file"] + self.spans["needle"]))
        self.spans["planted"] = [found for found in self.spans["planted"] if not surrounded(around, found[0])]
        self.words = sorted((*fact.span, fact.text.strip("'")) for fact in facts.get("word", ()))
        self.values = self.bound(facts.get("bound", ()))
        self.texts = {}
        self.lists = set()
        self.kinds = self.resolved()

    def own_calls(self, facts: dict, kind: str) -> list:
        """
        Args:
            facts: As Facts takes them.
            kind: CALLED for all calls named like a path operation, STIRRING
                for those that run before the tests.

        Returns:
            Start and end of each that calls a function of the project. A
            name a test binds itself is that one and not the one the file
            imports.
        """
        own = {(self.test_of(fact.span[0]), fact.text) for fact in facts.get(OWN, ())}
        bound = {(self.test_of(start), name) for binding in facts.get("bound", ()) for start, _end, name in self.within(*binding.name)}
        calls = [(fact.span, self.test_of(fact.span[0]), fact.text) for fact in facts.get(kind, ())]
        return [span for span, test, name in calls if (test, name) in own or ((None, name) in own and (test, name) not in bound)]

    def bound(self, bindings) -> dict:
        """
        Args:
            bindings: The facts of kind `bound`.

        Returns:
            Test and name of each binding to its values, none for one that
            stands with very many others. A name a test only counts up is
            the one outside the tests.
        """
        found = {}
        for binding in sorted(bindings, key=self.counts):
            names = self.within(*binding.name)
            values = [binding.value] if len(names) * len(self.within(*binding.value)) <= MANY else []
            for start, _end, name in names:
                key = (self.test_of(start), name)
                found.setdefault((None, name) if self.counts(binding) and key not in found else key, []).extend(values)
        return found

    def counts(self, binding: Fact) -> bool:
        start, end = binding.value
        return start <= binding.name[0] and binding.name[1] <= end and binding.name != binding.value and not touches(self.spans["strange"], start, end)

    def within(self, start: int, end: int) -> list:
        return among(self.names, start, end)

    def test_of(self, start: int) -> int | None:
        """
        Args:
            start: Where a node starts.

        Returns:
            The start of the test around it, None outside each test.
        """
        index = bisect_left(self.tests, (start + 1,)) - 1
        return self.tests[index][0] if index >= 0 and start < self.tests[index][1] else None

    def used(self, start: int, end: int) -> set:
        """
        Args:
            start: Start of an expression.
            end: Its end.

        Returns:
            The bindings its names mean: the one in the same test before the
            one outside the tests.
        """
        test = self.test_of(start)
        return {self.meant(test, name) for _start, _end, name in self.within(start, end)}

    def meant(self, test: int | None, name: str) -> tuple:
        return (test, name) if (test, name) in self.values else (None, name)

    def spelled(self, start: int, end: int) -> frozenset:
        """
        Args:
            start: Start of an expression whose names are resolved.
            end: Its end.

        Returns:
            The texts it may spell, none for one that starts at the root of
            the file system or changes a name.
        """
        if touches(self.spans[ROOTED], start, end) or self.changes(start, end, self.used(start, end)):
            return frozenset()
        meant = [(first, last, self.meant(self.test_of(start), name)) for first, last, name in self.within(start, end)]
        names = [(first, last, self.texts[key]) for first, last, key in meant if key in self.texts]
        words = [(first, last, {word}) for first, last, word in among(self.words, start, end)]
        if any(self.spelling.rooted(start, first, word) for first, _last, word in among(self.words, start, end)[:1]):
            return frozenset()
        return self.spelling.joined(sorted(names + words, key=itemgetter(0)), among(self.spans["list"], start, end))

    def changes(self, start: int, end: int, used: set) -> bool:
        """
        Args:
            start: Start of an expression.
            end: Its end.
            used: The bindings its names mean.

        Returns:
            True where it cuts, counts up or rewrites a name; a part of a
            list still holds names of the list unless one of them is counted.
        """
        counted = touches(self.spans[COUNTED], start, end)
        return counted or (touches(self.spans[CHANGED], start, end) and not self.lists_names(start, end, used))

    def lists_names(self, start: int, end: int, used: set) -> bool:
        return touches(self.spans["list"], start, end) or not used.isdisjoint(self.lists)

    def holds_files(self, start: int, end: int) -> bool:
        return all(self.spelling.held(self.spelled(*path)) for path in among(self.spans["file"], start, end))

    def resolved(self) -> dict:
        """
        Returns:
            Each binding with its kind: PLAIN for what the file spells out,
            TEXT for what a named file holds, FOREIGN for all else, also
            where its values differ in kind. Each binding is judged once,
            after those it uses; one in a circle is left out, and one bound
            with very many others is foreign.
        """
        uses = {key: [self.used(*value) for value in values] for key, values in self.values.items()}
        sorter = TopologicalSorter({key: set().union(*found) - {key} for key, found in uses.items()})
        with suppress(CycleError):
            sorter.prepare()
        kinds = {}
        while ready := sorter.get_ready():
            for key in ready:
                values = list(zip(self.values[key], uses[key])) if key in uses else []
                found = {self.renewed(key, value, used, kinds) for value, used in values} - {None}
                kinds[key] = found.pop() if len(found) == 1 else FOREIGN
                self.lists |= self.listed(key, values)
                self.texts[key] = self.texts_of(key, values)
            sorter.done(*ready)
        return kinds

    def listed(self, key: tuple, values: list) -> set:
        """
        Args:
            key: A binding.
            values: Its values, as in texts_of().

        Returns:
            The binding where one of them holds a list, else nothing.
        """
        return {key for value, used in values if self.lists_names(*value, used)}

    def texts_of(self, key: tuple, values: list) -> frozenset:
        """
        Args:
            key: A binding.
            values: Start and end of each of its values with the bindings
                the names of that value mean.

        Returns:
            The texts its values may spell, without those that reshape what
            it held before. No name stays where one of these changes it.
        """
        texts = frozenset().union(*[self.spelled(*value) for value, used in values if key not in used])
        return texts & UNNAMED if any(key in used and self.changes(*value, used) for value, used in values) else texts

    def renewed(self, key: tuple, value: tuple, used: set, kinds: dict) -> str | None:
        """
        Args:
            key: A binding.
            value: Start and end of one of its values.
            used: The bindings the names of the value mean.
            kinds: Binding to its kind.

        Returns:
            The kind of the value, None where it only reshapes what the
            binding held before.
        """
        kind = self.kind(value, used - {key}, kinds)
        if key not in used or kind != PLAIN:
            return kind
        return FOREIGN if touches(self.spans["planted"], *value) else None

    def kind(self, value: tuple, used: set, kinds: dict) -> str:
        """
        Args:
            value: Start and end of an expression.
            used: The bindings its names mean.
            kinds: Binding to its kind.

        Returns:
            The kind of the expression.
        """
        parts = {kinds[key] if key in kinds else FOREIGN for key in used}
        if touches(self.spans["read"], *value):
            parts |= {TEXT, FOREIGN} if TEXT in parts or not self.holds_files(*value) else {TEXT}
        if FOREIGN in parts or touches(self.spans["strange"], *value):
            return FOREIGN
        if TEXT in parts:
            return FOREIGN if touches(self.spans["planted"], *value) else TEXT
        return PLAIN

    def proves_text(self, start: int, end: int) -> bool:
        """
        Args:
            start: Start of a candidate test.
            end: Its end.

        Returns:
            True where each text it searches is that of a file of the
            repository it names, each path and needle is spelled out in the
            test file, and no folder below its own is entered.
        """
        folders = [value for value in self.spans["path"] if self.test_of(value[0]) in (None, start)]
        wanted = [(value, kind) for fact, kind in WANTED.items() for value in among(self.spans[fact], start, end)]
        wanted += [(value, PLAIN) for value in folders]
        known = all(self.kind(value, self.used(*value), self.kinds) == kind for value, kind in wanted)
        return known and all(self.spelling.above(self.spelled(*value)) for value in folders) and self.holds_files(start, end)


def traceable(data: bytes) -> bool:
    """
    Args:
        data: Source of a test file.

    Returns:
        False where its lines are very long or its brackets nest very deep.
    """
    depth = accumulate(1 if bracket.group() in b"([{" else -1 for bracket in BRACKET.finditer(data))
    return sum(len(line) ** 2 for line in data.split(b"\n")) <= SQUARED_LINES and max(depth, default=0) <= NESTED


def outermost(spans: list) -> list:
    found = []
    for start, end in spans:
        if not found or start >= found[-1][1]:
            found.append((start, end))
    return found


def surrounded(spans: list, start: int) -> bool:
    index = bisect_left(spans, (start + 1,)) - 1
    return index >= 0 and start < spans[index][1]


def among(nodes: list, start: int, end: int) -> list:
    return nodes[bisect_left(nodes, (start,)) : bisect_left(nodes, (end,))]


def proven(facts: dict, spelling) -> list:
    """
    Args:
        facts: As Facts takes them.
        spelling: The Spelling of the file.

    Returns:
        The candidate tests that only check the text of a file they name
        and the repository holds, without a call no pattern knows; none
        where the file runs or builds something before its tests.
    """
    if facts.get(ACTS):
        return []
    traced = Facts(facts, spelling)
    if traced.stirred:
        return []
    known = [fact for fact in facts.get(CANDIDATE, ()) if not touches(traced.spans["strange"], *fact.span)]
    return [fact for fact in known if traced.proves_text(*fact.span)]
