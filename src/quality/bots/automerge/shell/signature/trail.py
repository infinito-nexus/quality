from contextlib import contextmanager
from dataclasses import dataclass, field

MERGE = "merge"


@dataclass
class Trail:
    """
    Args:
        done: The steps taken by the commands of a script. A step pairs a
            command with the commands of a function or a file it starts, or
            with MERGE.
        leading: Those of them that lead to a merge.
        unsure: The commands that ran with words nobody can tell.
        unread: Scripts that nobody could follow.
        read: Scripts that were followed to a merge.
        path: The steps that led to where the script is.
        ending: What was started on the way to a merge.
        command: The command that runs.
    """

    done: set = field(default_factory=set)
    leading: set = field(default_factory=set)
    unsure: set = field(default_factory=set)
    unread: set = field(default_factory=set)
    read: set = field(default_factory=set)
    path: tuple = ()
    ending: set = field(default_factory=set)
    command: int = 0

    @contextmanager
    def at(self, command, unsure: bool):
        """
        Args:
            command: The command that runs inside.
            unsure: True when nobody can tell its words.
        """
        outer, self.command = self.command, id(command)
        self.unsure.update([self.command] if unsure else [])
        yield
        self.command = outer

    @contextmanager
    def into(self, body):
        """
        Args:
            body: What the command starts, which runs inside.
        """
        step, outer = (self.command, id(body)), self.path
        self.path = (*outer, step)
        self.done.add(step)
        self.leading.update(self.path if id(body) in self.ending else ())
        yield
        self.path = outer

    def merges(self) -> None:
        step = (self.command, MERGE)
        self.done.add(step)
        self.leading.update({*self.path, step})
        self.ending.update(body for _command, body in self.path)

    def add(self, other: "Trail") -> None:
        """
        Args:
            other: The Trail of another script of the same job.
        """
        for name in ("done", "leading", "unsure", "unread", "read"):
            getattr(self, name).update(getattr(other, name))

    @classmethod
    def together(cls, trails: list) -> "Trail":
        found = cls()
        for trail in trails:
            found.add(trail)
        return found

    def lost(self, other: "Trail") -> bool:
        """
        Args:
            other: The Trail of the same script when it merges.

        Returns:
            Whether a merge may only be out of sight here: a command on the
            way to it ran with words nobody can tell and did not take that
            step, or nobody can follow the script.
        """
        missing = {command for command, _body in other.leading - self.done}
        return not self.unsure.isdisjoint(missing) or not self.unread.isdisjoint(other.read)
