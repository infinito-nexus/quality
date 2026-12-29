from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from operator import attrgetter

from quality.adapters.pycalls import CutSummaries
from quality.adapters.pylabels import EMPTY

VISITS = 32


def joined(before: dict, now: dict) -> dict:
    return {name: EMPTY.union(*(held[name] for held in (before, now) if name in held)) for name in before | now}


@dataclass(frozen=True, eq=False, slots=True)
class Trail:
    """
    Args:
        key: Summary key of a function.
        number: How many trails were made before it, more than for each of
            those below.
        below: The trails of the functions it called. Every caller of a
            function points to the same one, so each keeps its own calls.
    """

    key: tuple
    number: int
    below: frozenset

    def passes(self, key: tuple, first: int, known: dict) -> bool:
        """
        Args:
            key: A summary key.
            first: Number of the first trail made for that key.
            known: Trail to what this returned for it and that key; each one
                it comes across is added.

        Returns:
            Whether the function went through that one.
        """
        if self in known:
            return known[self]
        for trail in sorted(self.reached(first, known), key=attrgetter("number")):
            known[trail] = trail.key == key or any(known[below] for below in trail.below if below.number >= first)
        return known[self]

    def reached(self, first: int, known: dict) -> set:
        """
        Args:
            first: As in passes().
            known: As in passes().

        Returns:
            This trail and each one below it, however deep, that was made
            since the first and is not known yet.
        """
        found, waiting = {self}, [self]
        while waiting:
            ahead = {trail for trail in waiting.pop().below if trail.number >= first and trail not in known and trail not in found}
            found |= ahead
            waiting += ahead
        return found


class Rings:
    """
    Attributes:
        cuts: The summaries that count for the value worked out now.
        opened: The summary keys of the functions under analysis.
        seen: The keys of the unfinished values read since the innermost
            function or value began.
        asked: The key of each value the one worked out now asked for.
        unfinished: The key of each value being worked out, and of each ring
            being settled, to the number of those begun before it.
        rough: The key of each value that needs an unfinished one to the key
            of the outermost such one.
        ring: The table, the key and the builder of each value in `rough`,
            in the order they were worked out.
    """

    def __init__(self):
        self.cuts = CutSummaries()
        self.opened = set()
        self.seen = set()
        self.asked = set()
        self.unfinished = {}
        self.rough = {}
        self.ring = []

    def once(self, held: dict, key, build: Callable) -> dict:
        """
        Args:
            held: Key to its value, names with their taints.
            key: The key asked for, in no other table.
            build: Gives the value. Whoever asks for the key meanwhile reads
                the empty mapping the table then holds for it, which the
                builder may fill.

        Returns:
            The value held for the key, worked out on the first call as if no
            function were open. Values that need each other are settled
            together, so none of them depends on which was asked for first.
        """
        self.asked.add(key)
        if key in self.unfinished:
            self.needs(key)
        elif key in self.rough:
            self.needs(self.outermost(key))
        elif key not in held:
            begun = len(self.ring)
            early, _asked = self.work_out(held, key, build)
            if early:
                self.rough[key] = min(early, key=self.unfinished.get)
            if early or len(self.ring) > begun:
                self.ring.append((held, key, build))
            if not early and len(self.ring) > begun:
                self.settle(begun)
        return held[key]

    def needs(self, key) -> None:
        self.seen.add(key)
        self.cuts.read(key)

    def outermost(self, key):
        """
        Returns:
            The unfinished key a value in `rough` waits for in the end.
        """
        found = self.rough[key]
        while found in self.rough:
            found = self.rough[found]
        self.rough[key] = found
        return found

    def work_out(self, held: dict, key, build: Callable) -> tuple:
        """
        Returns:
            The keys of the unfinished values the new one needs, and the keys
            of all values it asked for.
        """
        held[key] = {}
        self.unfinished[key] = len(self.unfinished)
        around = self.cuts, self.opened, self.seen, self.asked
        self.cuts, self.opened, self.seen, self.asked = CutSummaries(), set(), set(), set()
        held[key] = build()
        del self.unfinished[key]
        early, asked = self.seen & self.unfinished.keys(), self.asked
        self.cuts, self.opened, self.seen, self.asked = around
        self.cuts.changed(key, None)
        self.seen |= early
        return early, asked

    def settle(self, begun: int) -> None:
        """
        Args:
            begun: Index in `ring` of the first value of a ring that needs no
                unfinished value outside it. One that turns out to need such
                a value stays in `rough` and is settled with that value.
        """
        mark = ("ring", begun)
        self.unfinished[mark] = len(self.unfinished)
        around, self.seen = self.seen, set()
        size, early = 0, set()
        while len(self.ring) - begun > size and not early:
            size = len(self.ring) - begun
            early = self.solve({key: (held, build) for held, key, build in self.ring[begun:]}, mark)
        del self.unfinished[mark]
        self.seen = around | early
        for _held, key, _build in self.ring[begun:]:
            del self.rough[key]
            if early:
                self.rough[key] = min(early, key=self.unfinished.get)
        if not early:
            del self.ring[begun:]

    def solve(self, members: dict, mark: tuple) -> set:
        """
        Args:
            members: The key of each value of a ring to its table and its
                builder.
            mark: The key that stands for the ring in `unfinished`.

        Returns:
            The keys of the unfinished values outside the ring one of them
            needs. All begin empty, and each is worked out again, in the order
            of their names, when a value it asked for changed. One that never
            comes to rest keeps what it had, so that values which contradict
            each other do. It ends early where the ring turns out larger.
        """
        for key, (held, _build) in members.items():
            held[key] = {}
            self.rough[key] = mark
        waiting = dict.fromkeys(sorted(members, key=str))
        readers = {key: set() for key in members}
        visits, size, early = Counter(), len(self.ring), set()
        while waiting and len(self.ring) == size and not early:
            key = next(iter(waiting))
            del waiting[key]
            held, build = members[key]
            before = held[key]
            needed, asked = self.work_out(held, key, build)
            early = needed - {mark}
            visits[key] += 1
            if visits[key] > VISITS:
                held[key] = joined(before, held[key])
            for read in asked & members.keys():
                readers[read].add(key)
            if held[key] != before:
                waiting.update(dict.fromkeys(sorted(readers[key] - {key}, key=str)))
        return early
