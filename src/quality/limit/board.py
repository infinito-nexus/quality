import contextlib
import json
import math
import mmap
import struct
import threading
import time

DEFAULT_SECONDS = 600
SIDE_BYTES = 1 << 20
LONGEST_NAME = 4096
MOMENT = struct.Struct("d")
LENGTH = struct.Struct("Q")
BEGUN = 0
ALLOWED = BEGUN + MOMENT.size
SIDE = ALLOWED + MOMENT.size
SIDES = SIDE + LENGTH.size
RULE = "rule"
TOOL = "tool"


class Board:
    """
    Attributes:
        memory: Pages a child made by os.fork() shares with its parent: the
            time the clock began, the seconds the run may take, and the open
            steps, written to the side nobody reads and then switched to, so
            a child stopped at any point leaves a whole one.
        steps: Thread and kind to the step the thread is at.
        groups: The process groups that are open.
        lower: The --check-seconds value of the run, or None.
    """

    def __init__(self):
        self.memory = mmap.mmap(-1, SIDES + 2 * SIDE_BYTES)
        self.lock = threading.Lock()
        self.steps = {}
        self.groups = set()
        self.clear(None)

    def clear(self, lower: int | None) -> None:
        self.lower = lower
        self.steps.clear()
        self.groups.clear()
        MOMENT.pack_into(self.memory, BEGUN, 0)
        self.allow(DEFAULT_SECONDS)
        self.write()

    def begin(self) -> None:
        MOMENT.pack_into(self.memory, BEGUN, time.monotonic())

    def allow(self, seconds: int) -> None:
        MOMENT.pack_into(self.memory, ALLOWED, seconds)

    def seconds(self) -> int:
        """
        Returns:
            The seconds the run may take, which `lower` only lowers.
        """
        allowed = int(MOMENT.unpack_from(self.memory, ALLOWED)[0])
        return allowed if self.lower is None else min(allowed, self.lower)

    def left(self) -> float:
        """
        Returns:
            The seconds the run has left, infinite before begin().
        """
        [begun] = MOMENT.unpack_from(self.memory, BEGUN)
        return begun + self.seconds() - time.monotonic() if begun else math.inf

    def write(self) -> None:
        text = json.dumps([list(self.steps.values()), sorted(self.groups)]).encode("ascii")
        side = 1 - self.memory[SIDE]
        start = SIDES + side * SIDE_BYTES
        LENGTH.pack_into(self.memory, start, len(text))
        self.memory[start + LENGTH.size : start + LENGTH.size + len(text)] = text
        self.memory[SIDE] = side

    def read(self) -> tuple:
        """
        Returns:
            The open steps and process groups as the process that wrote last
            left them, which must stand still or have ended.
        """
        start = SIDES + self.memory[SIDE] * SIDE_BYTES
        [length] = LENGTH.unpack_from(self.memory, start)
        steps, groups = json.loads(self.memory[start + LENGTH.size : start + LENGTH.size + length])
        return steps, groups

    def show(self, kind: str, step: dict | None) -> None:
        """
        Args:
            kind: RULE or TOOL.
            step: What the calling thread is at, or None for nothing.
        """
        key = (threading.get_ident(), kind)
        with self.lock:
            if step is not None:
                self.steps[key] = step
            elif key in self.steps:
                del self.steps[key]
            self.write()

    @contextlib.contextmanager
    def step(self, kind: str, step: dict):
        """
        Args:
            kind: RULE or TOOL.
            step: What the calling thread is at inside the block. The step it
                was at before comes back afterwards.
        """
        before = self.steps.get((threading.get_ident(), kind))
        self.show(kind, step)
        try:
            yield
        finally:
            self.show(kind, before)

    def rule(self, rule_id: str):
        return self.step(RULE, {"rule": rule_id, "file": None})

    def tool(self, name: str, files: int | None):
        return self.step(TOOL, {"tool": name, "files": files})

    @contextlib.contextmanager
    def group(self, number: int, name: str):
        """
        Args:
            number: A process group this run opened, open inside the block.
            name: Its program, a step of its own unless the calling thread is
                at a tool already.
        """
        named = (threading.get_ident(), TOOL) in self.steps
        with contextlib.nullcontext() if named else self.tool(name, None):
            self.change(self.groups.add, number)
            try:
                yield
            finally:
                self.change(self.groups.discard, number)

    def change(self, change, number: int) -> None:
        with self.lock:
            change(number)
            self.write()


BOARD = Board()


class Shown(list):
    """
    Args:
        files: The files of a built-in rule. The BOARD gets the first
            LONGEST_NAME characters of a name, so every name fits its side.
        rule_id: That rule. A loop over the files shows each one on the BOARD
            while the rule is at it, and the rule alone after the last.
    """

    def __init__(self, files: list, rule_id: str):
        super().__init__(files)
        self.rule_id = rule_id

    def __iter__(self):
        for path in super().__iter__():
            BOARD.show(RULE, {"rule": self.rule_id, "file": path[:LONGEST_NAME]})
            yield path
        BOARD.show(RULE, {"rule": self.rule_id, "file": None})
